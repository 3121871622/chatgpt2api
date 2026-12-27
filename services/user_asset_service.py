"""Per-user image asset library: owner-bound metadata, quota and ZIP export.

Design notes
------------
* Rows live in ``portal_user_assets``; bytes stay in the shared image storage.
  Only canonical same-origin URLs are accepted (``/images/<rel>``, or an
  absolute URL whose origin is this installation / an explicit allowlist).
  The service never downloads a URL and never resolves outside ``images_dir``.
* Dedupe is per user: same canonical URL or same sha256 returns the existing
  active asset (``created`` is False).  A partial unique index backs the
  sha256 path for concurrent writers.
* Delete is a soft delete (``deleted_at``) of the metadata row only; the
  master image file is never touched, so gallery URLs / call logs keep
  working.  Deleting frees the asset's quota immediately.
* ``add`` sniffs magic bytes, verifies the image header, enforces extension /
  size limits and computes sha256 + width/height server-side.
* ``export_zip`` only returns assets that belong to the caller (all or
  nothing; missing or foreign ids are a 404), capped at 100 files / 500 MB.
"""
from __future__ import annotations

import hashlib
import io
import os
import re
import tempfile
import threading
import warnings
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO, Iterable, Sequence
from urllib.parse import unquote, urlsplit

from PIL import Image, UnidentifiedImageError
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from services.application_database import initialize_application_database, resolve_database_url
from services.storage.user_asset_models import UserAssetModel, UserAssetQuotaModel
from utils.log import logger
from utils.timezone import beijing_now_str

# Default per-user asset quota: 2 GiB.  Deployment configurable via env; a
# positive row in ``portal_user_asset_quotas`` overrides it for one user (the
# hook future plans need).
DEFAULT_QUOTA_BYTES = 2 * 1024 * 1024 * 1024
DEFAULT_MAX_ASSET_BYTES = 32 * 1024 * 1024  # one image
EXPORT_MAX_ASSETS = 100
EXPORT_MAX_BYTES = 500 * 1024 * 1024
MAX_IMAGE_EDGE = 20000
MAX_SEARCH_LENGTH = 200
MAX_PROMPT_LENGTH = 20000
MAX_URL_LENGTH = 2048
ALLOWED_LIST_LIMIT = 100

_QUOTA_ENV_NAMES = ("QINGMENG_USER_ASSET_QUOTA_BYTES", "CHATGPT2API_USER_ASSET_QUOTA_BYTES")
_MAX_ASSET_ENV_NAMES = ("QINGMENG_USER_ASSET_MAX_BYTES", "CHATGPT2API_USER_ASSET_MAX_BYTES")

_ALLOWED_KIND = "image"
_SOURCE_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
_IMAGE_MIME_SUFFIXES: dict[str, set[str]] = {
    "image/png": {".png"},
    "image/jpeg": {".jpg", ".jpeg"},
    "image/webp": {".webp"},
    "image/gif": {".gif"},
}
_FORMAT_TO_MIME = {
    "PNG": "image/png",
    "JPEG": "image/jpeg",
    "WEBP": "image/webp",
    "GIF": "image/gif",
}
_SUPPORTED_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}


class UserAssetError(ValueError):
    """Base error for the asset library; API maps ``status_code`` + ``code``."""

    code = "asset_error"
    status_code = 400

    def __init__(self, message: str, **details: Any) -> None:
        super().__init__(message)
        self.details = details


class AssetValidationError(UserAssetError):
    code = "invalid_asset"
    status_code = 400


class AssetNotFoundError(UserAssetError):
    """Asset is missing, deleted, not owned by the caller, or its file is gone."""

    code = "asset_not_found"
    status_code = 404


class AssetUnsupportedTypeError(UserAssetError):
    code = "unsupported_asset_type"
    status_code = 415


class AssetTooLargeError(UserAssetError):
    code = "asset_too_large"
    status_code = 413


class AssetQuotaExceededError(UserAssetError):
    code = "asset_quota_exceeded"
    status_code = 507


class AssetExportLimitError(UserAssetError):
    code = "asset_export_limit_exceeded"
    status_code = 413


