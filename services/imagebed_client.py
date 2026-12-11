"""Client for the self-hosted PHP image bed (``/GPT/api.php`` style API).

The PHP service is deployed outside this repository, so the contract is frozen
here and asserted by ``tests/test_imagebed_client.py``:

    POST {base}{api_path}?action=upload    multipart: file[, name]; X-Api-Token
    GET  {base}{api_path}?action=stats     X-Api-Token
    POST {base}{api_path}?action=cleanup   form: max_mb, retention_hours; X-Api-Token
    POST {base}{api_path}?action=delete    form: id | path; X-Api-Token
    GET  {base}{api_path}?action=health    no token

Successful responses look like ``{"code": 0, "data": {...}}``.  Any non-2xx
HTTP status or non-zero ``code`` is surfaced as a readable Chinese
``ImagebedError`` so the settings page and the gallery can show it verbatim.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from uuid import uuid4

DEFAULT_API_PATH = "/GPT/api.php"
DEFAULT_TIMEOUT_SECONDS = 60.0
MAX_TIMEOUT_SECONDS = 600.0
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
MAX_DOWNLOAD_BYTES = 64 * 1024 * 1024
USER_AGENT = "chatgpt2api-imagebed/1.0"

_MASK_CHARACTERS = frozenset("•*·.… ")


class ImagebedError(RuntimeError):
    """Raised when a self-hosted image bed request cannot be completed."""


def _clean(value: object) -> str:
    return str(value or "").strip()


def _as_bool(value: object, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"1", "true", "yes", "on", "ok"}:
            return True
        if lowered in {"0", "false", "no", "off"}:
            return False
        return default
    if value is None:
        return default
    return bool(value)


def _as_int(value: object, default: int = 0) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (OverflowError, TypeError, ValueError):
        return default


def _as_float(value: object, default: float = 0.0) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (OverflowError, TypeError, ValueError):
        return default


def normalize_api_path(value: object) -> str:
    raw = _clean(value) or DEFAULT_API_PATH
    if not raw.startswith("/"):
        raw = f"/{raw}"
    return raw


def normalize_base_url(value: object) -> str:
    return _clean(value).rstrip("/")


def clamp_timeout(value: object, default: float = DEFAULT_TIMEOUT_SECONDS) -> float:
    try:
        seconds = float(value)  # type: ignore[arg-type]
    except (OverflowError, TypeError, ValueError):
        seconds = float(default)
    return max(1.0, min(MAX_TIMEOUT_SECONDS, seconds))


def looks_masked_secret(value: object) -> bool:
    """True when an echoed secret is only a mask placeholder, not a real value."""
    raw = _clean(value)
    if not raw:
        return True
    return set(raw) <= _MASK_CHARACTERS


def _encode_multipart(
    boundary: str,
    fields: list[tuple[str, str | None, str | None, bytes]],
) -> bytes:
    chunks: list[bytes] = []
    for name, filename, content_type, content in fields:
        chunks.append(f"--{boundary}".encode("ascii"))
        if filename:
            disposition = (
                f'Content-Disposition: form-data; name="{name}"; filename="{filename}"'
            )
        else:
            disposition = f'Content-Disposition: form-data; name="{name}"'
        chunks.append(disposition.encode("utf-8"))
        if content_type:
            chunks.append(f"Content-Type: {content_type}".encode("ascii"))
        chunks.append(b"")
        chunks.append(content)
    chunks.append(f"--{boundary}--".encode("ascii"))
    chunks.append(b"")
    return b"\r\n".join(chunks)


def download_imagebed_bytes(
    url: str,
    *,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    max_bytes: int = MAX_DOWNLOAD_BYTES,
) -> bytes:
    """Fetch an already-uploaded image from its public URL."""
    target = _clean(url)
    if not target:
        raise ImagebedError("图床图片地址为空")
    parsed = urllib.parse.urlsplit(target)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ImagebedError("图床图片地址必须是 http(s) 地址")
    request = urllib.request.Request(
        target,
        headers={"Accept": "image/*", "User-Agent": USER_AGENT},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=clamp_timeout(timeout)) as response:
            if int(getattr(response, "status", 200)) >= 400:
                raise ImagebedError(f"读取图床图片失败：HTTP {response.status}")
            payload = response.read(max_bytes + 1)
    except ImagebedError:
        raise
    except urllib.error.HTTPError as exc:
        raise ImagebedError(f"读取图床图片失败：HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", None) or exc
        raise ImagebedError(f"读取图床图片失败：{reason}") from exc
    if len(payload) > max_bytes:
        raise ImagebedError("图床图片超过允许的大小")
    return bytes(payload)


class ImagebedClient:
    """Small JSON-over-HTTP client for the self-hosted PHP image bed."""

    def __init__(self, settings: dict[str, object] | None = None, *, timeout: float | None = None) -> None:
        source = settings if isinstance(settings, dict) else {}
        self.base_url = normalize_base_url(source.get("imagebed_base_url"))
        self.api_path = normalize_api_path(source.get("imagebed_api_path"))
        self.token = _clean(source.get("imagebed_token"))
        self.public_base = normalize_base_url(source.get("imagebed_public_base")) or self.base_url
        self.timeout = clamp_timeout(
            timeout if timeout is not None else source.get("imagebed_timeout_seconds")
        )
        parsed = urllib.parse.urlsplit(self.base_url)
        self._base_valid = parsed.scheme in {"http", "https"} and bool(parsed.netloc)

    @property
    def configured(self) -> bool:
        return self._base_valid and bool(self.token)

    def validate(self, *, require_token: bool = True) -> None:
        if not self.base_url:
            raise ImagebedError("自建图床未配置图床域名")
        if not self._base_valid:
            raise ImagebedError("图床域名必须是有效的 http(s) 地址")
        if require_token and not self.token:
            raise ImagebedError("自建图床未配置 API 令牌")

    def endpoint(self, action: str) -> str:
        query = urllib.parse.urlencode({"action": action})
        return f"{self.base_url}{self.api_path}?{query}"

    def public_url(self, path: str) -> str:
        """Build the public URL for a stored object path returned by the API."""
        raw = _clean(path)
        if not raw:
            return ""
        parsed = urllib.parse.urlsplit(raw)
        if parsed.scheme in {"http", "https"} and parsed.netloc:
            return raw
        if not self.public_base:
            return ""
        return f"{self.public_base}/{urllib.parse.quote(raw.lstrip('/'), safe='/')}"

    def _request(
        self,
        method: str,
        action: str,
        *,
        form: dict[str, object] | None = None,
        multipart: bytes | None = None,
        multipart_boundary: str = "",
        require_token: bool = True,
        timeout: float | None = None,
    ) -> dict[str, object]:
        self.validate(require_token=require_token)
        url = self.endpoint(action)
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
        if self.token:
            headers["X-Api-Token"] = self.token
        body: bytes | None = None
        if multipart is not None:
            content_type = f"multipart/form-data; boundary={multipart_boundary}"
            headers["Content-Type"] = content_type
            body = multipart
        elif form is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded; charset=utf-8"
            body = urllib.parse.urlencode(
                {
                    key: ("" if value is None else str(value))
                    for key, value in form.items()
                }
            ).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            headers=headers,
            method=method.upper(),
        )
        effective_timeout = clamp_timeout(
            timeout if timeout is not None else self.timeout
        )
        try:
            with urllib.request.urlopen(request, timeout=effective_timeout) as response:
                status = int(getattr(response, "status", 200))
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read(512).decode("utf-8", "replace").strip()
            except Exception:  # noqa: BLE001 - error body is best-effort only
                detail = ""
            suffix = f"（{detail}）" if detail else ""
            raise ImagebedError(f"图床请求失败：HTTP {exc.code}{suffix}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", None) or exc
            raise ImagebedError(f"连接图床失败：{reason}") from exc
        if status >= 400:
            raise ImagebedError(f"图床请求失败：HTTP {status}")
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ImagebedError("图床返回数据过大")
        try:
            payload = json.loads(raw.decode("utf-8", "replace"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            snippet = raw[:200].decode("utf-8", "replace").strip()
            raise ImagebedError(f"图床返回非 JSON 数据：{snippet or '空响应'}") from exc
        if not isinstance(payload, dict):
            raise ImagebedError("图床返回数据格式无效")
        code = payload.get("code", 0)
        if code not in (0, "0", None):
            message = _clean(
                payload.get("message")
                or payload.get("msg")
                or payload.get("error")
                or ""
            )
            raise ImagebedError(f"图床返回错误：{message or f'code={code}'}")
        data = payload.get("data")
        if data is None:
            data = {}
        if not isinstance(data, dict):
            raise ImagebedError("图床返回 data 字段格式无效")
        return data

    def upload_bytes(
        self,
        data: bytes,
        filename: str = "image.png",
        mime: str = "image/png",
    ) -> dict[str, object]:
        if not isinstance(data, (bytes, bytearray)) or not data:
            raise ImagebedError("上传图床的图片数据为空")
        payload = bytes(data)
        source_name = _clean(filename) or "image.png"
        content_type = _clean(mime) or "application/octet-stream"
        boundary = f"----chatgpt2api{uuid4().hex}"
        body = _encode_multipart(
            boundary,
            [
                ("file", source_name, content_type, payload),
                ("name", None, None, source_name.encode("utf-8")),
            ],
        )
        result = self._request(
            "POST",
            "upload",
            multipart=body,
            multipart_boundary=boundary,
        )
        return self._normalize_upload(result)

    def _normalize_upload(self, data: dict[str, object]) -> dict[str, object]:
        normalized = dict(data)
        url = _clean(normalized.get("url"))
        path = _clean(normalized.get("path"))
        if not url and path:
            url = self.public_url(path)
        if not url:
            raise ImagebedError("图床返回数据缺少公开访问地址（url/path）")
        normalized["id"] = _clean(normalized.get("id"))
        normalized["url"] = url
        normalized["path"] = path
        normalized["mime"] = _clean(normalized.get("mime")) or "image/png"
        normalized["size"] = _as_int(normalized.get("size"), 0)
        normalized["width"] = _as_int(normalized.get("width"), 0)
        normalized["height"] = _as_int(normalized.get("height"), 0)
        thumb = _clean(normalized.get("thumb_url"))
        if thumb:
            normalized["thumb_url"] = thumb
        return normalized

    def health(self) -> dict[str, object]:
        data = self._request("GET", "health", require_token=False)
        formats = data.get("formats")
        if isinstance(formats, str):
            formats = [
                item for item in re.split(r"[,/\s]+", formats.strip()) if item
            ]
        elif not isinstance(formats, list):
            formats = []
        storage = data.get("storage_writable")
        if storage is None:
            storage = data.get("storage")
        return {
            "ok": _as_bool(data.get("ok"), True),
            "storage_writable": _as_bool(storage, False),
            "php": _clean(data.get("php")),
            "formats": [str(item) for item in formats],
        }

    def stats(self) -> dict[str, object]:
        return self._request("GET", "stats")

    def cleanup(self, max_mb: int = 0, retention_hours: int = 0) -> dict[str, object]:
        return self._request(
            "POST",
            "cleanup",
            form={
                "max_mb": max(0, _as_int(max_mb, 0)),
                "retention_hours": max(0, _as_int(retention_hours, 0)),
            },
            timeout=self.timeout + 30.0,
        )

    def delete(self, *, id: str | None = None, path: str | None = None) -> dict[str, object]:
        target_id = _clean(id)
        target_path = _clean(path)
        if not target_id and not target_path:
            raise ImagebedError("删除图床图片需要提供 id 或 path")
        form: dict[str, object] = {}
        if target_id:
            form["id"] = target_id
        if target_path:
            form["path"] = target_path
        return self._request("POST", "delete", form=form)


__all__ = [
    "DEFAULT_API_PATH",
    "DEFAULT_TIMEOUT_SECONDS",
    "ImagebedClient",
    "ImagebedError",
    "clamp_timeout",
    "download_imagebed_bytes",
    "looks_masked_secret",
    "normalize_api_path",
    "normalize_base_url",
]
