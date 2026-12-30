from __future__ import annotations

import hashlib
import io
import os
import time
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import timedelta
from heapq import heappop, heappush
from pathlib import Path, PurePosixPath, PureWindowsPath
from threading import Condition, Event, Lock, Thread
from typing import Callable, Iterator
from urllib.parse import quote, urlparse
from uuid import uuid4

from curl_cffi import requests
from fastapi import HTTPException
from PIL import Image, ImageOps

from services import gateway_client
from services.config import DATA_DIR, DEFAULT_IMAGE_STORAGE, config
from services.image_failure import ImageFailureError, image_failure
from services.imagebed_client import (
    ImagebedClient,
    ImagebedError,
    download_imagebed_bytes,
    looks_masked_secret,
)
from services.json_file import read_json_object, write_json_file
from services.r2_client import CloudflareR2Client, R2Error
from services.storage.file_lock import interprocess_lock
from services.storage.image_storage_target_repository import (
    ImageStorageTarget,
    image_storage_target_repository,
)
from utils.image_tokens import image_extension_for_mime, image_mime_type
from utils.log import logger
from utils.timezone import (
    beijing_datetime_from_timestamp,
    beijing_now,
    beijing_now_str,
    parse_to_beijing_naive,
)

IMAGE_INDEX_FILE = DATA_DIR / "image_index.json"
IMAGE_INDEX_LOCK = Lock()
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
_IMAGE_EXTENSION_SUFFIXES = tuple(sorted(IMAGE_EXTENSIONS))
IMAGE_SYNC_MERGE_BATCH_SIZE = 64
IMAGE_MUTATION_BATCH_SIZE = 16

# Async PHP image-bed upload (1.9.50).  The production link to the domestic
# image bed measured ~11-15KB/s, so uploading the original inline blew past the
# 60s client deadline.  Generation now writes the local original only and a
# daemon worker pushes a compressed delivery copy afterwards.
IMAGEBED_UPLOAD_RETRY_DELAYS = (30.0, 120.0, 300.0)
IMAGEBED_UPLOAD_MAX_RETRIES = len(IMAGEBED_UPLOAD_RETRY_DELAYS)
IMAGEBED_UPLOAD_TIMEOUT_FLOOR = 300.0
IMAGEBED_UPLOAD_IDLE_WAIT_SECS = 1.0
IMAGEBED_UPLOAD_PENDING_SCAN_SECS = 60.0
# URL-mode responses must return the image-bed link once the upload succeeds,
# and the local fallback only after the uploader records a terminal failure.
# Pending / retrying uploads are not failures, so there is no default time
# limit: 0 means wait until ``remote_url`` or ``imagebed_failed`` (or an item
# that is no longer pending) appears.  The old 120s/240s windows returned the
# local URL while a slow upload or a retry backoff was still running.
# IMAGEBED_URL_WAIT_SECONDS (and IMAGEBED_URL_WAIT_LARGE_SECONDS for >=6MiB
# assets) remain explicit operator-only debug/rollback caps; 0 = no limit.
IMAGEBED_URL_WAIT_SECS = 0.0
IMAGEBED_URL_WAIT_LARGE_SECS = 0.0
IMAGEBED_URL_WAIT_LARGE_MIN_BYTES = 6 * 1024 * 1024
# PHP image bed default IMAGE_BED_MAX_BYTES (32 MiB, see imagebed/config.example.php).
# A delivery payload above this limit is rejected by the image bed with HTTP
# 413 and can never upload; checking it upfront avoids four futile retry rounds
# (30/120/300s) on a permanent rejection.  URL-mode waiters now wait for that
# recorded terminal failure and then take the local fallback.  Measured
# 2026-12-16 12:48~12:58: 33.5MiB/33.6MB 4K originals.
IMAGEBED_MAX_UPLOAD_BYTES = 32 * 1024 * 1024
# Legacy backlog thresholds kept importable for diagnostics.  A backlog no
# longer short-circuits the URL wait: queued / retrying uploads are still in
# progress, so URL mode keeps waiting for the terminal outcome.
IMAGEBED_URL_WAIT_BACKLOG_MAX = 8
IMAGEBED_URL_WAIT_BACKLOG_AGE_SECS = 90.0
# Only log successful waits that actually held the request for a while.
IMAGEBED_URL_WAIT_SLOW_LOG_SECS = 30.0
# Delivery copies above this edge get a slightly lower WebP quality: at 4K the
# upload is the bottleneck, and the local original still keeps full quality.
IMAGEBED_DELIVERY_LARGE_EDGE = 2_048
IMAGEBED_DELIVERY_LARGE_QUALITY = 82
IMAGEBED_DELIVERY_MAX_EDGE_LIMIT = 16_384
IMAGEBED_DELIVERY_QUALITY_MIN = 50
IMAGEBED_DELIVERY_QUALITY_MAX = 100


class ImageStorageError(RuntimeError):
    pass


class ImageBatchDeleteError(RuntimeError):
    def __init__(self, cause: Exception, completed_rels: set[str]) -> None:
        super().__init__(str(cause))
        self.cause = cause
        self.completed_rels = frozenset(completed_rels)


@dataclass(frozen=True)
class StoredImage:
    rel: str
    url: str
    storage: str
    size: int


@dataclass(frozen=True)
class LocalCopyRemoval:
    rel: str
    size: int
    remote_remains: bool


@dataclass(frozen=True)
class DeleteMutationResult:
    completed: bool
    removed: bool
    retry_remote: bool = False


def _clean(value: object) -> str:
    return str(value or "").strip()


def _normalize_bool_setting(value: object, default: bool = False) -> bool:
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"1", "true", "yes", "on"}:
            return True
        if lowered in {"0", "false", "no", "off"}:
            return False
        return default
    if value is None:
        return default
    return bool(value)


def _indexed_size(item: dict[str, object]) -> int:
    try:
        return max(0, int(item.get("size") or 0))
    except (TypeError, ValueError, OverflowError):
        return 0


def _to_int(value: object, default: int = 0) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return default


def _to_float(value: object, default: float = 0.0) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return default


def _setting_int(
    settings: dict[str, object],
    key: str,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    raw = settings.get(key)
    value = default if raw in (None, "") else _to_int(raw, default)
    return max(minimum, min(maximum, value))


def _normalize_imagebed_usage(data: object) -> dict[str, object]:
    source = data if isinstance(data, dict) else {}
    total_bytes = _to_int(source.get("total_bytes"))
    total_mb = _to_float(source.get("total_mb"), round(total_bytes / (1024 * 1024), 2))
    by_day: list[dict[str, object]] = []
    raw_days = source.get("by_day")
    if isinstance(raw_days, list):
        for entry in raw_days:
            if not isinstance(entry, dict):
                continue
            by_day.append({
                "date": _clean(entry.get("date")),
                "count": _to_int(entry.get("count")),
                "bytes": _to_int(entry.get("bytes")),
            })
    oldest_at = _clean(source.get("oldest_at"))
    newest_at = _clean(source.get("newest_at"))
    return {
        "images": _to_int(source.get("images")),
        "thumbs": _to_int(source.get("thumbs")),
        "total_files": _to_int(source.get("total_files")),
        "total_bytes": total_bytes,
        "total_mb": total_mb,
        "oldest_at": oldest_at or None,
        "newest_at": newest_at or None,
        "by_day": by_day,
    }


def _raise_if_save_deadline_elapsed(deadline_monotonic: float | None) -> None:
    if (
        deadline_monotonic is not None
        and deadline_monotonic > 0
        and time.monotonic() >= deadline_monotonic
    ):
        raise ImageFailureError(
            "image request deadline exceeded before asset storage",
            failure=image_failure("task_interrupted"),
        )


def _now_iso() -> str:
    return beijing_now_str()


def _mtime_date(path: Path) -> str:
    return beijing_datetime_from_timestamp(path.stat().st_mtime).strftime("%Y-%m-%d")


def _mtime_datetime(path: Path) -> str:
    return beijing_datetime_from_timestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")


def normalize_image_relative_path(path: str) -> str:
    raw = str(path or "").strip()
    value = raw.replace("\\", "/")
    windows_path = PureWindowsPath(raw)
    if (
        not value
        or value.startswith("/")
        or bool(windows_path.drive)
        or bool(windows_path.root)
        or any(ord(char) < 32 for char in value)
    ):
        raise HTTPException(status_code=404, detail="image not found")
    parts = value.split("/")
    if any(part in {"", ".", ".."} or ":" in part for part in parts):
        raise HTTPException(status_code=404, detail="image not found")
    return PurePosixPath(*parts).as_posix()


def _image_dimensions(payload: bytes) -> tuple[int, int] | None:
    try:
        with Image.open(io.BytesIO(payload)) as image:
            return image.size
    except Exception:
        return None


def imagebed_delivery_settings(settings: dict[str, object]) -> tuple[int, int]:
    """Return ``(max_edge, quality)`` for the image-bed delivery copy."""
    max_edge = _setting_int(
        settings,
        "imagebed_delivery_max_edge",
        int(DEFAULT_IMAGE_STORAGE["imagebed_delivery_max_edge"]),
        0,
        IMAGEBED_DELIVERY_MAX_EDGE_LIMIT,
    )
    quality = _setting_int(
        settings,
        "imagebed_delivery_quality",
        int(DEFAULT_IMAGE_STORAGE["imagebed_delivery_quality"]),
        IMAGEBED_DELIVERY_QUALITY_MIN,
        IMAGEBED_DELIVERY_QUALITY_MAX,
    )
    return max_edge, quality


def build_imagebed_delivery_copy(
    payload: bytes,
    *,
    max_edge: int,
    quality: int,
) -> tuple[bytes, str]:
    """Build the compressed WebP delivery copy for the image bed.

    Returns ``(bytes, ".webp")`` on success and ``(original, "")`` when the
    image must be delivered untouched: compression disabled (``max_edge <= 0``),
    an animated GIF/WebP (frames would be lost), a decoding failure, or a copy
    that is not smaller than the original.  The caller keeps the local original
    either way, so this function never mutates the source bytes.
    """
    if max_edge <= 0 or not payload:
        return payload, ""
    try:
        with Image.open(io.BytesIO(payload)) as image:
            image_format = str(image.format or "").upper()
            # Never flatten an animation (GIF / animated WebP / APNG) into a
            # single still frame; those are delivered untouched.
            if image_format == "GIF" or bool(getattr(image, "is_animated", False)):
                return payload, ""
            image.load()
            frame = ImageOps.exif_transpose(image)
            if frame.mode not in {"RGB", "RGBA"}:
                has_alpha = "A" in frame.getbands() or "transparency" in frame.info
                frame = frame.convert("RGBA" if has_alpha else "RGB")
            frame.thumbnail((max_edge, max_edge), Image.LANCZOS)
            delivery_quality = max(
                IMAGEBED_DELIVERY_QUALITY_MIN,
                min(IMAGEBED_DELIVERY_QUALITY_MAX, quality),
            )
            if max(frame.size) > IMAGEBED_DELIVERY_LARGE_EDGE:
                # 4K-ish copies dominate the upload time; a small quality
                # reduction keeps the narrow-link push feasible while the local
                # original retains the full fidelity.
                delivery_quality = min(delivery_quality, IMAGEBED_DELIVERY_LARGE_QUALITY)
            output = io.BytesIO()
            frame.save(
                output,
                format="WEBP",
                quality=delivery_quality,
                method=4,
            )
        compressed = output.getvalue()
    except Exception as exc:  # noqa: BLE001 - fall back to the original bytes
        logger.warning({
            "event": "imagebed_delivery_compress_failed",
            "error": (str(exc) or exc.__class__.__name__)[:300],
        })
        return payload, ""
    if not compressed or len(compressed) >= len(payload):
        return payload, ""
    return compressed, ".webp"


def imagebed_delivery_filename(filename: str, delivery_extension: str) -> str:
    """Name the delivery copy after the original, swapping the extension."""
    name = Path(_clean(filename) or "image").name
    if not delivery_extension:
        return name
    return f"{Path(name).stem}{delivery_extension}"


def _is_image_rel(path: str) -> bool:
    # Hot path: the index cleaner and gallery listing validate ~10k asset keys
    # per call, and the full validator below allocates Path objects, checks
    # every character and builds PurePosixPath.  Normalized relative asset
    # paths (ASCII, no absolute/drive/traversal/control/empty segments) can be
    # validated with a suffix check; anything unusual falls through to the
    # exact original validation so security semantics stay identical.
    raw = str(path or "").strip()
    if (
        raw
        and not raw.startswith("/")
        and "\\" not in raw
        and ":" not in raw
        and "//" not in raw
        and not raw.startswith("./")
        and not raw.startswith("../")
        and "/." not in raw
        and raw.isascii()
        and raw.isprintable()
    ):
        return raw.lower().endswith(_IMAGE_EXTENSION_SUFFIXES)
    try:
        safe_rel = normalize_image_relative_path(path)
    except HTTPException:
        return False
    return Path(safe_rel).suffix.lower() in IMAGE_EXTENSIONS


def image_local_path(relative_path: str, *, require_file: bool = False) -> Path:
    rel = normalize_image_relative_path(relative_path)
    root = config.images_dir.resolve()
    path = (root / rel).resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="image not found") from exc
    if require_file and not path.is_file():
        raise HTTPException(status_code=404, detail="image not found")
    return path


def _read_json_object(path: Path) -> dict[str, object]:
    data = read_json_object(path, name=path.name)
    return data if isinstance(data, dict) else {}


def _write_json_object(path: Path, data: dict[str, object]) -> None:
    write_json_file(path, data)


class WebDAVClient:
    def __init__(self, settings: dict[str, object]):
        self.url = _clean(settings.get("webdav_url")).rstrip("/")
        self.username = _clean(settings.get("webdav_username"))
        self.password = _clean(settings.get("webdav_password"))
        self.root_path = _clean(settings.get("webdav_root_path")).strip("/")
        self.session = requests.Session()

    def _auth_kwargs(self) -> dict[str, object]:
        return {"auth": (self.username, self.password)} if self.username or self.password else {}

    def _request(self, method: str, url: str, **kwargs):
        response = self.session.request(method, url, timeout=30, **self._auth_kwargs(), **kwargs)
        if response.status_code >= 400 and not (method == "MKCOL" and response.status_code in {405}):
            raise ImageStorageError(f"WebDAV {method} failed: HTTP {response.status_code}")
        return response

    def remote_url(self, rel: str = "") -> str:
        parts = [
            part
            for part in [
                self.root_path,
                normalize_image_relative_path(rel) if rel else "",
            ]
            if part
        ]
        encoded = "/".join(quote(part, safe="") for item in parts for part in item.split("/") if part)
        return f"{self.url}/{encoded}" if encoded else self.url

    def ensure_dirs(self, rel: str) -> None:
        parts = [
            part
            for part in [
                self.root_path,
                Path(normalize_image_relative_path(rel)).parent.as_posix(),
            ]
            if part and part != "."
        ]
        current = self.url
        for item in "/".join(parts).split("/"):
            if not item:
                continue
            current = f"{current}/{quote(item, safe='')}"
            response = self.session.request("MKCOL", current, timeout=30, **self._auth_kwargs())
            if response.status_code in {201, 405}:
                continue
            if response.status_code >= 400:
                raise ImageStorageError(f"WebDAV MKCOL failed: HTTP {response.status_code}")

    def put(self, rel: str, payload: bytes, content_type: str = "image/png") -> str:
        self.ensure_dirs(rel)
        url = self.remote_url(rel)
        self._request("PUT", url, data=payload, headers={"Content-Type": content_type})
        return url

    def get(self, rel: str) -> bytes:
        response = self._request("GET", self.remote_url(rel))
        return bytes(response.content)

    def delete(self, rel: str) -> bool:
        response = self.session.request("DELETE", self.remote_url(rel), timeout=30, **self._auth_kwargs())
        if response.status_code in {200, 202, 204, 404}:
            return response.status_code != 404
        raise ImageStorageError(f"WebDAV DELETE failed: HTTP {response.status_code}")

    def test(self) -> dict[str, object]:
        if not self.url:
            return {"ok": False, "status": 0, "error": "WebDAV URL is required"}
        if urlparse(self.url).scheme not in {"http", "https"}:
            return {"ok": False, "status": 0, "error": "invalid WebDAV URL"}
        test_rel = ".chatgpt2api_webdav_test.txt"
        try:
            self.put(test_rel, b"chatgpt2api webdav test\n", content_type="text/plain")
            self.delete(test_rel)
            return {"ok": True, "status": 200, "error": None}
        except ImageStorageError as exc:
            return {"ok": False, "status": 0, "error": str(exc)}
        except Exception as exc:
            return {"ok": False, "status": 0, "error": str(exc) or exc.__class__.__name__}
        finally:
            self.session.close()