@dataclass
class AssetExport:
    """A ready-to-stream ZIP archive.  The caller must close ``fileobj``."""

    filename: str
    fileobj: BinaryIO
    size_bytes: int
    asset_count: int

    def close(self) -> None:
        try:
            self.fileobj.close()
        except Exception:  # noqa: BLE001 - best effort close
            pass


# --------------------------------------------------------------------------- helpers


def _env_positive_int(names: Sequence[str], default: int) -> int:
    for name in names:
        raw = str(os.getenv(name, "") or "").strip()
        if not raw:
            continue
        try:
            value = int(raw)
        except ValueError:
            continue
        if value > 0:
            return value
    return default


def _clean_user_id(user_id: object) -> str:
    uid = str(user_id or "").strip()
    if not uid or len(uid) > 32 or any(ord(c) < 32 for c in uid):
        raise AssetValidationError("用户标识无效")
    return uid


def _clean_text(
    value: object,
    *,
    field: str,
    limit: int,
    allow_newlines: bool = False,
) -> str:
    text = str(value if value is not None else "").strip()
    if len(text) > limit:
        raise AssetValidationError(f"{field}过长", field=field, max_length=limit)
    for char in text:
        code = ord(char)
        if code < 32 and not (allow_newlines and char in "\n\t\r"):
            raise AssetValidationError(f"{field}包含非法控制字符", field=field)
        if code == 127:
            raise AssetValidationError(f"{field}包含非法控制字符", field=field)
    if not allow_newlines and ("\n" in text or "\r" in text):
        raise AssetValidationError(f"{field}不能包含换行", field=field)
    return text


def _clean_source(value: object, *, allow_empty: bool = False) -> str:
    source = str(value if value is not None else "").strip().lower()
    if not source:
        if allow_empty:
            return ""
        return "manual"
    if not _SOURCE_RE.fullmatch(source):
        raise AssetValidationError("资产来源标识无效", field="source")
    return source


def _normalize_rel_path(value: str) -> str:
    raw = str(value or "").strip()
    if not raw or len(raw) > 512:
        raise AssetValidationError("图片路径无效")
    if "\\" in raw or any(ord(c) < 32 or ord(c) == 127 for c in raw):
        raise AssetValidationError("图片路径无效")
    parts = raw.split("/")
    for part in parts:
        if part in {"", ".", ".."} or ":" in part:
            raise AssetValidationError("图片路径无效")
        # Windows strips trailing dots/spaces; reject so every host resolves
        # a different file the same way.
        if part.endswith(".") or part.endswith(" ") or part.startswith(" "):
            raise AssetValidationError("图片路径无效")
    return PurePosixPath(*parts).as_posix()


def _resolve_image_path(root: Path, rel: str) -> Path:
    """Resolve ``rel`` under ``root`` and verify containment (symlinks too)."""
    root_resolved = root.resolve()
    path = (root_resolved / rel).resolve()
    try:
        path.relative_to(root_resolved)
    except ValueError as exc:
        raise AssetValidationError("图片路径越界") from exc
    return path


def _origin_key(origin: object) -> tuple[str, str, int] | None:
    try:
        parts = urlsplit(str(origin or "").strip())
        scheme = parts.scheme.lower()
        if scheme not in {"http", "https"} or not parts.hostname:
            return None
        port = parts.port
    except ValueError:
        return None
    if port is None:
        port = 443 if scheme == "https" else 80
    return scheme, parts.hostname.lower(), port


def _origin_keys(allowed_origins: Iterable[str] | None) -> set[tuple[str, str, int]]:
    keys: set[tuple[str, str, int]] = set()
    for origin in allowed_origins or ():
        key = _origin_key(origin)
        if key is not None:
            keys.add(key)
    return keys


def _extract_relative_path(
    url: object,
    *,
    prefixes: Sequence[str],
    allowed_origin_keys: set[tuple[str, str, int]],
    allowed_message: str,
) -> tuple[str, str]:
    """Return ``(matched_prefix, safe_rel)`` for an allowed local image URL.

    Accepted: a relative path starting with one of ``prefixes`` or an absolute
    http(s) URL whose origin is in ``allowed_origin_keys`` and whose path starts
    with one of ``prefixes``.  Query strings, fragments, credentials, encoded
    traversal and backslashes are rejected.
    """
    raw = str(url or "").strip()
    if not raw or len(raw) > MAX_URL_LENGTH:
        raise AssetValidationError(allowed_message)
    if any(ord(c) < 32 or ord(c) == 127 for c in raw):
        raise AssetValidationError(allowed_message)
    if raw.lower().startswith(("http://", "https://")):
        parts = urlsplit(raw)
        if parts.username or parts.password or parts.query or parts.fragment:
            raise AssetValidationError(allowed_message)
        key = _origin_key(f"{parts.scheme}://{parts.netloc}")
        if key is None or key not in allowed_origin_keys:
            raise AssetValidationError(allowed_message)
        path = unquote(parts.path)
    elif raw.startswith("/"):
        path = unquote(raw)
    else:
        raise AssetValidationError(allowed_message)
    if "\\" in path or "?" in path or "#" in path:
        raise AssetValidationError(allowed_message)
    for prefix in prefixes:
        if path.startswith(prefix):
            rel = _normalize_rel_path(path[len(prefix):])
            return prefix, rel
    raise AssetValidationError(allowed_message)


def _sniff_mime(payload: bytes) -> str | None:
    if payload.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if payload.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if payload.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(payload) >= 12 and payload[:4] == b"RIFF" and payload[8:12] == b"WEBP":
        return "image/webp"
    return None


def _inspect_image(payload: bytes) -> tuple[str, int, int]:
    """Strict magic + header verification.  Returns (mime, width, height)."""
    mime = _sniff_mime(payload)
    if mime is None:
        raise AssetUnsupportedTypeError("仅支持 PNG / JPEG / WebP / GIF 图片")
    try:
        with warnings.catch_warnings():
            # Pillow warns above MAX_IMAGE_PIXELS and errors at twice that;
            # treat the warning as a hard reject so giant headers cannot slip in.
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(payload)) as image:
                fmt = str(image.format or "").upper()
                width, height = image.size
                image.verify()
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise AssetTooLargeError("图片像素过大，无法保存") from None
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
        raise AssetValidationError("图片内容损坏或不是有效图片") from None
    format_mime = _FORMAT_TO_MIME.get(fmt)
    if format_mime is None:
        raise AssetUnsupportedTypeError("仅支持 PNG / JPEG / WebP / GIF 图片")
    if format_mime != mime:
        raise AssetValidationError("图片内容损坏或不是有效图片")
    width, height = int(width), int(height)
    if width <= 0 or height <= 0:
        raise AssetValidationError("图片尺寸无效")
    if width > MAX_IMAGE_EDGE or height > MAX_IMAGE_EDGE:
        raise AssetTooLargeError(
            "图片尺寸过大，无法保存",
            width=width,
            height=height,
            max_edge=MAX_IMAGE_EDGE,
        )
    return mime, width, height