class ImageStorageService:
    def __init__(self, index_file: Path = IMAGE_INDEX_FILE):
        self.index_file = index_file
        self._index_lock = IMAGE_INDEX_LOCK
        # Parsed raw index cache keyed by (mtime_ns, size).  The gallery lists
        # ~11k assets per request and re-reading/parsing the 11MB JSON file on
        # every call dominated the remaining latency; _load_clean_index copies
        # each item before returning so callers can mutate their snapshot
        # freely without touching the cached raw records.
        self._raw_index_cache_lock = Lock()
        self._raw_index_cache: tuple[tuple[int, int], dict[str, dict[str, object]]] | None = None
        self._index_file_lock = index_file.with_suffix(index_file.suffix + ".lock")
        self._item_lock_dir = index_file.with_suffix(index_file.suffix + ".item-locks")
        self._sync_file_lock = index_file.with_suffix(index_file.suffix + ".sync.lock")
        self._remote_delete_file = index_file.with_suffix(index_file.suffix + ".remote-deletes.json")
        # Async image-bed upload state.  ``imagebed_upload_concurrency`` daemon
        # workers drain one shared due-time heap.  ``_imagebed_upload_scheduled``
        # holds assets queued in the heap and ``_imagebed_upload_inflight`` the
        # ones a worker is currently uploading, so the same asset is never
        # queued or uploaded twice concurrently (the slow link makes duplicate
        # uploads expensive).
        self._imagebed_upload_condition = Condition()
        self._imagebed_upload_heap: list[tuple[float, int, str]] = []
        self._imagebed_upload_scheduled: set[str] = set()
        self._imagebed_upload_inflight: set[str] = set()
        self._imagebed_upload_sequence = 0
        self._imagebed_upload_threads: list[Thread] = []
        self._imagebed_upload_next_worker_index = 0
        self._imagebed_upload_stop = Event()
        self._imagebed_upload_external_stop: Event | None = None

    @contextmanager
    def _index_guard(self) -> Iterator[None]:
        with self._index_lock:
            with interprocess_lock(self._index_file_lock):
                yield

    def _item_lock_path(self, rel: str) -> Path:
        safe_rel = normalize_image_relative_path(rel)
        stripe = hashlib.sha256(safe_rel.encode("utf-8")).hexdigest()[:2]
        return self._item_lock_dir / f"{stripe}.lock"

    @contextmanager
    def _item_guard(self, rel: str) -> Iterator[None]:
        with interprocess_lock(self._item_lock_path(rel)):
            yield

    @contextmanager
    def _item_guards(self, rels: list[str] | dict[str, object]) -> Iterator[None]:
        lock_paths = sorted({self._item_lock_path(rel) for rel in rels}, key=str)
        with ExitStack() as stack:
            for lock_path in lock_paths:
                stack.enter_context(interprocess_lock(lock_path))
            yield

    def settings(self) -> dict[str, object]:
        return config.get_image_storage_settings()

    def mode(self) -> str:
        return _clean(self.settings().get("mode")) or "local"

    def _r2_targets(self) -> list[ImageStorageTarget]:
        image_storage_target_repository.ensure_legacy_target(self.settings())
        targets = image_storage_target_repository.list(enabled_only=True)
        usage = self._r2_target_usage()
        targets.sort(key=lambda target: (usage.get(target.id, 0), target.id))
        return targets

    def _r2_target_usage(self) -> dict[str, int]:
        with self._index_guard():
            indexed = self._load_clean_index()
        usage: dict[str, int] = {}
        for item in indexed.values():
            target_id = _clean(item.get("r2_storage_id"))
            if target_id:
                usage[target_id] = usage.get(target_id, 0) + _indexed_size(item)
        return usage

    @staticmethod
    def _r2_key(target: ImageStorageTarget, rel: str) -> str:
        return f"{target.prefix.rstrip('/')}/{normalize_image_relative_path(rel)}"

    @staticmethod
    def _r2_url(target: ImageStorageTarget, key: str) -> str:
        if not target.public_base_url:
            return ""
        return f"{target.public_base_url.rstrip('/')}/{quote(key, safe='/')}"

    @staticmethod
    def _r2_url_for_item(item: dict[str, object]) -> str:
        return _clean(item.get("remote_url")) if _clean(item.get("r2_storage_id")) else ""

    @staticmethod
    def _r2_client(target: ImageStorageTarget) -> CloudflareR2Client:
        return CloudflareR2Client(target.client_settings(), timeout=float(target.upload_timeout_secs))

    @staticmethod
    def _imagebed_url_for_item(item: dict[str, object]) -> str:
        if bool(item.get("imagebed")) or _clean(item.get("imagebed_id")):
            return _clean(item.get("remote_url"))
        return ""

    @staticmethod
    def _imagebed_client(
        settings: dict[str, object],
        *,
        timeout: float | None = None,
    ) -> ImagebedClient:
        if timeout is None:
            return ImagebedClient(settings)
        return ImagebedClient(settings, timeout=timeout)

    @staticmethod
    def _imagebed_gateway_configured(settings: dict[str, object]) -> bool:
        """True when the Go gateway should own the image-bed operation.

        Requires the switch + GATEWAY_TOKEN (checked by gateway_client) plus a
        configured image bed; a missing image-bed config keeps the existing
        Python error path so the settings page still reports the real problem.
        """
        if not gateway_client.imagebed_gateway_enabled():
            return False
        return bool(_clean(settings.get("imagebed_base_url"))) and bool(
            _clean(settings.get("imagebed_token"))
        )

    @staticmethod
    def _imagebed_gateway_connection(
        settings: dict[str, object],
    ) -> tuple[str, str, str]:
        return (
            _clean(settings.get("imagebed_base_url")),
            _clean(settings.get("imagebed_api_path")) or "/GPT/api.php",
            _clean(settings.get("imagebed_token")),
        )

    @staticmethod
    def _log_imagebed_gateway_fallback(
        op: str,
        error: str,
        *,
        token: str = "",
    ) -> None:
        message = error
        if token:
            message = message.replace(token, "***")
        logger.warning({
            "event": "imagebed_gateway_fallback",
            "op": op,
            "error": message[:500],
        })

    def _upload_imagebed_via_gateway(
        self,
        settings: dict[str, object],
        rel: str,
        *,
        timeout_secs: float,
        filename: str,
        content_type: str,
        inline_data: bytes | None,
    ) -> dict[str, object] | None:
        """Try the Go gateway once; on any failure log and return None.

        The caller then runs the existing Python upload exactly once.  There is
        no inner retry loop here: transient retries stay on the worker's
        30/120/300s schedule, so a gateway outage cannot become a retry storm.
        """
        token = _clean(settings.get("imagebed_token"))
        try:
            meta = gateway_client.upload_imagebed(
                rel=rel,
                base_url=_clean(settings.get("imagebed_base_url")),
                api_path=_clean(settings.get("imagebed_api_path")) or "/GPT/api.php",
                token=token,
                public_base=_clean(settings.get("imagebed_public_base")),
                timeout_secs=timeout_secs,
                filename=filename,
                content_type=content_type,
                data=inline_data,
            )
        except Exception as exc:  # noqa: BLE001 - any failure falls back to Python
            error = str(exc) or exc.__class__.__name__
            if token:
                error = error.replace(token, "***")
            logger.warning({
                "event": "imagebed_gateway_fallback",
                "rel": rel,
                "error": error[:500],
            })
            return None
        attempts = _to_int(meta.pop("gateway_attempts", 0))
        elapsed_ms = _to_int(meta.pop("gateway_elapsed_ms", 0))
        if not _clean(meta.get("url")):
            logger.warning({
                "event": "imagebed_gateway_fallback",
                "rel": rel,
                "error": "图床网关返回数据缺少公开访问地址",
            })
            return None
        logger.info({
            "event": "imagebed_gateway_upload_done",
            "rel": rel,
            "attempts": attempts,
            "elapsed_ms": elapsed_ms,
        })
        return meta

    def _imagebed_usage_via_gateway(
        self,
        settings: dict[str, object],
    ) -> dict[str, object] | None:
        """Fetch stats through the Go gateway; log and return None on failure."""
        base_url, api_path, token = self._imagebed_gateway_connection(settings)
        try:
            return gateway_client.imagebed_usage(
                base_url=base_url,
                api_path=api_path,
                token=token,
            )
        except Exception as exc:  # noqa: BLE001 - any failure falls back to PHP
            self._log_imagebed_gateway_fallback(
                "usage",
                str(exc) or exc.__class__.__name__,
                token=token,
            )
            return None

    def _imagebed_cleanup_via_gateway(
        self,
        settings: dict[str, object],
        *,
        max_mb: int,
        retention_hours: int,
    ) -> dict[str, object] | None:
        """Run cleanup through the Go gateway; log and return None on failure."""
        base_url, api_path, token = self._imagebed_gateway_connection(settings)
        try:
            return gateway_client.imagebed_cleanup(
                base_url=base_url,
                api_path=api_path,
                token=token,
                max_mb=max_mb,
                retention_hours=retention_hours,
            )
        except Exception as exc:  # noqa: BLE001 - any failure falls back to PHP
            self._log_imagebed_gateway_fallback(
                "cleanup",
                str(exc) or exc.__class__.__name__,
                token=token,
            )
            return None

    def _imagebed_health_via_gateway(
        self,
        settings: dict[str, object],
    ) -> dict[str, object] | None:
        """Check health through the Go gateway; log and return None on failure."""
        base_url, api_path, token = self._imagebed_gateway_connection(settings)
        try:
            return gateway_client.imagebed_health(
                base_url=base_url,
                api_path=api_path,
            )
        except Exception as exc:  # noqa: BLE001 - any failure falls back to PHP
            self._log_imagebed_gateway_fallback(
                "health",
                str(exc) or exc.__class__.__name__,
                token=token,
            )
            return None

    def _delete_imagebed_remote(
        self,
        settings: dict[str, object],
        *,
        id: str | None = None,
        path: str | None = None,
    ) -> dict[str, object]:
        """Delete one remote image-bed object, preferring the Go gateway.

        A gateway failure logs ``imagebed_gateway_fallback`` (op=delete) and
        falls back once to the direct PHP client.  The fallback exception
        propagates unchanged so the existing delete/orphan error logging and
        best-effort semantics stay the same.
        """
        if self._imagebed_gateway_configured(settings):
            base_url, api_path, token = self._imagebed_gateway_connection(settings)
            try:
                return gateway_client.imagebed_delete(
                    base_url=base_url,
                    api_path=api_path,
                    token=token,
                    id=_clean(id),
                    path=_clean(path),
                )
            except Exception as exc:  # noqa: BLE001 - single fallback to PHP
                self._log_imagebed_gateway_fallback(
                    "delete",
                    str(exc) or exc.__class__.__name__,
                    token=token,
                )
        return self._imagebed_client(settings).delete(id=id, path=path)

    def _write_local_fallback(
        self,
        rel: str,
        image_data: bytes,
        dimensions: tuple[int, int] | None,
        error: str,
    ) -> dict[str, object]:
        path = image_local_path(rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(image_data)
        item: dict[str, object] = {
            "rel": rel,
            "path": rel,
            "name": path.name,
            "date": "-".join(rel.split("/")[:3]),
            "size": len(image_data),
            "created_at": _now_iso(),
            "storage": "local",
            "local": True,
            "webdav": False,
            "r2": False,
            "remote_url": "",
            "generation": self._new_generation(),
            "r2_sync_pending": True,
            "r2_error": error[:512],
        }
        if dimensions:
            item["width"], item["height"] = dimensions
        return item

    def _write_imagebed_local_fallback(
        self,
        rel: str,
        image_data: bytes,
        dimensions: tuple[int, int] | None,
        error: str,
    ) -> dict[str, object]:
        """Persist the image locally when the PHP image bed upload fails.

        Mirrors the R2 fallback: the gallery keeps a local copy, records the
        upload error for the settings page, and never leaves the asset without
        a reachable URL.
        """
        path = image_local_path(rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(image_data)
        item: dict[str, object] = {
            "rel": rel,
            "path": rel,
            "name": path.name,
            "date": "-".join(rel.split("/")[:3]),
            "size": len(image_data),
            "created_at": _now_iso(),
            "storage": "local",
            "local": True,
            "webdav": False,
            "r2": False,
            "imagebed": False,
            "remote_url": "",
            "generation": self._new_generation(),
            "imagebed_fallback": True,
            "imagebed_error": error[:512],
        }
        if dimensions:
            item["width"], item["height"] = dimensions
        return item

    def _write_imagebed_pending_local(
        self,
        rel: str,
        image_data: bytes,
        dimensions: tuple[int, int] | None,
    ) -> dict[str, object]:
        """Persist the original locally and park it for the async uploader.

        ``save`` returns as soon as this item is committed; the URL answer is
        the local one and the worker later swaps ``storage``/``remote_url`` to
        the image bed.  ``imagebed_pending`` is persisted in the index so a
        restart can resume the upload (the worker scans it at startup).
        """
        path = image_local_path(rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(image_data)
        item: dict[str, object] = {
            "rel": rel,
            "path": rel,
            "name": path.name,
            "date": "-".join(rel.split("/")[:3]),
            "size": len(image_data),
            "created_at": _now_iso(),
            "storage": "local",
            "local": True,
            "webdav": False,
            "r2": False,
            "imagebed": False,
            "imagebed_pending": True,
            "remote_url": "",
            "generation": self._new_generation(),
        }
        if dimensions:
            item["width"], item["height"] = dimensions
        return item

    def _load_index(self) -> dict[str, dict[str, object]]:
        signature: tuple[int, int] | None = None
        try:
            stat = self.index_file.stat()
            signature = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            signature = None
        if signature is not None:
            with self._raw_index_cache_lock:
                cached = self._raw_index_cache
                if cached is not None and cached[0] == signature:
                    return cached[1]
        raw = _read_json_object(self.index_file)
        items = raw.get("items")
        parsed = (
            {str(key): value for key, value in items.items() if isinstance(value, dict)}
            if isinstance(items, dict)
            else {}
        )
        if signature is not None:
            with self._raw_index_cache_lock:
                self._raw_index_cache = (signature, parsed)
        return parsed

    def _load_clean_index(self) -> dict[str, dict[str, object]]:
        items = self._load_index()
        clean: dict[str, dict[str, object]] = {}
        for rel, item in items.items():
            if not _is_image_rel(rel):
                continue
            storage = _clean(item.get("storage"))
            updates: dict[str, object] = {}
            if "local" not in item and storage in {"local", "both"}:
                updates["local"] = True
            if "webdav" not in item and storage in {"webdav", "both"}:
                updates["webdav"] = True
            if "r2" not in item and _clean(item.get("r2_storage_id")):
                updates["r2"] = True
            if (
                "imagebed" not in item
                and (
                    storage == "imagebed"
                    or _clean(item.get("imagebed_id"))
                )
            ):
                updates["imagebed"] = True
            if "local" not in item and item.get("imagebed_pending"):
                updates["local"] = True
            # Always copy: the raw records may be shared via the parse cache.
            clean[rel] = {**item, **updates} if updates else dict(item)
        return clean

    def _save_index(self, items: dict[str, dict[str, object]]) -> None:
        _write_json_object(self.index_file, {"items": items})
        with self._raw_index_cache_lock:
            self._raw_index_cache = None

    def prune_expired_imagebed_index(
        self,
        retention_hours: int,
        *,
        grace_minutes: int = 30,
    ) -> int:
        """Drop index rows for image-bed originals already removed by retention.

        The PHP image bed deletes files older than ``retention_hours`` on every
        cleanup, but the local index used to keep those rows forever: the
        gallery then listed thousands of dead image URLs (and the 11MB index /
        per-request work kept growing).  Only rows without a local fallback
        copy, not awaiting upload, and older than ``retention_hours`` plus a
        small grace window are pruned; the grace covers the upload delay
        between local creation and the remote file's mtime used by cleanup.
        Returns the number of removed index rows.
        """
        if retention_hours <= 0:
            return 0
        cutoff = beijing_now().replace(tzinfo=None) - timedelta(
            hours=float(retention_hours),
            minutes=float(max(0, grace_minutes)),
        )
        removed = 0
        with self._index_guard():
            indexed = self._load_clean_index()
            for rel, item in list(indexed.items()):
                if not bool(item.get("imagebed")) or bool(item.get("local")):
                    continue
                if bool(item.get("imagebed_pending")):
                    continue
                created = parse_to_beijing_naive(item.get("created_at"))
                if created is None or created > cutoff:
                    continue
                indexed.pop(rel, None)
                removed += 1
            if removed:
                self._save_index(indexed)
        return removed

    @staticmethod
    def _new_generation() -> str:
        return uuid4().hex

    @staticmethod
    def _item_generation(item: dict[str, object] | None) -> str:
        return _clean((item or {}).get("generation"))

    @staticmethod
    def _tombstone_matches(
        current: dict[str, object] | None,
        expected: dict[str, object],
    ) -> bool:
        return bool(
            isinstance(current, dict)
            and _clean(current.get("op_id"))
            and _clean(current.get("op_id")) == _clean(expected.get("op_id"))
        )

    @classmethod
    def _asset_generation_matches(
        cls,
        current: dict[str, object] | None,
        tombstone: dict[str, object],
        *,
        allow_missing: bool,
    ) -> bool:
        if current is None:
            return allow_missing
        return cls._item_generation(current) == _clean(tombstone.get("generation"))

    @staticmethod
    def _delete_tombstone(
        *,
        generation: str,
        scope: str,
        remote: bool,
    ) -> dict[str, object]:
        return {
            "op_id": uuid4().hex,
            "generation": generation,
            "scope": scope,
            "remote": remote,
            "requested_at": _now_iso(),
        }

    def _load_remote_delete_pending(self) -> dict[str, dict[str, object]]:
        raw = _read_json_object(self._remote_delete_file)
        values = raw.get("items")
        if not isinstance(values, dict):
            return {}
        pending: dict[str, dict[str, object]] = {}
        for value, tombstone in values.items():
            try:
                safe_rel = normalize_image_relative_path(str(value or ""))
            except HTTPException:
                continue
            if not _is_image_rel(safe_rel) or not isinstance(tombstone, dict):
                continue
            op_id = _clean(tombstone.get("op_id"))
            scope = _clean(tombstone.get("scope"))
            if not op_id or scope not in {"asset", "remote"}:
                continue
            pending[safe_rel] = {
                "op_id": op_id,
                "generation": _clean(tombstone.get("generation")),
                "scope": scope,
                "remote": bool(tombstone.get("remote")),
                "requested_at": _clean(tombstone.get("requested_at")),
            }
        return pending

    def _save_remote_delete_pending(self, items: dict[str, dict[str, object]]) -> None:
        _write_json_object(
            self._remote_delete_file,
            {"items": {rel: items[rel] for rel in sorted(items)}},
        )

    def _sync_item(
        self,
        path: Path,
        rel: str,
        item: dict[str, object],
        payload: bytes,
        remote_url: str,
    ) -> dict[str, object]:
        dimensions = _image_dimensions(payload)
        return {
            "rel": rel,
            "path": rel,
            "name": path.name,
            "date": "-".join(rel.split("/")[:3]) if len(rel.split("/")) >= 4 else _mtime_date(path),
            "size": len(payload),
            "created_at": str(item.get("created_at") or _mtime_datetime(path)),
            "storage": "both",
            "local": True,
            "webdav": True,
            "remote_url": remote_url,
            "generation": self._item_generation(item) or self._new_generation(),
            "_content_sha256": hashlib.sha256(payload).hexdigest(),
            **({"width": dimensions[0], "height": dimensions[1]} if dimensions else {}),
        }

    def _public_url(
        self,
        rel: str,
        base_url: str | None = None,
        public_base_url: str | None = None,
    ) -> str:
        if public_base_url is None:
            public_base_url = _clean(self.settings().get("public_base_url"))
        if public_base_url:
            return f"{public_base_url.rstrip('/')}/{normalize_image_relative_path(rel)}"
        return (
            f"{(base_url or config.base_url).rstrip('/')}/images/"
            f"{normalize_image_relative_path(rel)}"
        )

    def r2_target_views(self) -> list[dict[str, object]]:
        settings = self.settings()
        image_storage_target_repository.ensure_legacy_target(settings)
        with self._index_guard():
            indexed = self._load_clean_index()
        usage: dict[str, tuple[int, int]] = {}
        for asset in indexed.values():
            target_id = _clean(asset.get("r2_storage_id"))
            if not target_id:
                continue
            size = _indexed_size(asset)
            total, count = usage.get(target_id, (0, 0))
            usage[target_id] = (total + size, count + 1)
        result = []
        for target in image_storage_target_repository.list():
            item = target.public_dict()
            item["legacy"] = target.id == "legacy-default"
            used_bytes, asset_count = usage.get(target.id, (0, 0))
            item["used_bytes"] = used_bytes
            item["object_count"] = asset_count
            item["asset_count"] = asset_count
            item["can_delete"] = target.id != "legacy-default" and asset_count == 0
            result.append(item)
        return result

    def save_r2_target(self, payload: dict[str, object]) -> dict[str, object]:
        target_id = _clean(payload.get("id"))
        existing = image_storage_target_repository.get(target_id) if target_id else None
        if existing is not None:
            with self._index_guard():
                in_use = any(
                    _clean(item.get("r2_storage_id")) == existing.id
                    for item in self._load_clean_index().values()
                )
            protected = ("account_id", "bucket", "prefix", "public_base_url")
            if in_use and any(
                key in payload
                and _clean(payload.get(key)) != _clean(getattr(existing, key))
                for key in protected
            ):
                raise ImageStorageError("该 R2 目标仍保存有图片，不能更改 Account ID、Bucket、对象前缀或公开访问地址")
        try:
            saved = image_storage_target_repository.save(payload)
        except ValueError as exc:
            raise ImageStorageError(str(exc)) from exc
        for item in self.r2_target_views():
            if item.get("id") == saved.id:
                return item
        raise ImageStorageError("R2 图片存储目标保存后无法读取")

    def get_r2_target(self, target_id: str) -> ImageStorageTarget | None:
        return image_storage_target_repository.get(_clean(target_id))

    def delete_r2_target(self, target_id: str) -> bool:
        with self._index_guard():
            in_use = any(
                _clean(item.get("r2_storage_id")) == target_id
                for item in self._load_clean_index().values()
            )
        if in_use:
            raise ImageStorageError("该 R2 目标仍保存有图片，不能删除")
        try:
            return image_storage_target_repository.delete(target_id)
        except ValueError as exc:
            raise ImageStorageError(str(exc)) from exc

    def test_r2_target(self, target_id: str) -> dict[str, object]:
        target = image_storage_target_repository.get(target_id)
        if target is None:
            raise ImageStorageError("R2 图片存储目标不存在")
        client = self._r2_client(target)
        try:
            result = client.test_connection()
            image_storage_target_repository.update_health(target.id, status="healthy")
            return result
        except Exception as exc:
            image_storage_target_repository.update_health(
                target.id,
                status="error",
                error=str(exc) or exc.__class__.__name__,
            )
            return {"ok": False, "status": 0, "error": str(exc) or exc.__class__.__name__}
        finally:
            client.close()

    def make_relative_path(self, image_data: bytes) -> str:
        file_hash = hashlib.md5(image_data).hexdigest()
        extension = image_extension_for_mime(image_mime_type(image_data))
        filename = f"{int(time.time())}_{file_hash}.{extension}"
        now = beijing_now()
        relative_dir = Path(now.strftime("%Y"), now.strftime("%m"), now.strftime("%d"))
        return f"{relative_dir.as_posix()}/{filename}"

    @staticmethod
    def _imagebed_url_wait_env_seconds(name: str) -> float | None:
        raw = os.environ.get(name)
        if raw is None:
            return None
        try:
            return max(0.0, float(raw))
        except (TypeError, ValueError):
            return None

    def _imagebed_url_wait_seconds(self, size_bytes: int = 0) -> float:
        """Return the explicit URL-mode wait cap for an asset of ``size_bytes``.

        ``0`` (the default) means no cap: URL mode waits until the async
        uploader records ``remote_url`` or a terminal failure.  Pending and
        retrying uploads must not be turned into a local answer by a timer.
        The old 120s/240s defaults were removed; the environment overrides
        remain as explicit operator-only debug/rollback knobs.

        Priority:

        1. ``IMAGEBED_URL_WAIT_SECONDS`` is the global override (``0`` = no
           limit); it applies to every size so existing operators keep one
           rollback knob.
        2. Images >= ``IMAGEBED_URL_WAIT_LARGE_MIN_BYTES`` (6MiB) use
           ``IMAGEBED_URL_WAIT_LARGE_SECS`` (0 by default), optionally
           overridden by ``IMAGEBED_URL_WAIT_LARGE_SECONDS``; the large cap is
           never smaller than the base cap.
        3. Smaller images keep ``IMAGEBED_URL_WAIT_SECS`` (0 by default).
        """
        global_override = self._imagebed_url_wait_env_seconds("IMAGEBED_URL_WAIT_SECONDS")
        if global_override is not None:
            return global_override
        base = IMAGEBED_URL_WAIT_SECS
        try:
            size = max(0, int(size_bytes or 0))
        except (TypeError, ValueError, OverflowError):
            size = 0
        if size < IMAGEBED_URL_WAIT_LARGE_MIN_BYTES:
            return base
        large_override = self._imagebed_url_wait_env_seconds("IMAGEBED_URL_WAIT_LARGE_SECONDS")
        large = large_override if large_override is not None else IMAGEBED_URL_WAIT_LARGE_SECS
        return max(base, large)

    def _wait_for_imagebed_remote(
        self,
        rel: str,
        deadline_monotonic: float | None = None,
    ) -> dict[str, object] | None:
        """Block until the queued imagebed upload reaches a terminal state.

        Returns the catalog item once it has ``remote_url`` (success) or has
        reached a definite failure: ``imagebed_failed`` is set, or the item is
        no longer ``imagebed_pending``.  Pending, queued and retrying entries
        (including ones with ``imagebed_attempts`` or
        ``imagebed_next_attempt_at``) keep waiting; there is no default time
        limit.  Explicit environment caps and ``deadline_monotonic`` remain
        available for debug/rollback use.
        """
        started = time.monotonic()
        timeout = self._imagebed_url_wait_seconds(0)
        size_bytes = 0
        seen_item = False
        while True:
            with self._index_guard():
                item = self._load_clean_index().get(rel)
            if isinstance(item, dict):
                seen_item = True
                item_size = max(0, _to_int(item.get("size")))
                if item_size != size_bytes:
                    # Recompute an explicit debug cap if the item (or its real
                    # size) became visible after the wait started.
                    size_bytes = item_size
                    timeout = self._imagebed_url_wait_seconds(size_bytes)
                remote_url = _clean(item.get("remote_url"))
                if remote_url:
                    waited_ms = int((time.monotonic() - started) * 1000)
                    if waited_ms >= int(IMAGEBED_URL_WAIT_SLOW_LOG_SECS * 1000):
                        logger.info({
                            "event": "imagebed_url_wait_done",
                            "rel": rel,
                            "size_bytes": size_bytes,
                            "waited_ms": waited_ms,
                            "url": remote_url[:300],
                        })
                    return item
                if bool(item.get("imagebed_failed")) or not bool(item.get("imagebed_pending")):
                    # Only a recorded terminal failure may produce the local
                    # fallback.  Attempts in progress (even a retry with
                    # imagebed_attempts >= 1 and a next_attempt_at) keep waiting.
                    logger.warning({
                        "event": "imagebed_url_wait_failed",
                        "rel": rel,
                        "size_bytes": size_bytes,
                        "elapsed_ms": int((time.monotonic() - started) * 1000),
                        "error": _clean(item.get("imagebed_error"))[:300],
                    })
                    return item
            elif seen_item:
                # The row disappeared while we waited (deleted/pruned): no
                # remote link can arrive, so stop instead of polling forever.
                logger.warning({
                    "event": "imagebed_url_wait_item_missing",
                    "rel": rel,
                    "elapsed_ms": int((time.monotonic() - started) * 1000),
                })
                return None
            elapsed = time.monotonic() - started
            if timeout > 0 and elapsed >= timeout:
                logger.warning({
                    "event": "imagebed_url_wait_timeout",
                    "rel": rel,
                    "size_bytes": size_bytes,
                    "wait_secs": timeout,
                    "elapsed_ms": int(elapsed * 1000),
                })
                return item if isinstance(item, dict) else None
            if deadline_monotonic is not None and time.monotonic() >= deadline_monotonic:
                logger.warning({
                    "event": "imagebed_url_wait_timeout",
                    "rel": rel,
                    "size_bytes": size_bytes,
                    "wait_secs": timeout,
                    "elapsed_ms": int(elapsed * 1000),
                })
                return item if isinstance(item, dict) else None
            next_check = 0.5
            if timeout > 0:
                next_check = min(next_check, max(0.05, timeout - elapsed))
            if deadline_monotonic is not None:
                remaining_deadline = deadline_monotonic - time.monotonic()
                if remaining_deadline > 0:
                    next_check = min(next_check, max(0.05, remaining_deadline))
            time.sleep(next_check)

    def save(
        self,
        image_data: bytes,
        base_url: str | None = None,
        *,
        deadline_monotonic: float | None = None,
        wait_for_remote: bool = False,
    ) -> StoredImage:
        _raise_if_save_deadline_elapsed(deadline_monotonic)
        rel = self.make_relative_path(image_data)
        content_type = image_mime_type(image_data)
        wait_pending = False
        with self._item_guard(rel):
            # Once the physical mutation starts, finish the catalog commit so a
            # deadline cannot leave an unindexed local or remote asset behind.
            _raise_if_save_deadline_elapsed(deadline_monotonic)
            mode = self.mode()
            if mode not in {"local", "webdav", "both", "r2", "imagebed"}:
                mode = "local"
            stored_local = False
            stored_webdav = False
            remote_url = ""
            r2_target: ImageStorageTarget | None = None
            r2_key = ""
            r2_error = ""
            imagebed_meta: dict[str, object] = {}
            imagebed_error = ""

            if mode in {"local", "both"}:
                path = image_local_path(rel)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(image_data)
                stored_local = True

            if mode in {"webdav", "both"}:
                client = WebDAVClient(self.settings())
                try:
                    remote_url = client.put(rel, image_data, content_type=content_type)
                    stored_webdav = True
                finally:
                    client.session.close()

            if mode == "r2":
                targets = self._r2_targets()
                if not targets:
                    r2_error = "未配置可用的 R2 图片存储目标"
                for target in targets:
                    client = self._r2_client(target)
                    r2_key = self._r2_key(target, rel)
                    try:
                        client.upload_bytes(r2_key, image_data, content_type=content_type)
                        image_storage_target_repository.update_health(target.id, status="healthy")
                        r2_target = target
                        remote_url = self._r2_url(target, r2_key)
                        break
                    except Exception as exc:
                        r2_error = str(exc) or exc.__class__.__name__
                        image_storage_target_repository.update_health(
                            target.id,
                            status="error",
                            error=r2_error,
                        )
                    finally:
                        client.close()

            imagebed_async = False
            if mode == "imagebed":
                imagebed_settings = self.settings()
                imagebed_async = _normalize_bool_setting(
                    imagebed_settings.get("imagebed_async_upload"),
                    bool(DEFAULT_IMAGE_STORAGE["imagebed_async_upload"]),
                )
                if not imagebed_async:
                    # Synchronous legacy path (kept as the rollback switch when
                    # an operator disables async upload in the settings page).
                    client = self._imagebed_client(imagebed_settings)
                    try:
                        imagebed_meta = client.upload_bytes(
                            image_data,
                            Path(rel).name,
                            content_type,
                        )
                        remote_url = _clean(imagebed_meta.get("url"))
                        if not remote_url:
                            raise ImagebedError("图床返回数据缺少公开访问地址")
                    except Exception as exc:  # noqa: BLE001 - fall back to local storage
                        imagebed_error = str(exc) or exc.__class__.__name__
                        logger.warning({
                            "event": "imagebed_upload_failed",
                            "rel": rel,
                            "error": imagebed_error[:500],
                        })

            dimensions = _image_dimensions(image_data)
            if mode == "r2" and r2_target is None:
                item = self._write_local_fallback(rel, image_data, dimensions, r2_error)
            elif mode == "imagebed" and imagebed_async:
                # Return the local URL immediately; the daemon worker uploads a
                # compressed delivery copy and switches the catalog entry to the
                # image bed URL afterwards.
                item = self._write_imagebed_pending_local(rel, image_data, dimensions)
            elif mode == "imagebed" and not remote_url:
                item = self._write_imagebed_local_fallback(
                    rel,
                    image_data,
                    dimensions,
                    imagebed_error,
                )
            else:
                item = {
                    "rel": rel,
                    "path": rel,
                    "name": Path(rel).name,
                    "date": "-".join(rel.split("/")[:3]),
                    "size": len(image_data),
                    "created_at": _now_iso(),
                    "storage": "both" if stored_local and stored_webdav else ("webdav" if stored_webdav else "local"),
                    "local": stored_local,
                    "webdav": stored_webdav,
                    "r2": r2_target is not None,
                    "remote_url": remote_url,
                    "generation": self._new_generation(),
                }
                if r2_target is not None:
                    item["r2_storage_id"] = r2_target.id
                    item["r2_key"] = r2_key
                    item["storage"] = "r2"
                if mode == "imagebed" and remote_url:
                    item["storage"] = "imagebed"
                    item["imagebed"] = True
                    item["imagebed_id"] = _clean(imagebed_meta.get("id"))
                    item["imagebed_path"] = _clean(imagebed_meta.get("path"))
                    thumb_url = _clean(imagebed_meta.get("thumb_url"))
                    if thumb_url:
                        item["thumb_url"] = thumb_url
                if dimensions:
                    item["width"], item["height"] = dimensions
            with self._index_guard():
                items = self._load_clean_index()
                items[rel] = item
                self._save_index(items)
                pending = self._load_remote_delete_pending()
                if rel in pending:
                    pending.pop(rel, None)
                    self._save_remote_delete_pending(pending)
            if mode == "imagebed" and imagebed_async:
                # The daemon worker is started with the service lifecycle
                # (``start_imagebed_upload_worker``) and rescans pending items
                # on every start; here we only wake it for the new asset.
                self._enqueue_imagebed_upload(rel)
                wait_pending = bool(wait_for_remote)
        if wait_pending:
            # URL-mode responses hand the link straight to the caller (and to
            # new-api channel clients). The local origin link is reachable but
            # slow from abroad and disappears with the retention cleanup, so
            # wait for the async imagebed upload to reach a terminal state.
            # Success returns the remote URL; only a recorded terminal failure
            # (imagebed_failed / item no longer pending without a remote URL)
            # falls through to the local fallback. Pending and retrying
            # uploads keep waiting. Runs outside the per-asset guard so the
            # upload worker can record its result.
            remote_item = self._wait_for_imagebed_remote(rel, deadline_monotonic)
            if isinstance(remote_item, dict):
                item = remote_item
                remote_url = _clean(remote_item.get("remote_url"))
        return StoredImage(rel=rel, url=remote_url or self._public_url(rel, base_url), storage=str(item["storage"]), size=len(image_data))

    def get_bytes(self, rel: str) -> bytes:
        safe_rel = normalize_image_relative_path(rel)
        if not _is_image_rel(safe_rel):
            raise HTTPException(status_code=404, detail="image not found")
        # File paths are not an authorization boundary: only assets registered
        # in the Gallery index may be read through this service.
        with self._index_guard():
            item = self._load_clean_index().get(safe_rel)
        if not isinstance(item, dict):
            raise HTTPException(status_code=404, detail="image not found")
        path = image_local_path(safe_rel)
        if bool(item.get("local")) and path.is_file():
            return path.read_bytes()
        if bool(item.get("webdav")):
            client = WebDAVClient(self.settings())
            try:
                return client.get(safe_rel)
            finally:
                client.session.close()
        if bool(item.get("r2")) or _clean(item.get("r2_storage_id")):
            target = image_storage_target_repository.get(_clean(item.get("r2_storage_id")))
            if target is None:
                raise HTTPException(status_code=404, detail="image not found")
            client = self._r2_client(target)
            try:
                key = _clean(item.get("r2_key")) or self._r2_key(target, safe_rel)
                return client.get_bytes(key)
            except R2Error as exc:
                raise HTTPException(status_code=404, detail="image not found") from exc
            finally:
                client.close()
        if bool(item.get("imagebed")) or _clean(item.get("imagebed_id")):
            remote = _clean(item.get("remote_url"))
            if not remote:
                raise HTTPException(status_code=404, detail="image not found")
            try:
                return download_imagebed_bytes(
                    remote,
                    timeout=float(self.settings().get("imagebed_timeout_seconds") or 60),
                )
            except ImagebedError as exc:
                raise HTTPException(status_code=404, detail="image not found") from exc
        raise HTTPException(status_code=404, detail="image not found")

    def get_byte_size(self, rel: str) -> int:
        """Return the stored size without loading remote/local image bytes.

        Used to reject oversized inputs before reading (e.g. prompt reverse).
        Returns 0 when the index has no usable size; callers may then read and
        enforce their own limit.
        """
        safe_rel = normalize_image_relative_path(rel)
        if not _is_image_rel(safe_rel):
            raise HTTPException(status_code=404, detail="image not found")
        with self._index_guard():
            item = self._load_clean_index().get(safe_rel)
        if not isinstance(item, dict):
            raise HTTPException(status_code=404, detail="image not found")
        path = image_local_path(safe_rel)
        if bool(item.get("local")) and path.is_file():
            try:
                return path.stat().st_size
            except OSError:
                pass
        try:
            return max(0, int(item.get("size") or 0))
        except (TypeError, ValueError):
            return 0

    def record_genbox_push(self, rel: str, *, status: str, sha256: str, updated_at: str) -> dict[str, str]:
        safe_rel = normalize_image_relative_path(rel)
        if not _is_image_rel(safe_rel):
            raise HTTPException(status_code=404, detail="image not found")
        with self._item_guard(safe_rel), self._index_guard():
            items = self._load_clean_index()
            item = items.get(safe_rel)
            if item is None:
                raise HTTPException(status_code=404, detail="image not found")
            item["genbox_push"] = {
                "status": status,
                "sha256": sha256,
                "updated_at": updated_at,
            }
            items[safe_rel] = item
            self._save_index(items)
        return dict(item["genbox_push"])

    def get_genbox_push_state(self, rel: str) -> dict[str, str] | None:
        safe_rel = normalize_image_relative_path(rel)
        if not _is_image_rel(safe_rel):
            return None
        with self._index_guard():
            items = self._load_clean_index()
            raw = items.get(safe_rel, {}).get("genbox_push")
        if not isinstance(raw, dict):
            return None
        status = _clean(raw.get("status"))
        sha256 = _clean(raw.get("sha256"))
        updated_at = _clean(raw.get("updated_at"))
        if not status or not sha256 or not updated_at:
            return None
        return {"status": status, "sha256": sha256, "updated_at": updated_at}

    def exists(self, rel: str) -> bool:
        return bool(self.existing_paths([rel]))

    def existing_paths(self, rels: list[str]) -> set[str]:
        safe_rels = list(dict.fromkeys(
            safe_rel
            for rel in rels
            if _is_image_rel(safe_rel := normalize_image_relative_path(rel))
        ))
        existing = {
            safe_rel
            for safe_rel in safe_rels
            if image_local_path(safe_rel).is_file()
        }
        remote_rels = [safe_rel for safe_rel in safe_rels if safe_rel not in existing]
        if not remote_rels:
            return existing

        items = self._load_clean_index()
        existing.update(
            safe_rel
            for safe_rel in remote_rels
            if (
                items.get(safe_rel, {}).get("webdav")
                or items.get(safe_rel, {}).get("r2")
                or items.get(safe_rel, {}).get("r2_storage_id")
                or items.get(safe_rel, {}).get("imagebed")
                or items.get(safe_rel, {}).get("imagebed_id")
            )
        )
        return existing

    def has_local(self, rel: str) -> bool:
        safe_rel = normalize_image_relative_path(rel)
        with self._index_guard():
            item = self._load_clean_index().get(safe_rel)
        return bool(isinstance(item, dict) and item.get("local")) and image_local_path(safe_rel).is_file()

    @staticmethod
    def _catalog_size_matches_local(item: dict[str, object], local_size: int) -> bool:
        indexed_size = item.get("size")
        if indexed_size in {None, ""}:
            return True
        try:
            return int(indexed_size) == local_size
        except (TypeError, ValueError):
            return False

    def _referenced_local_paths_for_cleanup(self) -> set[str]:
        """Relative image paths owned by active personal assets.

        The user-asset library keeps its metadata in ``portal_user_assets`` and
        exposes ``referenced_paths()`` as the cleanup hook.  Those master
        images must not be reclaimed by retention or free-space cleanup.
        The import is intentionally lazy so a build without the asset library
        (and storage-only unit tests) keeps working; any *error* from an
        installed asset library propagates so cleanup fails closed rather
        than risk deleting a referenced master image.
        """
        try:
            from services.user_asset_service import user_asset_service
        except ImportError:
            return set()
        return {str(path) for path in user_asset_service.referenced_paths() if path}

    def _delete_local_copies(
        self,
        rels: list[str],
        *,
        required_bytes: int | None = None,
        dry_run: bool = False,
    ) -> list[LocalCopyRemoval]:
        safe_rels = list(dict.fromkeys(
            safe_rel
            for rel in rels
            if _is_image_rel(safe_rel := normalize_image_relative_path(rel))
        ))
        target = None if required_bytes is None else max(0, int(required_bytes))
        if target == 0:
            return []

        # Resolve once per pass: active user-asset masters are protected from
        # both retention and free-space reclamation (same gate for dry-run).
        referenced = self._referenced_local_paths_for_cleanup()

        removals: list[LocalCopyRemoval] = []
        reclaimed = 0
        for offset in range(0, len(safe_rels), IMAGE_MUTATION_BATCH_SIZE):
            if target is not None and reclaimed >= target:
                break
            batch = safe_rels[offset:offset + IMAGE_MUTATION_BATCH_SIZE]
            with self._item_guards(batch):
                with self._index_guard():
                    snapshot = self._load_clean_index()

                selected: list[tuple[str, int]] = []
                for safe_rel in batch:
                    if target is not None and reclaimed >= target:
                        break
                    item = snapshot.get(safe_rel, {})
                    if (
                        item.get("remote_sync_pending")
                        or item.get("r2_sync_pending")
                        or item.get("imagebed_pending")
                    ):
                        # Never reclaim the only copy of an asset that is still
                        # waiting for its background image-bed upload.
                        continue
                    if safe_rel in referenced:
                        # Active personal-asset master: never reclaim it.
                        continue
                    path = image_local_path(safe_rel)
                    try:
                        local_size = path.stat().st_size
                    except OSError:
                        continue
                    if not self._catalog_size_matches_local(item, local_size):
                        continue
                    if not dry_run:
                        try:
                            path.unlink()
                        except OSError:
                            continue
                    selected.append((safe_rel, local_size))
                    reclaimed += local_size

                if not selected:
                    continue
                if dry_run:
                    removals.extend(
                        LocalCopyRemoval(
                            rel=rel,
                            size=size,
                        remote_remains=bool(
                            snapshot.get(rel, {}).get("webdav")
                            or snapshot.get(rel, {}).get("r2")
                            or snapshot.get(rel, {}).get("r2_storage_id")
                            or snapshot.get(rel, {}).get("imagebed")
                            or snapshot.get(rel, {}).get("imagebed_id")
                        ),
                        )
                        for rel, size in selected
                    )
                    continue

                with self._index_guard():
                    items = self._load_clean_index()
                    changed = False
                    for rel, size in selected:
                        item = items.get(rel)
                        remote_remains = bool(
                            item and (
                                item.get("webdav")
                                or item.get("r2")
                                or item.get("r2_storage_id")
                                or item.get("imagebed")
                                or item.get("imagebed_id")
                            )
                        )
                        removals.append(LocalCopyRemoval(rel, size, remote_remains))
                        if item is None:
                            continue
                        if remote_remains:
                            items[rel] = {
                                **item,
                                "local": False,
                                "storage": (
                                    "r2"
                                    if item.get("r2_storage_id")
                                    else (
                                        "imagebed"
                                        if item.get("imagebed") or item.get("imagebed_id")
                                        else "webdav"
                                    )
                                ),
                            }
                        else:
                            items.pop(rel, None)
                        changed = True
                    if changed:
                        self._save_index(items)
        return removals

    def delete_local_copies(self, rels: list[str]) -> dict[str, bool]:
        return {
            removal.rel: removal.remote_remains
            for removal in self._delete_local_copies(rels)
        }

    def delete_local_copies_until(
        self,
        rels: list[str],
        required_bytes: int,
        *,
        dry_run: bool = False,
    ) -> list[LocalCopyRemoval]:
        return self._delete_local_copies(
            rels,
            required_bytes=required_bytes,
            dry_run=dry_run,
        )

    def retention_cleanup_audit(self, retention_hours: int | None = None) -> dict[str, object]:
        """Read-only projection of the local-image retention deletion gate.

        This is the side-effect-free diagnostic counterpart of
        ``cleanup_image_retention``: it reads the index directly and never
        calls ``list_items(refresh_index=True, verify_existing=True)`` (which
        can rewrite the index while merely "previewing").  It mirrors the
        deletion gate exactly:

        * expired = ``created_at + retention_hours <= now`` (Beijing, naive);
        * only ``local`` copies are considered;
        * items with a pending upload flag (imagebed / r2 / remote sync) are
          protected exactly like ``_delete_local_copies`` skips them;
        * paths referenced by an active personal asset are protected.

        Never deletes a file and never writes the index.
        """
        fallback = 1
        try:
            fallback = max(1, int(config.image_retention_hours or 1))
        except (TypeError, ValueError):
            pass
        if retention_hours is None:
            hours = fallback
        else:
            try:
                hours = max(1, int(float(retention_hours)))
            except (TypeError, ValueError):
                hours = fallback

        now = beijing_now().replace(tzinfo=None)
        with self._index_guard():
            items = self._load_clean_index()

        reference_lookup_ok = True
        reference_lookup_error = ""
        try:
            referenced = self._referenced_local_paths_for_cleanup()
        except Exception as exc:  # noqa: BLE001 - diagnostics still useful
            referenced = set()
            reference_lookup_ok = False
            reference_lookup_error = (str(exc) or type(exc).__name__)[:300]

        pending_keys = ("imagebed_pending", "remote_sync_pending", "r2_sync_pending")
        pending_items = [
            item for item in items.values() if item.get("imagebed_pending")
        ]
        local_items = [item for item in items.values() if item.get("local")]
        expired_local: list[dict[str, object]] = []
        pending_expired: list[dict[str, object]] = []
        referenced_expired: list[dict[str, object]] = []
        missing_expired: list[dict[str, object]] = []
        mismatch_expired: list[dict[str, object]] = []
        candidates: list[dict[str, object]] = []
        local_missing = 0
        size_mismatch = 0

        for rel, item in items.items():
            is_local = bool(item.get("local"))
            actual_size: int | None = None
            size_mismatched = False
            if is_local:
                try:
                    actual_size = image_local_path(rel).stat().st_size
                except OSError:
                    local_missing += 1
                else:
                    try:
                        indexed_size = int(item.get("size") or 0)
                    except (TypeError, ValueError):
                        indexed_size = 0
                    if indexed_size and indexed_size != actual_size:
                        size_mismatch += 1
                        size_mismatched = True
            if not is_local:
                continue
            created = parse_to_beijing_naive(item.get("created_at"))
            if created is None or created + timedelta(hours=hours) > now:
                continue
            expired_local.append(item)
            if actual_size is None:
                missing_expired.append(item)
            elif size_mismatched:
                mismatch_expired.append(item)
            elif any(item.get(key) for key in pending_keys):
                pending_expired.append(item)
            elif rel in referenced:
                referenced_expired.append(item)
            else:
                candidates.append(item)

        try:
            files_on_disk = {
                path.relative_to(config.images_dir).as_posix()
                for path in config.images_dir.rglob("*")
                if path.is_file()
            }
        except OSError:
            files_on_disk = set()
        orphan_files = len(files_on_disk - set(items))

        def _bytes_of(rows: list[dict[str, object]]) -> int:
            total = 0
            for row in rows:
                try:
                    total += max(0, int(row.get("size") or 0))
                except (TypeError, ValueError):
                    continue
            return total

        def _sort_key(row: dict[str, object]) -> str:
            return str(row.get("created_at") or "")

        candidates.sort(key=_sort_key)
        pending_items.sort(key=_sort_key)
        return {
            "read_only": True,
            "generated_at": beijing_now_str(),
            "now": now.strftime("%Y-%m-%d %H:%M:%S"),
            "retention_hours": hours,
            "index_items": len(items),
            "local_items": len(local_items),
            "expired_local": len(expired_local),
            "expired_local_bytes": _bytes_of(expired_local),
            "candidate_count": len(candidates),
            "candidate_bytes": _bytes_of(candidates),
            "protected": {
                "pending_upload": len(pending_expired),
                "pending_upload_bytes": _bytes_of(pending_expired),
                "user_asset_reference": len(referenced_expired),
                "user_asset_reference_bytes": _bytes_of(referenced_expired),
                "missing_local_file": len(missing_expired),
                "size_mismatch": len(mismatch_expired),
                "size_mismatch_bytes": _bytes_of(mismatch_expired),
            },
            "pending_uploads": {
                "count": len(pending_items),
                "bytes": _bytes_of(pending_items),
                "oldest_at": str(pending_items[0].get("created_at") or "") if pending_items else None,
                "newest_at": str(pending_items[-1].get("created_at") or "") if pending_items else None,
            },
            "index_consistency": {
                "local_missing_files": local_missing,
                "files_not_in_index": orphan_files,
                "size_mismatch": size_mismatch,
            },
            "reference_lookup_ok": reference_lookup_ok,
            "reference_lookup_error": reference_lookup_error,
            "oldest_candidate_at": str(candidates[0].get("created_at") or "") if candidates else None,
            "newest_candidate_at": str(candidates[-1].get("created_at") or "") if candidates else None,
            "candidates_truncated": len(candidates) > 50,
            "candidates": [
                {
                    "rel": str(row.get("rel") or row.get("path") or ""),
                    "size": max(0, int(row.get("size") or 0)),
                    "created_at": str(row.get("created_at") or ""),
                }
                for row in candidates[:50]
            ],
        }

    def list_items(
        self,
        base_url: str,
        start_date: str = "",
        end_date: str = "",
        *,
        refresh_index: bool = True,
        verify_existing: bool = True,
    ) -> list[dict[str, object]]:
        with self._index_guard():
            indexed = self._load_clean_index()
            root = config.images_dir
            changed = False
            if refresh_index:
                for path in root.rglob("*"):
                    if not path.is_file() or not _is_image_rel(path.name):
                        continue
                    rel = path.relative_to(root).as_posix()
                    if rel in indexed:
                        continue
                    dimensions = None
                    try:
                        dimensions = _image_dimensions(path.read_bytes())
                    except Exception:
                        dimensions = None
                    indexed[rel] = {
                        "rel": rel,
                        "path": rel,
                        "name": path.name,
                        "date": "-".join(rel.split("/")[:3]) if len(rel.split("/")) >= 4 else _mtime_date(path),
                        "size": path.stat().st_size,
                        "created_at": _mtime_datetime(path),
                        "storage": "local",
                        "local": True,
                        "webdav": False,
                        "generation": self._new_generation(),
                        **({"width": dimensions[0], "height": dimensions[1]} if dimensions else {}),
                    }
                    changed = True

            items: list[dict[str, object]] = []
            storage_settings = self.settings()
            public_base_url = _clean(storage_settings.get("public_base_url"))
            imagebed_retention_hours = _setting_int(
                storage_settings, "imagebed_retention_hours", 0, 0, 87_600
            )
            imagebed_fallback_cutoff = (
                beijing_now().replace(tzinfo=None)
                - timedelta(hours=float(imagebed_retention_hours), minutes=30.0)
                if imagebed_retention_hours > 0
                else None
            )
            for rel, item in list(indexed.items()):
                if not _is_image_rel(rel):
                    indexed.pop(rel, None)
                    changed = True
                    continue
                if not self._item_generation(item):
                    item = {**item, "generation": self._new_generation()}
                    indexed[rel] = item
                    changed = True
                if verify_existing:
                    local_path = image_local_path(rel)
                    local = local_path.is_file()
                    webdav = bool(item.get("webdav"))
                    r2 = bool(item.get("r2") or item.get("r2_storage_id"))
                    imagebed = bool(item.get("imagebed") or item.get("imagebed_id"))
                    if not local and not webdav and not r2 and not imagebed:
                        indexed.pop(rel, None)
                        changed = True
                        continue
                    remote_storage = (
                        "r2" if r2 else ("imagebed" if imagebed else ("webdav" if webdav else ""))
                    )
                    if remote_storage == "imagebed" and local:
                        # The async uploader keeps the local original as a
                        # fallback copy; the asset is still an image-bed asset,
                        # so do not relabel it as a mirrored "both" entry.
                        storage = "imagebed"
                    else:
                        storage = "both" if local and remote_storage else (remote_storage or "local")
                    local_size: int | None = None
                    if local:
                        try:
                            local_size = local_path.stat().st_size
                        except OSError:
                            local = False
                            storage = remote_storage if remote_storage else "local"
                    if not local and not webdav and not r2 and not imagebed:
                        indexed.pop(rel, None)
                        changed = True
                        continue
                    indexed_size = item.get("size")
                    size_changed = (
                        local_size is not None
                        and indexed_size not in {None, ""}
                        and not self._catalog_size_matches_local(item, local_size)
                    )
                    size_needs_update = (
                        local_size is not None
                        and (indexed_size in {None, ""} or size_changed)
                    )
                    if (
                        item.get("local") != local
                        or item.get("storage") != storage
                        or size_needs_update
                    ):
                        item = {
                            **item,
                            "local": local,
                            "storage": storage,
                        }
                        if local_size is not None:
                            item["size"] = local_size
                        if size_changed and (webdav or r2):
                            item["remote_sync_pending"] = True
                        indexed[rel] = item
                        changed = True
                day = str(item.get("date") or "")
                if start_date and day < start_date:
                    continue
                if end_date and day > end_date:
                    continue
                r2_url = self._r2_url_for_item(item)
                remote_url = r2_url or self._imagebed_url_for_item(item)
                if (
                    remote_url
                    and not r2_url
                    and imagebed_fallback_cutoff is not None
                    and bool(item.get("local"))
                    and not bool(item.get("imagebed_pending"))
                ):
                    # The PHP image bed deletes files after its retention window
                    # while the local fallback copy may still exist (longer
                    # local retention).  Serve the local URL once the remote copy
                    # has certainly expired so gallery links keep working.
                    created = parse_to_beijing_naive(item.get("created_at"))
                    if created is not None and created < imagebed_fallback_cutoff:
                        remote_url = ""
                items.append({
                    **item,
                    "rel": rel,
                    "path": rel,
                    "url": remote_url or self._public_url(rel, base_url, public_base_url),
                })
            if changed:
                self._save_index(indexed)
        items.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)
        return items

    def delete(self, rel: str) -> bool:
        safe_rel = normalize_image_relative_path(rel)
        try:
            return safe_rel in self.delete_many([safe_rel])
        except ImageBatchDeleteError as exc:
            raise exc.cause from exc

    def _prepare_delete_batch(
        self,
        rels: list[str],
    ) -> dict[str, dict[str, object]]:
        planned: dict[str, dict[str, object]] = {}
        with self._item_guards(rels):
            with self._index_guard():
                items = self._load_clean_index()
                pending = self._load_remote_delete_pending()
                catalog_changed = False
                for rel in rels:
                    item = items.get(rel)
                    existing = pending.get(rel)
                    generation = self._item_generation(item)
                    if item is not None and not generation:
                        generation = self._new_generation()
                        items[rel] = {**item, "generation": generation}
                        item = items[rel]
                        catalog_changed = True
                    if item is None and existing is not None:
                        generation = _clean(existing.get("generation"))
                    tombstone = self._delete_tombstone(
                        generation=generation,
                        scope="asset",
                        remote=bool(
                            (item and item.get("webdav"))
                            or (item and (item.get("r2") or item.get("r2_storage_id")))
                            or (item and (item.get("imagebed") or item.get("imagebed_id")))
                            or (existing and existing.get("remote"))
                        ),
                    )
                    pending[rel] = tombstone
                    planned[rel] = tombstone
                if catalog_changed:
                    self._save_index(items)
                self._save_remote_delete_pending(pending)
        return planned

    def _mutate_delete_tombstone(
        self,
        rel: str,
        tombstone: dict[str, object],
        client: WebDAVClient | None,
    ) -> tuple[DeleteMutationResult, Exception | None]:
        with self._item_guard(rel):
            with self._index_guard():
                current = self._load_clean_index().get(rel)
                durable = self._load_remote_delete_pending().get(rel)
            if (
                not self._tombstone_matches(durable, tombstone)
                or not self._asset_generation_matches(
                    current,
                    tombstone,
                    allow_missing=True,
                )
            ):
                return DeleteMutationResult(completed=False, removed=False), None

            removed = False
            path = image_local_path(rel)
            if path.is_file():
                try:
                    path.unlink()
                except Exception as exc:
                    if path.exists():
                        return DeleteMutationResult(completed=False, removed=False), exc
                removed = True

            r2_storage_id = _clean(current.get("r2_storage_id")) if current else ""
            has_webdav = bool(current and current.get("webdav"))
            imagebed_id = _clean(current.get("imagebed_id")) if current else ""
            has_imagebed = bool(current and (current.get("imagebed") or imagebed_id))
            remote_failed = False
            remote_error: Exception | None = None
            if tombstone.get("remote") and r2_storage_id:
                target = image_storage_target_repository.get(r2_storage_id)
                if target is None:
                    remote_failed = True
                    remote_error = ImageStorageError("R2 图片存储目标不存在")
                else:
                    r2_client = self._r2_client(target)
                    try:
                        key = _clean(current.get("r2_key")) or self._r2_key(target, rel)
                        r2_client.delete_object(key)
                        removed = True
                    except Exception as exc:
                        remote_failed = True
                        remote_error = exc
                    finally:
                        r2_client.close()

            if tombstone.get("remote") and has_imagebed:
                # Best-effort: the PHP side also prunes objects on its own
                # schedule, so a failing delete must not block removing the
                # gallery entry (otherwise the UI keeps a permanently dead
                # asset listed).
                try:
                    self._delete_imagebed_remote(
                        self.settings(),
                        id=imagebed_id or None,
                        path=_clean(current.get("imagebed_path")) or rel,
                    )
                except Exception as exc:  # noqa: BLE001 - best-effort remote delete
                    logger.warning({
                        "event": "imagebed_delete_failed",
                        "rel": rel,
                        "error": (str(exc) or exc.__class__.__name__)[:500],
                    })
                removed = True

            if tombstone.get("remote") and (has_webdav or (not r2_storage_id and not has_imagebed)):
                if client is None:
                    remote_failed = True
                    remote_error = remote_error or ImageStorageError("WebDAV client is unavailable")
                else:
                    try:
                        removed = client.delete(rel) or removed
                    except Exception as exc:
                        remote_failed = True
                        remote_error = remote_error or exc

            if remote_failed:
                return (
                    DeleteMutationResult(
                        completed=removed and not bool(r2_storage_id),
                        removed=removed,
                        retry_remote=True,
                    ),
                    None if removed else remote_error,
                )

            return DeleteMutationResult(completed=True, removed=removed), None

    def _finalize_delete_batch(
        self,
        planned: dict[str, dict[str, object]],
        results: dict[str, DeleteMutationResult],
    ) -> None:
        with self._item_guards(planned):
            with self._index_guard():
                items = self._load_clean_index()
                pending = self._load_remote_delete_pending()
                catalog_changed = False
                pending_changed = False
                for rel, tombstone in planned.items():
                    durable = pending.get(rel)
                    if not self._tombstone_matches(durable, tombstone):
                        continue
                    current = items.get(rel)
                    generation_matches = self._asset_generation_matches(
                        current,
                        tombstone,
                        allow_missing=True,
                    )
                    result = results.get(rel)
                    if result is not None and result.completed and generation_matches:
                        if current is not None:
                            items.pop(rel, None)
                            catalog_changed = True
                    if (
                        result is None
                        or not generation_matches
                        or not result.retry_remote
                    ):
                        pending.pop(rel, None)
                        pending_changed = True
                if catalog_changed:
                    self._save_index(items)
                if pending_changed:
                    self._save_remote_delete_pending(pending)

    def delete_many(self, rels: list[str]) -> set[str]:
        safe_rels = list(dict.fromkeys(normalize_image_relative_path(rel) for rel in rels))
        if not safe_rels:
            return set()

        removed_rels: set[str] = set()
        completed_rels: set[str] = set()
        client: WebDAVClient | None = None
        terminal_error: Exception | None = None
        try:
            for offset in range(0, len(safe_rels), IMAGE_MUTATION_BATCH_SIZE):
                batch = safe_rels[offset:offset + IMAGE_MUTATION_BATCH_SIZE]
                try:
                    planned = self._prepare_delete_batch(batch)
                except Exception as exc:
                    terminal_error = exc
                    break
                results: dict[str, DeleteMutationResult] = {}
                batch_error: Exception | None = None
                # R2 assets carry their own target identity.  Only construct a
                # WebDAV client for entries that actually need the legacy
                # WebDAV deletion path; an R2-only batch must not depend on
                # unrelated WebDAV settings or session setup.
                needs_webdav = False
                if any(bool(item.get("remote")) for item in planned.values()):
                    with self._index_guard():
                        current_items = self._load_clean_index()
                    needs_webdav = any(
                        bool(item.get("remote"))
                        and bool(current_items.get(rel, {}).get("webdav"))
                        for rel, item in planned.items()
                    )
                if client is None and needs_webdav:
                    try:
                        client = WebDAVClient(self.settings())
                    except Exception as exc:
                        batch_error = exc

                if batch_error is None:
                    for safe_rel, tombstone in planned.items():
                        try:
                            result, error = self._mutate_delete_tombstone(
                                safe_rel,
                                tombstone,
                                client,
                            )
                        except Exception as exc:
                            results[safe_rel] = DeleteMutationResult(
                                completed=False,
                                removed=False,
                                retry_remote=True,
                            )
                            batch_error = exc
                            break
                        results[safe_rel] = result
                        if error is not None:
                            batch_error = error
                            break

                if batch_error is not None:
                    # Keep prepared tombstones for entries that were not
                    # reached after a client/setup or remote mutation error.
                    # They must be retried by the next delete or sync pass.
                    for safe_rel in planned:
                        results.setdefault(
                            safe_rel,
                            DeleteMutationResult(
                                completed=False,
                                removed=False,
                                retry_remote=True,
                            ),
                        )

                completed_rels.update(
                    rel for rel, result in results.items() if result.completed
                )
                removed_rels.update(
                    rel for rel, result in results.items() if result.removed
                )
                try:
                    self._finalize_delete_batch(planned, results)
                except Exception as exc:
                    batch_error = exc
                if batch_error is not None:
                    terminal_error = batch_error
                    break
        finally:
            if client is not None:
                client.session.close()

        if terminal_error is not None:
            raise ImageBatchDeleteError(terminal_error, completed_rels) from terminal_error
        return removed_rels

    @staticmethod
    def _compress_png(payload: bytes) -> bytes:
        output = io.BytesIO()
        with Image.open(io.BytesIO(payload)) as image:
            image = ImageOps.exif_transpose(image)
            image.save(output, format="PNG", optimize=True)
        return output.getvalue()

    @staticmethod
    def _remove_thumbnail(rel: str) -> None:
        safe_rel = normalize_image_relative_path(rel)
        for path in (
            config.image_thumbnails_dir / f"{safe_rel}.png",
            config.image_thumbnails_dir / safe_rel,
        ):
            if path.is_file():
                try:
                    path.unlink()
                except OSError:
                    pass

    def compress_local_images(self, quality: int = 60) -> dict[str, int]:
        del quality  # Kept for the existing API contract; PNG optimization has no quality level.
        updates: dict[str, dict[str, object]] = {}
        image_root = config.images_dir
        for path in sorted(image_root.rglob("*.png")):
            if not path.is_file():
                continue
            rel = path.relative_to(image_root).as_posix()
            temp_path = path.with_name(f".{path.name}.compress.tmp")
            with self._item_guard(rel):
                try:
                    original = path.read_bytes()
                    compressed = self._compress_png(original)
                    if len(compressed) >= len(original):
                        continue
                    temp_path.write_bytes(compressed)
                    temp_path.replace(path)
                    stat = path.stat()
                    dimensions = _image_dimensions(compressed)
                    self._remove_thumbnail(rel)
                    updates[rel] = {
                        "size": len(compressed),
                        "saved_bytes": len(original) - len(compressed),
                        "mtime_ns": stat.st_mtime_ns,
                        **({"width": dimensions[0], "height": dimensions[1]} if dimensions else {}),
                    }
                except Exception:
                    continue
                finally:
                    if temp_path.is_file():
                        try:
                            temp_path.unlink()
                        except OSError:
                            pass

        committed: dict[str, dict[str, object]] = {}
        update_items = list(updates.items())
        for offset in range(0, len(update_items), IMAGE_MUTATION_BATCH_SIZE):
            batch = dict(update_items[offset:offset + IMAGE_MUTATION_BATCH_SIZE])
            batch_committed: dict[str, dict[str, object]] = {}
            with self._item_guards(batch):
                for rel, update in batch.items():
                    path = image_local_path(rel)
                    try:
                        stat = path.stat()
                    except OSError:
                        continue
                    if stat.st_size != update["size"] or stat.st_mtime_ns != update["mtime_ns"]:
                        continue
                    batch_committed[rel] = update

                if not batch_committed:
                    continue
                with self._index_guard():
                    items = self._load_clean_index()
                    for rel, update in batch_committed.items():
                        path = image_local_path(rel)
                        current = items.get(rel, {})
                        webdav_exists = bool(current.get("webdav"))
                        r2_exists = bool(current.get("r2") or current.get("r2_storage_id"))
                        imagebed_exists = bool(
                            current.get("imagebed") or current.get("imagebed_id")
                        )
                        remote_stale = bool(
                            webdav_exists
                            or r2_exists
                            or current.get("remote_sync_pending")
                            or current.get("r2_sync_pending")
                        )
                        remote_exists = webdav_exists or r2_exists or imagebed_exists
                        item = {
                            **current,
                            "rel": rel,
                            "path": rel,
                            "name": path.name,
                            "date": str(
                                current.get("date")
                                or (
                                    "-".join(rel.split("/")[:3])
                                    if len(rel.split("/")) >= 4
                                    else _mtime_date(path)
                                )
                            ),
                            "size": int(update["size"]),
                            "created_at": str(current.get("created_at") or _mtime_datetime(path)),
                            "storage": (
                                "imagebed"
                                if imagebed_exists
                                else ("both" if remote_exists else "local")
                            ),
                            "local": True,
                            "webdav": webdav_exists,
                            "remote_url": str(current.get("remote_url") or ""),
                            "generation": self._item_generation(current) or self._new_generation(),
                        }
                        if "width" in update and "height" in update:
                            item["width"] = int(update["width"])
                            item["height"] = int(update["height"])
                        if remote_stale:
                            item["remote_sync_pending"] = True
                        else:
                            item.pop("remote_sync_pending", None)
                        if r2_exists:
                            item["r2_sync_pending"] = True
                        items[rel] = item
                    self._save_index(items)
            committed.update(batch_committed)

        saved = sum(int(update["saved_bytes"]) for update in committed.values())
        return {
            "compressed": len(committed),
            "saved_bytes": saved,
            "saved_mb": saved // (1024 * 1024),
        }

    @staticmethod
    def _published_sync_item(update: dict[str, object]) -> dict[str, object]:
        return {key: value for key, value in update.items() if not key.startswith("_")}

    def _repair_stale_sync_item(
        self,
        client: WebDAVClient,
        rel: str,
    ) -> tuple[bool, bool, bool]:
        with self._item_guard(rel):
            path = image_local_path(rel)
            if not path.is_file():
                return False, True, False
            try:
                payload = path.read_bytes()
                with self._index_guard():
                    current = self._load_clean_index().get(rel, {})
                update = self._sync_item(path, rel, current, payload, "")
                remote_url = client.put(rel, payload)
                update["remote_url"] = remote_url
                update = self._published_sync_item(update)
                with self._index_guard():
                    items = self._load_clean_index()
                    current = items.get(rel, {})
                    merged = {
                        **current,
                        **update,
                        "created_at": str(current.get("created_at") or update["created_at"]),
                        "generation": (
                            self._item_generation(current)
                            or self._item_generation(update)
                            or self._new_generation()
                        ),
                    }
                    merged.pop("remote_sync_pending", None)
                    items[rel] = merged
                    self._save_index(items)
                return True, False, False
            except Exception:
                return False, False, True

    def _commit_sync_batch(
        self,
        client: WebDAVClient,
        updates: dict[str, dict[str, object]],
    ) -> tuple[set[str], set[str], int]:
        merged_rels: set[str] = set()
        cleanup_remote: set[str] = set()
        stale_rels: set[str] = set()
        with self._item_guards(updates):
            current_payloads: dict[str, bytes] = {}
            for rel in updates:
                path = image_local_path(rel)
                if not path.is_file():
                    cleanup_remote.add(rel)
                    continue
                try:
                    current_payloads[rel] = path.read_bytes()
                except OSError:
                    cleanup_remote.add(rel)

            with self._index_guard():
                items = self._load_clean_index()
                changed = False
                for rel, update in updates.items():
                    if rel in cleanup_remote:
                        continue
                    current_payload = current_payloads[rel]
                    if hashlib.sha256(current_payload).hexdigest() != update.get("_content_sha256"):
                        current = items.get(rel, {})
                        remote_url = str(update.get("remote_url") or current.get("remote_url") or "")
                        local_update = self._published_sync_item(
                            self._sync_item(
                                image_local_path(rel),
                                rel,
                                current,
                                current_payload,
                                remote_url,
                            )
                        )
                        pending = {
                            **current,
                            **local_update,
                            "storage": "both",
                            "local": True,
                            "webdav": True,
                            "remote_url": remote_url,
                            "remote_sync_pending": True,
                            "generation": (
                                self._item_generation(current)
                                or self._item_generation(local_update)
                                or self._new_generation()
                            ),
                        }
                        items[rel] = pending
                        stale_rels.add(rel)
                        changed = True
                        continue
                    current = items.get(rel, {})
                    published = self._published_sync_item(update)
                    merged = {
                        **current,
                        **published,
                        "created_at": str(current.get("created_at") or published["created_at"]),
                        "generation": (
                            self._item_generation(current)
                            or self._item_generation(published)
                            or self._new_generation()
                        ),
                    }
                    merged.pop("remote_sync_pending", None)
                    items[rel] = merged
                    merged_rels.add(rel)
                    changed = True
                if changed:
                    self._save_index(items)

        failed = 0
        for rel in stale_rels:
            repaired, needs_cleanup, repair_failed = self._repair_stale_sync_item(client, rel)
            if repaired:
                merged_rels.add(rel)
            if needs_cleanup:
                cleanup_remote.add(rel)
            if repair_failed:
                failed += 1
        return merged_rels, cleanup_remote, failed

    def _cleanup_remote_candidates(
        self,
        client: WebDAVClient,
        candidates: set[str],
        pending: dict[str, dict[str, object]],
    ) -> int:
        candidate_rels = sorted(candidates)
        for offset in range(0, len(candidate_rels), IMAGE_MUTATION_BATCH_SIZE):
            batch = candidate_rels[offset:offset + IMAGE_MUTATION_BATCH_SIZE]
            with self._item_guards(batch):
                with self._index_guard():
                    items = self._load_clean_index()
                    durable = self._load_remote_delete_pending()
                    changed = False
                    for rel in batch:
                        if rel in durable:
                            continue
                        if items.get(rel) is not None or image_local_path(rel).is_file():
                            continue
                        durable[rel] = self._delete_tombstone(
                            generation="",
                            scope="remote",
                            remote=True,
                        )
                        changed = True
                    if changed:
                        self._save_remote_delete_pending(durable)

        failed = 0
        for rel in sorted(candidates | set(pending)):
            with self._item_guard(rel):
                with self._index_guard():
                    current = self._load_clean_index().get(rel)
                    tombstone = self._load_remote_delete_pending().get(rel)
                if tombstone is None:
                    continue
                local_exists = image_local_path(rel).is_file()

                scope = _clean(tombstone.get("scope"))
                generation_matches = self._asset_generation_matches(
                    current,
                    tombstone,
                    allow_missing=True,
                )
                superseded = (
                    (scope == "asset" and not generation_matches)
                    or (scope == "remote" and (current is not None or local_exists))
                )
                if superseded:
                    with self._index_guard():
                        durable = self._load_remote_delete_pending()
                        if self._tombstone_matches(durable.get(rel), tombstone):
                            durable.pop(rel, None)
                            self._save_remote_delete_pending(durable)
                    continue

                if scope == "asset" and local_exists:
                    try:
                        image_local_path(rel).unlink()
                    except Exception:
                        if image_local_path(rel).exists():
                            failed += 1
                            continue

                if tombstone.get("remote"):
                    try:
                        client.delete(rel)
                    except Exception:
                        failed += 1
                        continue

                with self._index_guard():
                    items = self._load_clean_index()
                    durable = self._load_remote_delete_pending()
                    if not self._tombstone_matches(durable.get(rel), tombstone):
                        continue
                    latest = items.get(rel)
                    if scope == "asset" and self._asset_generation_matches(
                        latest,
                        tombstone,
                        allow_missing=True,
                    ):
                        if latest is not None:
                            items.pop(rel, None)
                            self._save_index(items)
                    durable.pop(rel, None)
                    self._save_remote_delete_pending(durable)
        return failed

    def _sync_all_locked(self, settings: dict[str, object]) -> dict[str, int]:
        with self._index_guard():
            snapshot = self._load_clean_index()
            pending_remote_deletes = self._load_remote_delete_pending()

        skipped = 0
        failed = 0
        updates: dict[str, dict[str, object]] = {}
        uncertain_remote: set[str] = set()
        client = WebDAVClient(settings)
        image_root = config.images_dir
        try:
            for path in sorted(image_root.rglob("*")):
                if not path.is_file() or not _is_image_rel(path.name):
                    continue
                rel = path.relative_to(image_root).as_posix()
                item = snapshot.get(rel, {})
                tombstone = pending_remote_deletes.get(rel)
                if (
                    tombstone is not None
                    and _clean(tombstone.get("scope")) == "asset"
                    and self._asset_generation_matches(
                        item if item else None,
                        tombstone,
                        allow_missing=True,
                    )
                ):
                    continue
                indexed_size = item.get("size")
                try:
                    catalog_matches_local = int(indexed_size) == path.stat().st_size
                except (OSError, TypeError, ValueError):
                    catalog_matches_local = False
                if (
                    item.get("webdav")
                    and not item.get("remote_sync_pending")
                    and catalog_matches_local
                ):
                    skipped += 1
                    continue
                try:
                    payload = path.read_bytes()
                    update = self._sync_item(path, rel, item, payload, "")
                    remote_url = client.put(rel, payload)
                    update["remote_url"] = remote_url
                    updates[rel] = update
                except Exception:
                    failed += 1
                    uncertain_remote.add(rel)

            merged: set[str] = set()
            cleanup_remote: set[str] = set()
            update_items = list(updates.items())
            for offset in range(0, len(update_items), IMAGE_SYNC_MERGE_BATCH_SIZE):
                batch = dict(update_items[offset:offset + IMAGE_SYNC_MERGE_BATCH_SIZE])
                batch_merged, batch_cleanup, batch_failed = self._commit_sync_batch(client, batch)
                merged.update(batch_merged)
                cleanup_remote.update(batch_cleanup)
                failed += batch_failed

            failed += self._cleanup_remote_candidates(
                client,
                cleanup_remote | uncertain_remote,
                pending_remote_deletes,
            )
            return {"uploaded": len(merged), "skipped": skipped, "failed": failed}
        finally:
            client.session.close()

    def _sync_r2_all_locked(self) -> dict[str, int]:
        image_storage_target_repository.ensure_legacy_target(self.settings())

        with self._index_guard():
            snapshot = self._load_clean_index()
            pending_remote_deletes = self._load_remote_delete_pending()

        targets = {
            target.id: target
            for target in image_storage_target_repository.list()
        }
        enabled_target_ids = {
            target.id
            for target in image_storage_target_repository.list(enabled_only=True)
        }
        target_usage = self._r2_target_usage()
        image_root = config.images_dir
        uploaded = 0
        skipped = 0
        failed = 0

        pending_webdav_client: WebDAVClient | None = None
        try:
            for rel, tombstone in pending_remote_deletes.items():
                item = snapshot.get(rel)
                if (
                    not item
                    or _clean(tombstone.get("scope")) != "asset"
                    or not tombstone.get("remote")
                    or not self._asset_generation_matches(item, tombstone, allow_missing=False)
                ):
                    continue
                needs_webdav = bool(item.get("webdav") or not _clean(item.get("r2_storage_id")))
                if needs_webdav and pending_webdav_client is None:
                    try:
                        pending_webdav_client = WebDAVClient(self.settings())
                    except Exception:
                        pass
                try:
                    result, error = self._mutate_delete_tombstone(
                        rel,
                        tombstone,
                        pending_webdav_client,
                    )
                    self._finalize_delete_batch({rel: tombstone}, {rel: result})
                    if error is not None or not result.completed:
                        failed += 1
                except Exception:
                    failed += 1
        finally:
            if pending_webdav_client is not None:
                pending_webdav_client.session.close()

        with self._index_guard():
            snapshot = self._load_clean_index()
            pending_remote_deletes = self._load_remote_delete_pending()
        target_usage = self._r2_target_usage()

        for path in sorted(image_root.rglob("*")):
            if not path.is_file() or not _is_image_rel(path.name):
                continue
            rel = path.relative_to(image_root).as_posix()
            original = snapshot.get(rel, {})
            tombstone = pending_remote_deletes.get(rel)
            if (
                tombstone is not None
                and _clean(tombstone.get("scope")) == "asset"
                and self._asset_generation_matches(original or None, tombstone, allow_missing=True)
            ):
                continue

            with self._item_guard(rel):
                try:
                    payload = path.read_bytes()
                except OSError:
                    failed += 1
                    continue

                with self._index_guard():
                    current = self._load_clean_index().get(rel, {})
                    tombstone = self._load_remote_delete_pending().get(rel)
                if (
                    tombstone is not None
                    and _clean(tombstone.get("scope")) == "asset"
                    and self._asset_generation_matches(current or None, tombstone, allow_missing=True)
                ):
                    continue

                assigned_id = _clean(current.get("r2_storage_id"))
                size_matches = _indexed_size(current) == len(payload)
                has_pending = bool(current.get("r2_sync_pending") or current.get("remote_sync_pending"))
                assigned = targets.get(assigned_id) if assigned_id else None
                if assigned is not None and not has_pending and size_matches:
                    skipped += 1
                    continue

                if assigned_id and assigned is not None:
                    candidates = [assigned]
                else:
                    candidates = sorted(
                        (target for target_id, target in targets.items() if target_id in enabled_target_ids),
                        key=lambda target: (target_usage.get(target.id, 0), target.id),
                    )

                last_error = "未配置可用的 R2 图片存储目标"
                selected: ImageStorageTarget | None = None
                selected_key = ""
                for target in candidates:
                    if target is None:
                        continue
                    key = _clean(current.get("r2_key")) if target.id == assigned_id else ""
                    key = key or self._r2_key(target, rel)
                    client = self._r2_client(target)
                    try:
                        client.upload_bytes(key, payload, content_type="image/png")
                        image_storage_target_repository.update_health(target.id, status="healthy")
                        selected = target
                        selected_key = key
                        break
                    except Exception as exc:
                        last_error = str(exc) or exc.__class__.__name__
                        image_storage_target_repository.update_health(
                            target.id,
                            status="error",
                            error=last_error,
                        )
                    finally:
                        client.close()

                if selected is None:
                    failed += 1
                    with self._index_guard():
                        items = self._load_clean_index()
                        latest = items.get(rel)
                        if latest is not None:
                            latest["r2_sync_pending"] = True
                            latest["r2_error"] = last_error[:512]
                            items[rel] = latest
                            self._save_index(items)
                    continue

                try:
                    latest_payload = path.read_bytes()
                except OSError:
                    failed += 1
                    continue
                if hashlib.sha256(latest_payload).digest() != hashlib.sha256(payload).digest():
                    failed += 1
                    with self._index_guard():
                        items = self._load_clean_index()
                        latest = items.get(rel)
                        if latest is not None:
                            latest["r2_sync_pending"] = True
                            latest["remote_sync_pending"] = True
                            items[rel] = latest
                            self._save_index(items)
                    continue

                with self._index_guard():
                    items = self._load_clean_index()
                    latest = items.get(rel, current)
                    updated = {
                        **latest,
                        "rel": rel,
                        "path": rel,
                        "name": path.name,
                        "size": len(payload),
                        "storage": "both" if bool(latest.get("webdav")) else "r2",
                        "local": True,
                        "r2": True,
                        "r2_storage_id": selected.id,
                        "r2_key": selected_key,
                        "remote_url": self._r2_url(selected, selected_key),
                        "generation": self._item_generation(latest) or self._new_generation(),
                    }
                    updated.pop("r2_sync_pending", None)
                    updated.pop("remote_sync_pending", None)
                    updated.pop("r2_error", None)
                    items[rel] = updated
                    self._save_index(items)
                target_usage[selected.id] = target_usage.get(selected.id, 0) + len(payload)
                uploaded += 1

        return {"uploaded": uploaded, "skipped": skipped, "failed": failed}

    def sync_all(self) -> dict[str, int]:
        settings = self.settings()
        mode = self.mode()
        if mode == "r2":
            with interprocess_lock(self._sync_file_lock):
                return self._sync_r2_all_locked()
        if mode == "imagebed":
            # Every stored image already lives on the PHP side; the only sync
            # work left is replaying the async upload queue (pending items).
            self._requeue_pending_imagebed_uploads()
            self._ensure_imagebed_upload_worker()
            return {"uploaded": 0, "skipped": 0, "failed": 0}
        if mode not in {"webdav", "both"}:
            raise ImageStorageError("WebDAV 图片存储未启用")
        with interprocess_lock(self._sync_file_lock):
            return self._sync_all_locked(settings)

    def test_webdav(self) -> dict[str, object]:
        return WebDAVClient(self.settings()).test()

    # ------------------------------------------------------------------
    # Async image-bed upload worker (mode == "imagebed")
    # ------------------------------------------------------------------
    def _imagebed_upload_concurrency(self) -> int:
        """Configured number of concurrent image-bed upload workers (1..32)."""
        settings = self.settings()
        return _setting_int(
            settings,
            "imagebed_upload_concurrency",
            int(DEFAULT_IMAGE_STORAGE["imagebed_upload_concurrency"]),
            1,
            32,
        )

    def _start_missing_imagebed_upload_workers_locked(self) -> list[Thread]:
        """Start workers up to the configured concurrency.

        The caller must hold ``_imagebed_upload_condition``.
        """
        alive = [thread for thread in self._imagebed_upload_threads if thread.is_alive()]
        self._imagebed_upload_threads = alive
        desired = self._imagebed_upload_concurrency()
        for _ in range(max(0, desired - len(alive))):
            self._imagebed_upload_next_worker_index += 1
            worker_index = self._imagebed_upload_next_worker_index
            thread = Thread(
                target=self._imagebed_upload_worker_loop,
                args=(worker_index,),
                name="imagebed-upload-worker",
                daemon=True,
            )
            self._imagebed_upload_threads.append(thread)
            thread.start()
        return list(self._imagebed_upload_threads)

    def start_imagebed_upload_worker(self, stop_event: Event | None = None) -> list[Thread]:
        """Start/reconcile the daemon workers that push pending assets.

        ``imagebed_upload_concurrency`` (default 4) workers share one due-time
        heap, so uploads run in parallel and scale with the aggregated
        international bandwidth measured on the operation box.  The call is
        idempotent: existing live workers are kept and only the missing ones are
        started, so the cleanup scheduler startup, ``sync_all`` and the periodic
        scan can all call it safely.  Each worker's first loop iteration scans
        the index, which is what makes a restart resume pending uploads.

        Returns the list of current worker threads.
        """
        with self._imagebed_upload_condition:
            if stop_event is not None:
                self._imagebed_upload_external_stop = stop_event
            self._imagebed_upload_stop.clear()
            return self._start_missing_imagebed_upload_workers_locked()

    def _reconcile_imagebed_upload_workers(self) -> None:
        """Scale the pool while running; never resurrects a stopped pool.

        Called from each worker's periodic scan so raising
        ``imagebed_upload_concurrency`` takes effect without a restart.  A
        shrinking value only takes effect after a restart (extra workers keep
        draining the shared queue).
        """
        with self._imagebed_upload_condition:
            if self._imagebed_upload_should_stop():
                return
            self._start_missing_imagebed_upload_workers_locked()

    def _ensure_imagebed_upload_worker(self) -> None:
        """Lazy safety net so a pending asset is never uploaded by nobody."""
        try:
            self.start_imagebed_upload_worker()
        except Exception as exc:  # noqa: BLE001 - generation must not fail here
            logger.error({
                "event": "imagebed_upload_worker_start_failed",
                "error": (str(exc) or exc.__class__.__name__)[:500],
            })

    def stop_imagebed_upload_worker(self, timeout: float = 5.0) -> None:
        with self._imagebed_upload_condition:
            self._imagebed_upload_stop.set()
            self._imagebed_upload_condition.notify_all()
            threads = list(self._imagebed_upload_threads)
        for thread in threads:
            if thread.is_alive():
                thread.join(timeout=max(0.0, float(timeout)))

    def _imagebed_upload_should_stop(self) -> bool:
        external = self._imagebed_upload_external_stop
        return self._imagebed_upload_stop.is_set() or (
            external is not None and external.is_set()
        )

    def _enqueue_imagebed_upload(self, rel: str, delay_seconds: float = 0.0) -> bool:
        try:
            safe_rel = normalize_image_relative_path(rel)
        except HTTPException:
            return False
        with self._imagebed_upload_condition:
            if (
                safe_rel in self._imagebed_upload_scheduled
                or safe_rel in self._imagebed_upload_inflight
            ):
                return False
            self._imagebed_upload_sequence += 1
            heappush(
                self._imagebed_upload_heap,
                (
                    time.monotonic() + max(0.0, float(delay_seconds)),
                    self._imagebed_upload_sequence,
                    safe_rel,
                ),
            )
            self._imagebed_upload_scheduled.add(safe_rel)
            self._imagebed_upload_condition.notify_all()
        return True

    def _next_imagebed_upload_job(self) -> str | None:
        with self._imagebed_upload_condition:
            while not self._imagebed_upload_should_stop():
                now = time.monotonic()
                if self._imagebed_upload_heap and self._imagebed_upload_heap[0][0] <= now:
                    _, _, rel = heappop(self._imagebed_upload_heap)
                    self._imagebed_upload_scheduled.discard(rel)
                    if rel in self._imagebed_upload_inflight:
                        # Defensive: the in-flight guard already filters out
                        # duplicate enqueues, never hand one asset to two workers.
                        continue
                    self._imagebed_upload_inflight.add(rel)
                    return rel
                wait_seconds = IMAGEBED_UPLOAD_IDLE_WAIT_SECS
                if self._imagebed_upload_heap:
                    wait_seconds = min(
                        max(self._imagebed_upload_heap[0][0] - now, 0.05),
                        IMAGEBED_UPLOAD_IDLE_WAIT_SECS,
                    )
                self._imagebed_upload_condition.wait(wait_seconds)
            return None

    def _finish_imagebed_upload_job(
        self,
        rel: str,
        retry_delay: float | None,
    ) -> None:
        """Release the in-flight slot and schedule the failure retry, if any.

        Both happen under one condition acquisition so a periodic scan cannot
        enqueue the asset in the window between the two.
        """
        with self._imagebed_upload_condition:
            self._imagebed_upload_inflight.discard(rel)
            if retry_delay is not None and rel not in self._imagebed_upload_scheduled:
                self._imagebed_upload_sequence += 1
                heappush(
                    self._imagebed_upload_heap,
                    (
                        time.monotonic() + max(0.0, float(retry_delay)),
                        self._imagebed_upload_sequence,
                        rel,
                    ),
                )
                self._imagebed_upload_scheduled.add(rel)
            self._imagebed_upload_condition.notify_all()

    def _imagebed_upload_worker_loop(self, worker_index: int) -> None:
        next_scan_at = 0.0
        while not self._imagebed_upload_should_stop():
            if time.monotonic() >= next_scan_at:
                try:
                    self._requeue_pending_imagebed_uploads()
                except Exception as exc:  # noqa: BLE001 - worker must survive
                    logger.error({
                        "event": "imagebed_upload_scan_failed",
                        "worker_index": worker_index,
                        "error": (str(exc) or exc.__class__.__name__)[:500],
                    })
                # Reconcile the pool while running so raising
                # imagebed_upload_concurrency takes effect without a restart.
                self._reconcile_imagebed_upload_workers()
                next_scan_at = time.monotonic() + IMAGEBED_UPLOAD_PENDING_SCAN_SECS
            rel = self._next_imagebed_upload_job()
            if rel is None:
                continue
            retry_delay: float | None = None
            try:
                retry_delay = self._process_imagebed_upload(rel)
            except Exception as exc:  # noqa: BLE001 - one asset cannot kill the worker
                logger.error({
                    "event": "imagebed_upload_worker_error",
                    "worker_index": worker_index,
                    "rel": rel,
                    "error": (str(exc) or exc.__class__.__name__)[:500],
                })
            finally:
                self._finish_imagebed_upload_job(rel, retry_delay)

    def _requeue_pending_imagebed_uploads(self) -> int:
        """Queue every index item still flagged ``imagebed_pending``."""
        settings = self.settings()
        if _clean(settings.get("mode")) != "imagebed":
            return 0
        try:
            with self._index_guard():
                items = self._load_clean_index()
        except Exception as exc:  # noqa: BLE001 - rescan happens on the next cycle
            logger.warning({
                "event": "imagebed_upload_pending_scan_failed",
                "error": (str(exc) or exc.__class__.__name__)[:500],
            })
            return 0
        queued = 0
        for rel, item in items.items():
            if not item.get("imagebed_pending"):
                continue
            if item.get("imagebed") or _clean(item.get("imagebed_id")):
                continue
            if self._enqueue_imagebed_upload(rel):
                queued += 1
        return queued

    def _clear_imagebed_pending(self, rel: str) -> None:
        with self._item_guard(rel):
            with self._index_guard():
                items = self._load_clean_index()
                item = items.get(rel)
                if not isinstance(item, dict) or not item.get("imagebed_pending"):
                    return
                item.pop("imagebed_pending", None)
                item.pop("imagebed_next_attempt_at", None)
                items[rel] = item
                self._save_index(items)

    def _process_imagebed_upload(self, rel: str) -> float | None:
        """Upload the delivery copy for one pending asset (worker task).

        Returns the retry backoff (seconds) when the attempt failed and must be
        rescheduled, ``None`` when there is nothing left to do for ``rel``.
        """
        settings = self.settings()
        if _clean(settings.get("mode")) != "imagebed":
            # Leave the item pending: the periodic scan picks it up again once
            # the operator re-enables the image bed.
            return None
        generation = ""
        attempts_before = 0
        payload = b""
        already_uploaded = False
        with self._item_guard(rel):
            with self._index_guard():
                item = self._load_clean_index().get(rel)
            if not isinstance(item, dict) or not item.get("imagebed_pending"):
                return None
            if item.get("imagebed") or _clean(item.get("imagebed_id")):
                already_uploaded = True
            else:
                generation = self._item_generation(item)
                attempts_before = _to_int(item.get("imagebed_attempts"))
                try:
                    payload = image_local_path(rel).read_bytes()
                except OSError:
                    payload = b""
        if already_uploaded:
            self._clear_imagebed_pending(rel)
            return None
        if not payload:
            return self._record_imagebed_upload_failure(
                rel,
                "本地原图不存在或读取失败",
                attempts_before,
            )

        max_edge, quality = imagebed_delivery_settings(settings)
        delivery_payload, delivery_extension = build_imagebed_delivery_copy(
            payload,
            max_edge=max_edge,
            quality=quality,
        )
        if len(delivery_payload) > IMAGEBED_MAX_UPLOAD_BYTES:
            return self._record_imagebed_upload_failure(
                rel,
                (
                    f"交付图 {len(delivery_payload)} 字节超过图床单文件上限 "
                    f"{IMAGEBED_MAX_UPLOAD_BYTES} 字节，保留本地原图"
                ),
                attempts_before,
                give_up=True,
            )
        filename = imagebed_delivery_filename(Path(rel).name, delivery_extension)
        content_type = image_mime_type(delivery_payload)
        # The international link is slow: a 60s timeout turned every large PNG
        # into a retry loop, so async uploads always allow at least 300s.
        configured_timeout = float(
            _setting_int(settings, "imagebed_timeout_seconds", 60, 5, 300)
        )
        upload_timeout = max(configured_timeout, IMAGEBED_UPLOAD_TIMEOUT_FLOOR)
        meta: dict[str, object] | None = None
        if self._imagebed_gateway_configured(settings):
            # An untouched original is streamed by the gateway from the local
            # image root (rel only, no bytes over localhost).  A compressed
            # delivery copy has different bytes/extension and is sent inline.
            inline_data = delivery_payload if delivery_extension else None
            meta = self._upload_imagebed_via_gateway(
                settings,
                rel,
                timeout_secs=upload_timeout,
                filename=filename,
                content_type=content_type,
                inline_data=inline_data,
            )
        if meta is None:
            # Existing Python path; also the single fallback for a failed,
            # unavailable or disabled gateway.  Worker retry scheduling is
            # intentionally unchanged (30/120/300s, max 3 retries).
            client = self._imagebed_client(settings, timeout=upload_timeout)
            try:
                fallback_meta = client.upload_bytes(
                    delivery_payload,
                    filename,
                    content_type,
                )
                if not _clean(fallback_meta.get("url")):
                    raise ImagebedError("图床返回数据缺少公开访问地址")
            except Exception as exc:  # noqa: BLE001 - scheduled retry below
                return self._record_imagebed_upload_failure(
                    rel,
                    str(exc) or exc.__class__.__name__,
                    attempts_before,
                )
            meta = fallback_meta
        self._apply_imagebed_upload_success(rel, generation, meta)
        return None

    def _record_imagebed_upload_failure(
        self,
        rel: str,
        error: str,
        attempts_before: int,
        *,
        give_up: bool = False,
    ) -> float | None:
        """Record a failed attempt, retry with backoff, or give up on the bed.

        The local original always stays; only the ``imagebed_pending`` flag is
        removed once the retry budget (initial attempt + three retries with
        30/120/300s backoff) is exhausted.  Returns the retry delay for the
        caller to reschedule (``None`` = gave up / nothing to schedule).
        """
        attempts = max(0, _to_int(attempts_before)) + 1
        retry_index = attempts - 1
        retry_delay: float | None = None
        retry_budget = min(IMAGEBED_UPLOAD_MAX_RETRIES, len(IMAGEBED_UPLOAD_RETRY_DELAYS))
        if not give_up and retry_index < retry_budget:
            retry_delay = IMAGEBED_UPLOAD_RETRY_DELAYS[retry_index]
        with self._item_guard(rel):
            with self._index_guard():
                items = self._load_clean_index()
                item = items.get(rel)
                if not isinstance(item, dict) or not item.get("imagebed_pending"):
                    return None
                updated = {
                    **item,
                    "imagebed_error": str(error or "")[:512],
                    "imagebed_attempts": attempts,
                    "imagebed_last_attempt_at": _now_iso(),
                }
                if retry_delay is not None:
                    updated["imagebed_next_attempt_at"] = (
                        beijing_datetime_from_timestamp(
                            time.time() + retry_delay
                        ).strftime("%Y-%m-%d %H:%M:%S")
                    )
                else:
                    updated.pop("imagebed_pending", None)
                    updated.pop("imagebed_next_attempt_at", None)
                    updated["imagebed_failed"] = True
                    updated["storage"] = "local"
                    updated["local"] = True
                items[rel] = updated
                self._save_index(items)
        logger.warning({
            "event": (
                "imagebed_upload_retry_scheduled"
                if retry_delay is not None
                else "imagebed_upload_gave_up"
            ),
            "rel": rel,
            "attempts": attempts,
            "retry_in_seconds": retry_delay,
            "error": str(error or "")[:500],
        })
        return retry_delay

    def _apply_imagebed_upload_success(
        self,
        rel: str,
        generation: str,
        meta: dict[str, object],
    ) -> None:
        remote_url = _clean(meta.get("url"))
        cleanup_orphan = False
        with self._item_guard(rel):
            with self._index_guard():
                items = self._load_clean_index()
                item = items.get(rel)
                deleting = rel in self._load_remote_delete_pending()
                if (
                    not isinstance(item, dict)
                    or not item.get("imagebed_pending")
                    or self._item_generation(item) != generation
                    or deleting
                ):
                    # The catalog entry was deleted or replaced while the slow
                    # upload was in flight; the remote object is an orphan.
                    cleanup_orphan = True
                else:
                    updated = {
                        **item,
                        "storage": "imagebed",
                        "imagebed": True,
                        "imagebed_id": _clean(meta.get("id")),
                        "imagebed_path": _clean(meta.get("path")),
                        "remote_url": remote_url,
                        "imagebed_uploaded_at": _now_iso(),
                        # The local original is kept until retention cleanup
                        # prunes it, so the gallery keeps a working fallback.
                        "local": True,
                    }
                    thumb_url = _clean(meta.get("thumb_url"))
                    if thumb_url:
                        updated["thumb_url"] = thumb_url
                    else:
                        updated.pop("thumb_url", None)
                    delivery_size = _to_int(meta.get("size"))
                    if delivery_size > 0:
                        updated["imagebed_size"] = delivery_size
                    for key in (
                        "imagebed_pending",
                        "imagebed_error",
                        "imagebed_attempts",
                        "imagebed_failed",
                        "imagebed_next_attempt_at",
                        "imagebed_last_attempt_at",
                    ):
                        updated.pop(key, None)
                    items[rel] = updated
                    self._save_index(items)
        if cleanup_orphan:
            self._delete_imagebed_remote_best_effort(meta, rel)
            return
        logger.info({
            "event": "imagebed_async_upload_done",
            "rel": rel,
            "remote_url": remote_url[:300],
        })

    def _delete_imagebed_remote_best_effort(
        self,
        meta: dict[str, object],
        rel: str,
    ) -> None:
        settings = self.settings()
        imagebed_id = _clean(meta.get("id"))
        imagebed_path = _clean(meta.get("path")) or rel
        try:
            self._delete_imagebed_remote(
                settings,
                id=imagebed_id or None,
                path=imagebed_path,
            )
        except Exception as exc:  # noqa: BLE001 - orphan cleanup is best-effort
            logger.warning({
                "event": "imagebed_orphan_cleanup_failed",
                "rel": rel,
                "imagebed_path": imagebed_path[:300],
                "error": (str(exc) or exc.__class__.__name__)[:500],
            })

    # ------------------------------------------------------------------
    # Self-hosted PHP image bed (mode == "imagebed")
    # ------------------------------------------------------------------
    def imagebed_settings(self) -> dict[str, object]:
        settings = self.settings()
        mode = _clean(settings.get("mode")) or "local"
        return {
            "enabled": mode == "imagebed",
            "base_url": _clean(settings.get("imagebed_base_url")),
            "api_path": _clean(settings.get("imagebed_api_path")) or "/GPT/api.php",
            # The stored token is never echoed back; has_token tells the
            # settings page whether leaving the field blank keeps it.
            "token": "",
            "has_token": bool(_clean(settings.get("imagebed_token"))),
            "public_base": _clean(settings.get("imagebed_public_base")),
            "max_mb": _setting_int(settings, "imagebed_max_mb", 0, 0, 10_485_760),
            "retention_hours": _setting_int(
                settings,
                "imagebed_retention_hours",
                0,
                0,
                87_600,
            ),
            "cleanup_interval_minutes": _setting_int(
                settings,
                "imagebed_cleanup_interval_minutes",
                60,
                5,
                10_080,
            ),
            "timeout_seconds": _setting_int(settings, "imagebed_timeout_seconds", 60, 5, 300),
        }

    def save_imagebed_settings(self, payload: dict[str, object]) -> dict[str, object]:
        settings = dict(self.settings())
        updates: dict[str, object] = {}
        text_fields = (
            ("base_url", "imagebed_base_url"),
            ("api_path", "imagebed_api_path"),
            ("public_base", "imagebed_public_base"),
        )
        for field, config_key in text_fields:
            if field in payload and payload[field] is not None:
                updates[config_key] = str(payload[field]).strip()
        int_fields = (
            ("max_mb", "imagebed_max_mb"),
            ("retention_hours", "imagebed_retention_hours"),
            ("cleanup_interval_minutes", "imagebed_cleanup_interval_minutes"),
            ("timeout_seconds", "imagebed_timeout_seconds"),
        )
        for field, config_key in int_fields:
            if field in payload and payload[field] is not None:
                updates[config_key] = payload[field]
        token = payload.get("token")
        if payload.get("clear_token"):
            updates["imagebed_token"] = ""
        elif token is not None and not looks_masked_secret(token):
            updates["imagebed_token"] = str(token).strip()
        if "enabled" in payload and payload["enabled"] is not None:
            enabled = bool(payload["enabled"])
            updates["enabled"] = enabled
            updates["mode"] = "imagebed" if enabled else "local"
        settings.update(updates)
        try:
            config.update({"image_storage": settings})
        except ValueError as exc:
            raise ImageStorageError(str(exc)) from exc
        return self.imagebed_settings()

    def test_imagebed(self) -> dict[str, object]:
        settings = self.settings()
        started = time.monotonic()
        health: dict[str, object] | None = None
        if self._imagebed_gateway_configured(settings):
            health = self._imagebed_health_via_gateway(settings)
        if health is None:
            client = self._imagebed_client(settings)
            try:
                health = client.health()
            except Exception as exc:  # noqa: BLE001 - surfaced as a test result
                return {
                    "ok": False,
                    "latency_ms": int((time.monotonic() - started) * 1000),
                    "storage": False,
                    "php": "",
                    "formats": [],
                    "message": str(exc) or exc.__class__.__name__,
                }
        latency_ms = int((time.monotonic() - started) * 1000)
        storage = bool(health.get("storage_writable"))
        healthy = bool(health.get("ok"))
        ok = healthy and storage
        if ok:
            message = "连接成功"
        elif not healthy:
            message = "图床健康检查返回异常"
        else:
            message = "图床可访问，但存储目录不可写"
        return {
            "ok": ok,
            "latency_ms": latency_ms,
            "storage": storage,
            "php": _clean(health.get("php")),
            "formats": [str(item) for item in (health.get("formats") or [])],
            "message": message,
        }

    def imagebed_usage(self) -> dict[str, object]:
        settings = self.settings()
        data: dict[str, object] | None = None
        if self._imagebed_gateway_configured(settings):
            data = self._imagebed_usage_via_gateway(settings)
        if data is None:
            client = self._imagebed_client(settings)
            try:
                data = client.stats()
            except Exception as exc:  # noqa: BLE001 - normalized to a storage error
                raise ImageStorageError(str(exc) or exc.__class__.__name__) from exc
        return _normalize_imagebed_usage(data)

    def imagebed_cleanup(self) -> dict[str, object]:
        settings = self.settings()
        if _clean(settings.get("mode")) != "imagebed":
            raise ImageStorageError("自建图床未启用")
        max_mb = _setting_int(settings, "imagebed_max_mb", 0, 0, 10_485_760)
        retention_hours = _setting_int(settings, "imagebed_retention_hours", 0, 0, 87_600)
        data: dict[str, object] | None = None
        if self._imagebed_gateway_configured(settings):
            data = self._imagebed_cleanup_via_gateway(
                settings,
                max_mb=max_mb,
                retention_hours=retention_hours,
            )
        if data is None:
            client = self._imagebed_client(settings)
            try:
                data = client.cleanup(
                    max_mb=max_mb,
                    retention_hours=retention_hours,
                )
            except Exception as exc:  # noqa: BLE001 - normalized to a storage error
                raise ImageStorageError(str(exc) or exc.__class__.__name__) from exc
        result: dict[str, object] = {
            "removed": max(0, _to_int(data.get("removed"))),
            "freed_mb": max(0.0, _to_float(data.get("freed_mb"))),
        }
        after = data.get("after")
        result["after"] = _normalize_imagebed_usage(after) if isinstance(after, dict) else None
        if retention_hours > 0:
            # Best-effort index hygiene: cleanup already removed the remote
            # files; drop their dead gallery rows so the index stays bounded.
            try:
                pruned = self.prune_expired_imagebed_index(retention_hours)
                if pruned > 0:
                    result["index_pruned"] = pruned
            except Exception as exc:  # noqa: BLE001 - never fail a successful cleanup
                logger.warning({
                    "event": "imagebed_index_prune_failed",
                    "error": str(exc)[:200],
                })
        return result


image_storage_service = ImageStorageService()


IMAGEBED_CLEANUP_STARTUP_DELAY_SECS = 120.0
IMAGEBED_CLEANUP_STOP_TICK_SECS = 5.0


def start_imagebed_upload_worker(stop_event: Event | None = None) -> list[Thread]:
    """Start/reconcile the process-wide async image-bed upload workers.

    ``imagebed_upload_concurrency`` workers share one queue; the call is
    idempotent and only starts the missing threads.  Each worker rescans
    ``imagebed_pending`` index entries on startup, so a process restart resumes
    uploads that were queued before the shutdown.
    """
    return image_storage_service.start_imagebed_upload_worker(stop_event)


def stop_imagebed_upload_worker(timeout: float = 5.0) -> None:
    image_storage_service.stop_imagebed_upload_worker(timeout)


def imagebed_cleanup_interval_seconds(settings: dict[str, object] | None = None) -> float:
    """Configured cleanup interval in seconds (clamped to 5 minutes .. 7 days)."""
    source = settings if isinstance(settings, dict) else config.get_image_storage_settings()
    minutes = _setting_int(source, "imagebed_cleanup_interval_minutes", 60, 5, 10_080)
    return float(minutes) * 60.0


def run_imagebed_cleanup_once() -> dict[str, object]:
    """Run one scheduled cleanup pass; never raises so the scheduler survives."""
    settings = config.get_image_storage_settings()
    if _clean(settings.get("mode")) != "imagebed":
        return {"skipped": True, "reason": "mode", "removed": 0, "freed_mb": 0.0}
    max_mb = _setting_int(settings, "imagebed_max_mb", 0, 0, 10_485_760)
    retention_hours = _setting_int(settings, "imagebed_retention_hours", 0, 0, 87_600)
    if max_mb <= 0 and retention_hours <= 0:
        return {"skipped": True, "reason": "policy", "removed": 0, "freed_mb": 0.0}
    try:
        result = image_storage_service.imagebed_cleanup()
    except Exception as exc:  # noqa: BLE001 - scheduled job must survive
        error = str(exc) or exc.__class__.__name__
        logger.warning({
            "event": "imagebed_scheduled_cleanup_failed",
            "error": error[:500],
            "max_mb": max_mb,
            "retention_hours": retention_hours,
        })
        return {
            "skipped": False,
            "ok": False,
            "removed": 0,
            "freed_mb": 0.0,
            "error": error,
        }
    removed = max(0, _to_int(result.get("removed")))
    freed_mb = max(0.0, _to_float(result.get("freed_mb")))
    index_pruned = max(0, _to_int(result.get("index_pruned")))
    event: dict[str, object] = {
        "event": "imagebed_scheduled_cleanup_done",
        "removed": removed,
        "freed_mb": freed_mb,
        "max_mb": max_mb,
        "retention_hours": retention_hours,
    }
    response: dict[str, object] = {
        "skipped": False,
        "ok": True,
        "removed": removed,
        "freed_mb": freed_mb,
    }
    if index_pruned > 0:
        # Only surfaced when rows were actually pruned; legacy payloads (and
        # tests) without index cleanup keep their exact shape.
        event["index_pruned"] = index_pruned
        response["index_pruned"] = index_pruned
    logger.info(event)
    return response


def start_imagebed_cleanup_scheduler(
    stop_event: Event,
    *,
    startup_delay_secs: float = IMAGEBED_CLEANUP_STARTUP_DELAY_SECS,
    interval_provider: Callable[[], float] | None = None,
    runner: Callable[[], dict[str, object]] | None = None,
) -> Thread:
    """Daemon thread that prunes the PHP image bed on the stored interval.

    The interval is re-read every cycle so saving a new value in the settings
    page takes effect without a restart; mode and policy checks happen inside
    ``run_imagebed_cleanup_once`` so a non-imagebed install does nothing.

    This factory is the image-bed background-service startup seam invoked from
    the application lifespan, so it also starts the async upload worker (the
    uploader first scans pending index entries, which is what makes uploads
    survive a restart).  Starting it is idempotent.
    """
    try:
        start_imagebed_upload_worker(stop_event)
    except Exception as exc:  # noqa: BLE001 - cleanup must still start
        logger.error({
            "event": "imagebed_upload_worker_start_failed",
            "error": (str(exc) or exc.__class__.__name__)[:500],
        })

    def worker() -> None:
        if stop_event.wait(max(0.0, float(startup_delay_secs))):
            return
        while not stop_event.is_set():
            try:
                (runner or run_imagebed_cleanup_once)()
            except Exception as exc:  # noqa: BLE001 - scheduler must survive
                logger.error({
                    "event": "imagebed_cleanup_scheduler_error",
                    "error": (str(exc) or exc.__class__.__name__)[:500],
                })
            try:
                interval = float(
                    (interval_provider or imagebed_cleanup_interval_seconds)()
                )
            except Exception:  # noqa: BLE001 - fall back to one hour
                interval = 3600.0
            remaining = max(1.0, interval)
            while remaining > 0 and not stop_event.is_set():
                tick = min(IMAGEBED_CLEANUP_STOP_TICK_SECS, remaining)
                if stop_event.wait(tick):
                    return
                remaining -= tick

    thread = Thread(
        target=worker,
        name="imagebed-cleanup-scheduler",
        daemon=True,
    )
    thread.start()
    return thread