def _like_pattern(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _asset_dict(row: UserAssetModel) -> dict[str, Any]:
    return {
        "id": int(row.id or 0),
        "call_id": str(row.call_id or ""),
        "url": str(row.url or ""),
        "thumb_url": str(row.thumb_url or ""),
        "kind": str(row.kind or _ALLOWED_KIND),
        "model": str(row.model or ""),
        "prompt": str(row.prompt or ""),
        "source": str(row.source or "manual"),
        "path": str(row.path or ""),
        "bytes": int(row.bytes or 0),
        "sha256": str(row.sha256 or ""),
        "width": int(row.width or 0),
        "height": int(row.height or 0),
        "created_at": str(row.created_at or ""),
    }


def _normalize_ids(ids: Iterable[object] | None) -> list[int]:
    if ids is None or isinstance(ids, (str, bytes)):
        raise AssetValidationError("资产 ID 列表无效")
    result: list[int] = []
    seen: set[int] = set()
    try:
        items = list(ids)
    except TypeError as exc:
        raise AssetValidationError("资产 ID 列表无效") from exc
    for raw in items:
        if isinstance(raw, bool):
            raise AssetValidationError("资产 ID 无效")
        try:
            value = int(raw)
        except (TypeError, ValueError) as exc:
            raise AssetValidationError("资产 ID 无效") from exc
        if value <= 0:
            raise AssetValidationError("资产 ID 无效")
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result


def _archive_name(row: UserAssetModel, suffix: str) -> str:
    """``0042-model.png``: id prefix guarantees uniqueness, label is sanitized."""
    label = re.sub(r"[^A-Za-z0-9_-]+", "-", str(row.model or "")).strip("-_").lower()[:24]
    label = label or "image"
    safe_suffix = suffix.lower() if suffix.lower() in _SUPPORTED_SUFFIXES else ".png"
    return f"{int(row.id):04d}-{label}{safe_suffix}"


def _relative_path_from_url(url: object) -> str:
    raw = str(url or "").strip()
    if not raw.startswith("/images/"):
        return ""
    return _normalize_rel_path(raw[len("/images/"):])


# --------------------------------------------------------------------------- service


class UserAssetService:
    def __init__(
        self,
        database_url: str | None = None,
        *,
        images_dir: str | Path | None = None,
        quota_bytes: int | None = None,
        max_asset_bytes: int | None = None,
    ) -> None:
        self.database_url = database_url or resolve_database_url()
        self.engine = initialize_application_database(self.database_url)
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)
        self._images_dir = Path(images_dir) if images_dir is not None else None
        self._quota_override = int(quota_bytes) if quota_bytes is not None else None
        self._max_asset_override = int(max_asset_bytes) if max_asset_bytes is not None else None
        self._default_quota_bytes = (
            self._quota_override
            if self._quota_override is not None
            else _env_positive_int(_QUOTA_ENV_NAMES, DEFAULT_QUOTA_BYTES)
        )
        self._default_max_asset_bytes = (
            self._max_asset_override
            if self._max_asset_override is not None
            else _env_positive_int(_MAX_ASSET_ENV_NAMES, DEFAULT_MAX_ASSET_BYTES)
        )
        self._mutex = threading.RLock()

    # ------------------------------------------------------------------ config
    @property
    def images_dir(self) -> Path:
        if self._images_dir is not None:
            return self._images_dir
        from services.config import config

        return config.images_dir

    @property
    def max_asset_bytes(self) -> int:
        return self._default_max_asset_bytes

    def _quota_limit(self, db: Any, user_id: str) -> int:
        if self._quota_override is not None:
            return self._quota_override
        row = db.get(UserAssetQuotaModel, user_id)
        if row is not None:
            value = int(row.quota_bytes or 0)
            if value > 0:
                return value
        return self._default_quota_bytes

    def quota_bytes_for(self, user_id: object) -> int:
        uid = _clean_user_id(user_id)
        with self.Session() as db:
            return self._quota_limit(db, uid)

    def set_quota(self, user_id: object, quota_bytes: object) -> int:
        """Set a per-user override; ``0`` removes it (installation default)."""
        uid = _clean_user_id(user_id)
        try:
            value = int(quota_bytes)  # type: ignore[arg-type]
        except (TypeError, ValueError) as exc:
            raise AssetValidationError("配额值无效") from exc
        if value < 0:
            raise AssetValidationError("配额值无效")
        with self._mutex, self.Session() as db:
            row = db.get(UserAssetQuotaModel, uid)
            if value == 0:
                if row is not None:
                    db.delete(row)
                    db.commit()
                return 0
            now = beijing_now_str()
            if row is None:
                db.add(UserAssetQuotaModel(user_id=uid, quota_bytes=value, updated_at=now))
            else:
                row.quota_bytes = value
                row.updated_at = now
            db.commit()
        return value

    def quota(self, user_id: object) -> dict[str, int]:
        uid = _clean_user_id(user_id)
        with self.Session() as db:
            limit_bytes = self._quota_limit(db, uid)
            used = db.query(func.coalesce(func.sum(UserAssetModel.bytes), 0)).filter(
                UserAssetModel.user_id == uid,
                UserAssetModel.deleted_at == "",
            ).scalar()
            count = db.query(func.count(UserAssetModel.id)).filter(
                UserAssetModel.user_id == uid,
                UserAssetModel.deleted_at == "",
            ).scalar()
        used_bytes = int(used or 0)
        return {
            "used_bytes": used_bytes,
            "limit_bytes": int(limit_bytes),
            "remaining_bytes": max(0, int(limit_bytes) - used_bytes),
            "asset_count": int(count or 0),
        }

    # -------------------------------------------------------------------- read
    def list(
        self,
        user_id: object,
        limit: int = 24,
        offset: int = 0,
        source: str = "",
        search: str = "",
    ) -> dict[str, Any]:
        uid = _clean_user_id(user_id)
        try:
            limit_value = int(limit)
            offset_value = int(offset)
        except (TypeError, ValueError) as exc:
            raise AssetValidationError("分页参数无效") from exc
        if limit_value < 1 or limit_value > ALLOWED_LIST_LIMIT:
            raise AssetValidationError("limit 必须在 1-100 之间")
        if offset_value < 0:
            raise AssetValidationError("offset 不能为负数")
        source_filter = _clean_source(source, allow_empty=True)
        term = str(search or "").strip()
        if len(term) > MAX_SEARCH_LENGTH:
            raise AssetValidationError("搜索词过长", max_length=MAX_SEARCH_LENGTH)

        with self.Session() as db:
            query = db.query(UserAssetModel).filter(
                UserAssetModel.user_id == uid,
                UserAssetModel.deleted_at == "",
            )
            if source_filter:
                query = query.filter(UserAssetModel.source == source_filter)
            if term:
                like = _like_pattern(term)
                query = query.filter(
                    or_(
                        UserAssetModel.prompt.ilike(like, escape="\\"),
                        UserAssetModel.model.ilike(like, escape="\\"),
                        UserAssetModel.source.ilike(like, escape="\\"),
                        UserAssetModel.call_id.ilike(like, escape="\\"),
                        UserAssetModel.url.ilike(like, escape="\\"),
                    )
                )
            total = int(query.count())
            rows = (
                query.order_by(UserAssetModel.created_at.desc(), UserAssetModel.id.desc())
                .offset(offset_value)
                .limit(limit_value)
                .all()
            )
            items = [_asset_dict(row) for row in rows]
        return {
            "items": items,
            "total": total,
            "limit": limit_value,
            "offset": offset_value,
        }

    def get(self, user_id: object, asset_id: object) -> dict[str, Any] | None:
        uid = _clean_user_id(user_id)
        try:
            aid = int(asset_id)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return None
        if aid <= 0:
            return None
        with self.Session() as db:
            row = (
                db.query(UserAssetModel)
                .filter(
                    UserAssetModel.id == aid,
                    UserAssetModel.user_id == uid,
                    UserAssetModel.deleted_at == "",
                )
                .first()
            )
            return _asset_dict(row) if row is not None else None

    # ------------------------------------------------------------------- write
    def add(
        self,
        user_id: object,
        url: object,
        *,
        thumb_url: object = None,
        call_id: object = "",
        kind: object = "image",
        model: object = "",
        prompt: object = "",
        source: object = "manual",
        width: object = 0,
        height: object = 0,
        allowed_origins: Iterable[str] | None = None,
    ) -> tuple[dict[str, Any], bool]:
        """Bind a local image URL to ``user_id``.

        Returns ``(asset, created)``; a duplicate (same canonical URL or same
        sha256 for this user) returns the existing active asset with
        ``created=False``.  ``width``/``height`` are accepted for caller
        convenience but the values actually stored are server-measured.
        """
        uid = _clean_user_id(user_id)
        kind_value = str(kind or _ALLOWED_KIND).strip().lower()
        if kind_value != _ALLOWED_KIND:
            raise AssetValidationError("当前仅支持图片资产", field="kind")
        call_value = _clean_text(call_id, field="call_id", limit=128)
        model_value = _clean_text(model, field="模型名", limit=200)
        prompt_value = _clean_text(prompt, field="提示词", limit=MAX_PROMPT_LENGTH, allow_newlines=True)
        source_value = _clean_source(source)

        origin_keys = _origin_keys(allowed_origins)
        _, rel = _extract_relative_path(
            url,
            prefixes=("/images/",),
            allowed_origin_keys=origin_keys,
            allowed_message="仅接受本站 /images/ 图片地址",
        )
        canonical_url = f"/images/{rel}"

        canonical_thumb = f"/image-thumbnails/{rel}"
        if thumb_url is not None and str(thumb_url).strip():
            thumb_prefix, thumb_rel = _extract_relative_path(
                thumb_url,
                prefixes=("/image-thumbnails/", "/images/"),
                allowed_origin_keys=origin_keys,
                allowed_message="缩略图仅接受本站图片地址",
            )
            canonical_thumb = f"{thumb_prefix}{thumb_rel}"

        path = _resolve_image_path(self.images_dir, rel)
        try:
            info = path.stat()
        except OSError as exc:
            raise AssetNotFoundError("图片不存在或已被清理") from exc
        if not path.is_file():
            raise AssetNotFoundError("图片不存在或已被清理")
        if info.st_size <= 0:
            raise AssetValidationError("图片文件为空")
        if info.st_size > self.max_asset_bytes:
            raise AssetTooLargeError(
                "单张图片超过大小上限",
                bytes=int(info.st_size),
                limit_bytes=self.max_asset_bytes,
            )
        try:
            payload = path.read_bytes()
        except OSError as exc:
            raise AssetNotFoundError("图片不存在或已被清理") from exc
        size = len(payload)
        if size <= 0:
            raise AssetValidationError("图片文件为空")
        if size > self.max_asset_bytes:
            raise AssetTooLargeError(
                "单张图片超过大小上限",
                bytes=size,
                limit_bytes=self.max_asset_bytes,
            )

        mime, measured_width, measured_height = _inspect_image(payload)
        suffix = PurePosixPath(rel).suffix.lower()
        if suffix not in _IMAGE_MIME_SUFFIXES.get(mime, set()):
            raise AssetValidationError("图片扩展名与内容类型不一致")
        digest = hashlib.sha256(payload).hexdigest()

        with self._mutex:
            with self.Session() as db:
                existing = self._find_active_duplicate(db, uid, canonical_url, digest)
                if existing is not None:
                    return _asset_dict(existing), False
                limit_bytes = self._quota_limit(db, uid)
                used = db.query(func.coalesce(func.sum(UserAssetModel.bytes), 0)).filter(
                    UserAssetModel.user_id == uid,
                    UserAssetModel.deleted_at == "",
                ).scalar()
                used_bytes = int(used or 0)
                if used_bytes + size > limit_bytes:
                    raise AssetQuotaExceededError(
                        "资产库空间不足",
                        used_bytes=used_bytes,
                        limit_bytes=int(limit_bytes),
                        needed_bytes=size,
                    )
                row = UserAssetModel(
                    user_id=uid,
                    call_id=call_value,
                    url=canonical_url,
                    thumb_url=canonical_thumb,
                    kind=kind_value,
                    model=model_value,
                    prompt=prompt_value,
                    source=source_value,
                    path=rel,
                    bytes=size,
                    sha256=digest,
                    width=measured_width,
                    height=measured_height,
                    created_at=beijing_now_str(),
                    deleted_at="",
                )
                db.add(row)
                try:
                    db.commit()
                except IntegrityError:
                    # A concurrent writer won the sha256 race; return its row.
                    db.rollback()
                    existing = self._find_active_duplicate(db, uid, canonical_url, digest)
                    if existing is not None:
                        return _asset_dict(existing), False
                    raise
                db.refresh(row)
                return _asset_dict(row), True

    # Familiar alias: callers may use ``save`` instead of ``add``.
    save = add

    @staticmethod
    def _find_active_duplicate(
        db: Any,
        user_id: str,
        canonical_url: str,
        digest: str,
    ) -> UserAssetModel | None:
        return (
            db.query(UserAssetModel)
            .filter(
                UserAssetModel.user_id == user_id,
                UserAssetModel.deleted_at == "",
                or_(
                    UserAssetModel.url == canonical_url,
                    UserAssetModel.sha256 == digest,
                ),
            )
            .order_by(UserAssetModel.id.asc())
            .first()
        )

    def delete(self, user_id: object, asset_id: object) -> bool:
        """Soft-delete the caller's own metadata row; never touches the image file."""
        uid = _clean_user_id(user_id)
        try:
            aid = int(asset_id)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return False
        if aid <= 0:
            return False
        with self._mutex, self.Session() as db:
            row = (
                db.query(UserAssetModel)
                .filter(
                    UserAssetModel.id == aid,
                    UserAssetModel.user_id == uid,
                    UserAssetModel.deleted_at == "",
                )
                .first()
            )
            if row is None:
                return False
            row.deleted_at = beijing_now_str()
            db.commit()
            return True

    # ------------------------------------------------------- generation capture
    def capture_generated_result(
        self,
        user_id: object,
        urls: str | Iterable[str] | None,
        *,
        thumb_urls: Iterable[str | None] | None = None,
        call_id: object = "",
        model: object = "",
        prompt: object = "",
        source: object = "generated",
        kind: object = "image",
        allowed_origins: Iterable[str] | None = None,
    ) -> dict[str, Any]:
        """Best-effort save of generated image URLs for a user.

        Intended for the generation pipelines once wired.  Never raises for a
        single bad URL: each failure is returned in ``errors`` and logged, so
        a broken asset entry can never break image delivery.  Callers should
        pass local result URLs (Phase2-E media localizer) plus the same
        ``allowed_origins`` the API uses.
        """
        if urls is None:
            raw_items: list[object] = []
        elif isinstance(urls, str):
            raw_items = [urls]
        else:
            raw_items = list(urls)
        url_list = [str(item).strip() for item in raw_items if str(item or "").strip()]
        thumb_list = list(thumb_urls) if thumb_urls is not None else []

        created = 0
        duplicates = 0
        failed = 0
        items: list[dict[str, Any]] = []
        errors: list[dict[str, str]] = []
        for index, item_url in enumerate(url_list):
            thumb = thumb_list[index] if index < len(thumb_list) else None
            try:
                asset, is_new = self.add(
                    user_id,
                    item_url,
                    thumb_url=thumb,
                    call_id=call_id,
                    kind=kind,
                    model=model,
                    prompt=prompt,
                    source=source,
                    allowed_origins=allowed_origins,
                )
            except UserAssetError as exc:
                failed += 1
                errors.append({"url": item_url, "code": exc.code, "error": str(exc)})
                logger.warning({
                    "event": "user_asset_capture_failed",
                    "code": exc.code,
                    "error": str(exc)[:300],
                })
                continue
            except Exception as exc:  # noqa: BLE001 - capture must never break generation
                failed += 1
                errors.append({
                    "url": item_url,
                    "code": "asset_internal_error",
                    "error": "资产保存失败",
                })
                logger.warning({
                    "event": "user_asset_capture_error",
                    "error": type(exc).__name__,
                })
                continue
            if is_new:
                created += 1
            else:
                duplicates += 1
            items.append(asset)
        return {
            "created": created,
            "duplicates": duplicates,
            "failed": failed,
            "items": items,
            "errors": errors,
        }

    # ------------------------------------------------------------------ export
    def prepare_export(self, user_id: object, ids: Iterable[object] | None) -> AssetExport:
        """Validate ownership and build a seekable, spooled ZIP for streaming."""
        uid = _clean_user_id(user_id)
        ordered_ids = _normalize_ids(ids)
        if not ordered_ids:
            raise AssetValidationError("请选择要导出的资产")
        if len(ordered_ids) > EXPORT_MAX_ASSETS:
            raise AssetExportLimitError(
                f"一次最多导出 {EXPORT_MAX_ASSETS} 张资产",
                count=len(ordered_ids),
                limit=EXPORT_MAX_ASSETS,
            )
        with self.Session() as db:
            rows = (
                db.query(UserAssetModel)
                .filter(
                    UserAssetModel.user_id == uid,
                    UserAssetModel.id.in_(ordered_ids),
                    UserAssetModel.deleted_at == "",
                )
                .all()
            )
        by_id = {int(row.id): row for row in rows}
        # All-or-nothing: a foreign/missing id must not reveal whether it exists.
        if any(asset_id not in by_id for asset_id in ordered_ids):
            raise AssetNotFoundError("资产不存在或无权访问")
        ordered_rows = [by_id[asset_id] for asset_id in ordered_ids]

        files: list[tuple[UserAssetModel, Path]] = []
        total_bytes = 0
        for row in ordered_rows:
            try:
                rel = str(row.path or "") or _relative_path_from_url(row.url)
                if not rel:
                    raise AssetValidationError("图片路径无效")
                rel = _normalize_rel_path(rel)
                path = _resolve_image_path(self.images_dir, rel)
                info = path.stat()
            except (AssetValidationError, OSError) as exc:
                raise AssetNotFoundError(
                    "资产文件已丢失",
                    asset_id=int(row.id),
                ) from exc
            if not path.is_file():
                raise AssetNotFoundError("资产文件已丢失", asset_id=int(row.id))
            total_bytes += int(info.st_size)
            files.append((row, path))
        if total_bytes > EXPORT_MAX_BYTES:
            raise AssetExportLimitError(
                f"一次最多导出 {EXPORT_MAX_BYTES // (1024 * 1024)} MB 资产",
                total_bytes=total_bytes,
                limit_bytes=EXPORT_MAX_BYTES,
            )

        handle: BinaryIO = tempfile.SpooledTemporaryFile(max_size=16 * 1024 * 1024, mode="w+b")
        try:
            with zipfile.ZipFile(handle, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
                used_names: set[str] = set()
                for row, path in files:
                    name = _archive_name(row, path.suffix)
                    if name in used_names:  # defensive: ids are unique after normalization
                        stem, dot, suffix = name.partition(".")
                        counter = 2
                        while f"{stem}-{counter}{dot}{suffix}" in used_names:
                            counter += 1
                        name = f"{stem}-{counter}{dot}{suffix}"
                    used_names.add(name)
                    archive.write(path, arcname=name)
            size = int(handle.tell())
            handle.seek(0)
        except Exception:
            handle.close()
            raise
        filename = f"user-assets-{beijing_now_str('%Y%m%d-%H%M%S')}.zip"
        return AssetExport(
            filename=filename,
            fileobj=handle,
            size_bytes=size,
            asset_count=len(ordered_rows),
        )

    def export_zip(self, user_id: object, ids: Iterable[object] | None) -> bytes:
        """Return the ZIP as bytes (convenience wrapper around ``prepare_export``)."""
        export = self.prepare_export(user_id, ids)
        try:
            return export.fileobj.read()
        finally:
            export.close()

    # ------------------------------------------------------- cleanup reference
    def referenced_paths(self, *, user_id: object | None = None) -> set[str]:
        """Active asset paths; hook for image cleanup reference protection.

        Not wired into retention cleanup yet (owned by the cleanup task).  The
        set contains relative paths under ``images_dir``.
        """
        with self.Session() as db:
            query = db.query(UserAssetModel.path).filter(
                UserAssetModel.deleted_at == "",
                UserAssetModel.path != "",
            )
            if user_id is not None:
                query = query.filter(UserAssetModel.user_id == _clean_user_id(user_id))
            return {str(path) for (path,) in query.all() if path}


user_asset_service = UserAssetService()


__all__ = [
    "AssetExport",
    "AssetExportLimitError",
    "AssetNotFoundError",
    "AssetQuotaExceededError",
    "AssetTooLargeError",
    "AssetUnsupportedTypeError",
    "AssetValidationError",
    "DEFAULT_MAX_ASSET_BYTES",
    "DEFAULT_QUOTA_BYTES",
    "EXPORT_MAX_ASSETS",
    "EXPORT_MAX_BYTES",
    "UserAssetError",
    "UserAssetService",
    "user_asset_service",
]
