"""Localize third-party generated media into the site's image store.

OpenAI-compatible creative channels answer with short-lived CDN URLs or with
inline base64.  Both are turned into assets served by the existing
``image_storage_service`` so a portal result never depends on an upstream link
and every generated image enters the normal gallery / retention lifecycle.

Upstream media are untrusted input:

* only ``http`` / ``https`` (plus ``data:`` image URIs) are accepted;
* loopback, private, link-local, metadata, multicast, reserved and otherwise
  non-global IPs are refused, including every address a hostname resolves to;
  the socket connection itself is pinned to the validated address so a
  DNS-rebinding answer cannot swap it after the check;
* redirects are followed manually and each hop is re-validated;
* one shared deadline covers every image in a response and per-image bytes are
  capped; declared MIME types and magic bytes must be png / jpeg / webp / gif.

Failures raise :class:`CreativeMediaError` (an ``HTTPException``) with a
structured ``code``.  There is no fallback to the upstream URL.  The plaintext
upstream URL is never returned to the user nor written to logs: only its host,
origin and SHA-256 hash are kept for audit.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import http.client
import io
import ipaddress
import json
import os
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import warnings
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from PIL import Image

from services.config import DATA_DIR
from services.image_storage_service import image_storage_service
from utils.log import logger

MAX_MEDIA_BYTES = 30 * 1024 * 1024
FETCH_TIMEOUT_SECONDS = 60.0
MAX_REDIRECTS = 3
MAX_IMAGE_PIXELS = 200_000_000
_READ_CHUNK = 64 * 1024
_MAX_URL_LENGTH = 8192
_USER_AGENT = "QingMeng-Creative-Media/2.8.27"
_ALLOWED_CONTENT_TYPES = frozenset({"image/png", "image/jpeg", "image/webp", "image/gif"})
_GENERIC_CONTENT_TYPES = frozenset({"", "application/octet-stream", "binary/octet-stream"})
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_MEDIA_AUDIT_FILE = Path(DATA_DIR) / "creative_media_audit.jsonl"
_AUDIT_ROTATE_BYTES = 2 * 1024 * 1024
_AUDIT_LOCK = threading.Lock()


class CreativeMediaError(HTTPException):
    """Structured upstream-media failure for portal-facing creative endpoints."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(status_code=status_code, detail={"error": message, "code": code})


def _fetch_failed(message: str = "上游图片下载失败，请稍后重试") -> CreativeMediaError:
    return CreativeMediaError(502, "upstream_media_fetch_failed", message)


def _timeout_error() -> CreativeMediaError:
    return CreativeMediaError(504, "upstream_media_timeout", "上游图片下载超时，请稍后重试")


def _too_large() -> CreativeMediaError:
    return CreativeMediaError(502, "upstream_media_too_large", "上游图片超过大小限制，无法保存")


def _unsupported_type() -> CreativeMediaError:
    return CreativeMediaError(502, "upstream_media_unsupported_type", "上游返回的文件不是受支持的图片格式")


def _clean(value: object) -> str:
    return str(value or "").strip()


def _content_type_header(headers: object) -> str:
    try:
        raw = headers.get("Content-Type") if headers is not None else ""
    except AttributeError:
        raw = ""
    return _normalize_declared_type(raw)


def _normalize_declared_type(value: object) -> str:
    text = _clean(value).split(";", 1)[0].strip().lower()
    if text == "image/jpg":
        return "image/jpeg"
    return text


def _declared_type_allowed(value: str) -> bool:
    return (not value) or value in _ALLOWED_CONTENT_TYPES or value in _GENERIC_CONTENT_TYPES


def _content_length(headers: object) -> int | None:
    try:
        raw = headers.get("Content-Length") if headers is not None else None
    except AttributeError:
        raw = None
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return None
    return value if value >= 0 else None


# ---------------------------------------------------------------------------
# SSRF guard: parse -> resolve -> validate every IP -> pin the connection
# ---------------------------------------------------------------------------


def _ip_literal(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        return None


def _ip_is_public(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    candidates = [address]
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        candidates.append(mapped)
    for candidate in candidates:
        if (
            candidate.is_private
            or candidate.is_loopback
            or candidate.is_link_local
            or candidate.is_multicast
            or candidate.is_reserved
            or candidate.is_unspecified
            or not candidate.is_global
        ):
            return False
    return True


def _resolve_public_addresses(host: str, port: int) -> list[tuple]:
    """Resolve ``host`` and refuse if *any* answer is not a global IP."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError, OSError):
        raise _fetch_failed("无法解析上游图片域名") from None
    if not infos:
        raise _fetch_failed("无法解析上游图片域名")
    for info in infos:
        sockaddr = info[4]
        try:
            raw_address = str(sockaddr[0])
        except (IndexError, TypeError):
            raise _fetch_failed("上游图片地址无效") from None
        parsed = _ip_literal(raw_address)
        if parsed is None or not _ip_is_public(parsed):
            raise _fetch_failed("上游图片地址指向不允许访问的网络")
    return infos


def validate_remote_url(url: object) -> str:
    """Return the stripped URL when it is an allowed public http(s) target."""
    value = _clean(url)
    if not value or len(value) > _MAX_URL_LENGTH:
        raise _fetch_failed("上游图片地址无效")
    if any(ord(char) < 0x20 or char in "\r\n\t" for char in value):
        raise _fetch_failed("上游图片地址无效")
    try:
        parts = urllib.parse.urlsplit(value)
        port = parts.port
    except ValueError:
        raise _fetch_failed("上游图片地址无效") from None
    scheme = parts.scheme.lower()
    host = parts.hostname
    if scheme not in {"http", "https"} or not host:
        raise _fetch_failed("上游图片地址协议不受支持")
    if parts.username is not None or parts.password is not None:
        raise _fetch_failed("上游图片地址无效")
    if port is None:
        port = 443 if scheme == "https" else 80
    if port <= 0 or port > 65535:
        raise _fetch_failed("上游图片地址无效")
    literal = _ip_literal(host)
    if literal is not None:
        if not _ip_is_public(literal):
            raise _fetch_failed("上游图片地址指向不允许访问的网络")
    else:
        _resolve_public_addresses(host, port)
    return value


def _guarded_create_connection(
    address: tuple[str, int],
    timeout: float | object = socket._GLOBAL_DEFAULT_TIMEOUT,
    source_address: tuple[str, int] | None = None,
) -> socket.socket:
    """Like ``socket.create_connection`` but connect only to validated IPs.

    Validation happens on the very getaddrinfo result that is then connected,
    so a DNS-rebinding answer between the pre-check and the connect cannot
    slip a private address through.
    """
    host, port = address
    infos = _resolve_public_addresses(str(host), int(port))
    last_error: OSError | None = None
    for family, socktype, proto, _canonname, sockaddr in infos:
        sock: socket.socket | None = None
        try:
            sock = socket.socket(family, socktype, proto)
            if timeout is not socket._GLOBAL_DEFAULT_TIMEOUT and timeout is not None:
                sock.settimeout(timeout)  # type: ignore[arg-type]
            if source_address:
                sock.bind(source_address)
            sock.connect(sockaddr)
            return sock
        except OSError as exc:
            last_error = exc
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
    if last_error is not None:
        raise last_error
    raise OSError("getaddrinfo returns an empty list")


class _GuardedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._create_connection = _guarded_create_connection


class _GuardedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._create_connection = _guarded_create_connection


class _GuardedHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req: urllib.request.Request) -> Any:
        return self.do_open(_GuardedHTTPConnection, req)


class _GuardedHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req: urllib.request.Request) -> Any:
        return self.do_open(_GuardedHTTPSConnection, req, context=self._context)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Turn 3xx into ``HTTPError``; redirects are re-validated by the caller."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


def _build_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _GuardedHTTPHandler(),
        _GuardedHTTPSHandler(),
        _NoRedirectHandler(),
    )


def _open_url(request: urllib.request.Request, *, timeout: float) -> Any:
    """Test seam: one guarded request (no proxies, no automatic redirects)."""
    return _build_opener().open(request, timeout=timeout)


def _set_socket_timeout(response: object, seconds: float) -> None:
    """Best effort: shrink the reading socket to the remaining shared deadline."""
    try:
        sock = response.fp.raw._sock  # type: ignore[attr-defined]
        if sock is not None and seconds > 0:
            sock.settimeout(seconds)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Upstream image fetch
# ---------------------------------------------------------------------------


def _read_body(response: object, *, deadline: float, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise _timeout_error()
            _set_socket_timeout(response, remaining)
            chunk = response.read(_READ_CHUNK)  # type: ignore[attr-defined]
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise _too_large()
            chunks.append(chunk)
    except CreativeMediaError:
        raise
    except (TimeoutError, socket.timeout):
        raise _timeout_error() from None
    except Exception:
        raise _fetch_failed() from None
    return b"".join(chunks)


def fetch_remote_image(
    url: object,
    *,
    timeout: float = FETCH_TIMEOUT_SECONDS,
    max_bytes: int = MAX_MEDIA_BYTES,
) -> tuple[bytes, str]:
    """Download one public image.  Returns ``(bytes, declared_content_type)``."""
    try:
        budget = float(timeout)
    except (TypeError, ValueError):
        budget = 0.0
    if budget <= 0:
        raise _timeout_error()
    deadline = time.monotonic() + budget
    current = validate_remote_url(url)
    redirects = 0
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise _timeout_error()
        request = urllib.request.Request(
            current,
            headers={
                "Accept": "image/*,*/*;q=0.8",
                "Accept-Encoding": "identity",
                "User-Agent": _USER_AGENT,
            },
            method="GET",
        )
        try:
            response = _open_url(request, timeout=remaining)
        except urllib.error.HTTPError as exc:
            code = int(getattr(exc, "code", 0) or 0)
            headers = getattr(exc, "headers", None)
            location = ""
            if headers is not None:
                try:
                    location = _clean(headers.get("Location"))
                except AttributeError:
                    location = ""
            try:
                exc.close()
            except Exception:
                pass
            if code in _REDIRECT_STATUSES and location:
                if redirects >= MAX_REDIRECTS:
                    raise _fetch_failed("上游图片重定向次数过多") from None
                redirects += 1
                current = validate_remote_url(urllib.parse.urljoin(current, location))
                continue
            raise _fetch_failed() from None
        except CreativeMediaError:
            raise
        except (TimeoutError, socket.timeout):
            raise _timeout_error() from None
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", None)
            if isinstance(reason, (TimeoutError, socket.timeout)) or "timed out" in str(reason).lower():
                raise _timeout_error() from None
            raise _fetch_failed() from None
        except OSError:
            raise _fetch_failed() from None
        except Exception:
            raise _fetch_failed() from None
        break

    try:
        try:
            status = getattr(response, "status", None)
            if status is None:
                getcode = getattr(response, "getcode", None)
                status = getcode() if callable(getcode) else 0
            if status is not None and int(status) and not 200 <= int(status) < 300:
                raise _fetch_failed()
            headers = getattr(response, "headers", None)
            declared = _content_type_header(headers)
            declared_length = _content_length(headers)
            if declared_length is not None and declared_length > max_bytes:
                raise _too_large()
            data = _read_body(response, deadline=deadline, max_bytes=max_bytes)
        except CreativeMediaError:
            raise
        except (TimeoutError, socket.timeout):
            raise _timeout_error() from None
        except Exception:
            raise _fetch_failed() from None
    finally:
        try:
            response.close()
        except Exception:
            pass
    if not data:
        raise _fetch_failed("上游图片内容为空")
    return data, declared


# ---------------------------------------------------------------------------
# Type sniffing / size guard
# ---------------------------------------------------------------------------


def sniff_image_type(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return ""


def inspect_image_bytes(
    data: bytes,
    declared_mime: object = None,
    *,
    max_pixels: int = MAX_IMAGE_PIXELS,
) -> tuple[str, int, int]:
    """Validate magic + decodable image; return ``(canonical_mime, width, height)``."""
    if not data:
        raise _fetch_failed("上游返回了空的图片数据")
    declared = _normalize_declared_type(declared_mime)
    if not _declared_type_allowed(declared):
        raise _unsupported_type()
    sniffed = sniff_image_type(data)
    if not sniffed:
        raise _unsupported_type()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as image:
                width, height = image.size
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise _too_large() from None
    except Exception:
        raise _unsupported_type() from None
    try:
        width = int(width)
        height = int(height)
    except (TypeError, ValueError):
        raise _unsupported_type() from None
    if width <= 0 or height <= 0:
        raise _unsupported_type()
    if width * height > max_pixels:
        raise _too_large()
    return sniffed, width, height


# ---------------------------------------------------------------------------
# Source decoding (data URI / raw base64)
# ---------------------------------------------------------------------------


def decode_data_uri(value: object, *, max_bytes: int = MAX_MEDIA_BYTES) -> tuple[bytes, str]:
    text = _clean(value)
    if not text[:5].lower() == "data:":
        raise _fetch_failed("上游返回的 data URI 格式无效")
    header, separator, payload = text[5:].partition(",")
    if not separator:
        raise _fetch_failed("上游返回的 data URI 格式无效")
    tokens = header.split(";")
    declared = _normalize_declared_type(tokens[0]) if tokens else ""
    if not _declared_type_allowed(declared):
        raise _unsupported_type()
    is_base64 = any(token.strip().lower() == "base64" for token in tokens[1:])
    if is_base64:
        compact = "".join(urllib.parse.unquote(payload).split())
        if len(compact) > ((max_bytes + 2) // 3) * 4 + 4:
            raise _too_large()
        compact += "=" * (-len(compact) % 4)
        try:
            data = base64.b64decode(compact, validate=True)
        except (binascii.Error, ValueError):
            raise _fetch_failed("上游返回的 base64 图片数据无效") from None
    else:
        data = urllib.parse.unquote_to_bytes(payload)
    if len(data) > max_bytes:
        raise _too_large()
    if not data:
        raise _fetch_failed("上游图片内容为空")
    return data, declared


def decode_base64_image(
    value: object,
    *,
    declared_mime: object = None,
    max_bytes: int = MAX_MEDIA_BYTES,
) -> tuple[bytes, str]:
    compact = "".join(_clean(value).split())
    declared = _normalize_declared_type(declared_mime)
    if not _declared_type_allowed(declared):
        raise _unsupported_type()
    if len(compact) > ((max_bytes + 2) // 3) * 4 + 4:
        raise _too_large()
    compact += "=" * (-len(compact) % 4)
    try:
        data = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError):
        raise _fetch_failed("上游返回的 base64 图片数据无效") from None
    if len(data) > max_bytes:
        raise _too_large()
    if not data:
        raise _fetch_failed("上游图片内容为空")
    return data, declared


# ---------------------------------------------------------------------------
# Response normalization used by the OpenAI-compatible image adapter
# ---------------------------------------------------------------------------


def _upstream_metadata(url: str) -> tuple[str, str, str, str]:
    """Audit-safe identity of an upstream URL.

    Returns host, origin, full-URL hash and the URL with query / fragment
    stripped.  Signed query parameters are deliberate secrets and never kept.
    """
    try:
        parts = urllib.parse.urlsplit(url)
        host = (parts.hostname or "").lower()
        origin = f"{parts.scheme.lower()}://{parts.netloc}"
        redacted = urllib.parse.urlunsplit(
            (parts.scheme.lower(), parts.netloc, parts.path or "/", "", "")
        )
    except ValueError:
        host = ""
        origin = ""
        redacted = ""
    digest = hashlib.sha256(url.encode("utf-8", "replace")).hexdigest()
    return host, origin, digest, redacted


def _prepare_item(item: dict[str, Any], *, deadline: float) -> dict[str, Any]:
    b64 = _clean(item.get("b64_json") or item.get("b64"))
    url = _clean(item.get("url"))
    declared = item.get("mime_type")
    source_kind = ""
    host = ""
    origin = ""
    url_hash = ""
    upstream_url = ""
    if b64:
        if b64[:5].lower() == "data:":
            data, declared = decode_data_uri(b64, max_bytes=MAX_MEDIA_BYTES)
            source_kind = "data_uri"
        else:
            data, declared = decode_base64_image(
                b64, declared_mime=declared, max_bytes=MAX_MEDIA_BYTES
            )
            source_kind = "base64"
    elif url[:5].lower() == "data:":
        data, declared = decode_data_uri(url, max_bytes=MAX_MEDIA_BYTES)
        source_kind = "data_uri"
    elif url:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise _timeout_error()
        data, declared = fetch_remote_image(
            url, timeout=remaining, max_bytes=MAX_MEDIA_BYTES
        )
        source_kind = "url"
        host, origin, url_hash, upstream_url = _upstream_metadata(url)
    else:
        raise _fetch_failed("上游返回的图片结果缺少可用地址")
    content_type, width, height = inspect_image_bytes(data, declared)
    return {
        "data": data,
        "source_kind": source_kind,
        "content_type": content_type,
        "declared_content_type": _normalize_declared_type(declared),
        "width": width,
        "height": height,
        "upstream_host": host,
        "upstream_origin": origin,
        "upstream_url_sha256": url_hash,
        "upstream_url": upstream_url,
    }


def _persist_media_audit(records: list[dict[str, Any]]) -> None:
    """Append audit records best-effort; failures must not fail the response."""
    if not records:
        return
    try:
        path = Path(_MEDIA_AUDIT_FILE)
        with _AUDIT_LOCK:
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                if path.is_file() and path.stat().st_size > _AUDIT_ROTATE_BYTES:
                    os.replace(path, path.with_name(path.name + ".1"))
            except OSError:
                pass
            with path.open("a", encoding="utf-8") as handle:
                for record in records:
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception as exc:  # noqa: BLE001 - audit is observability only
        try:
            logger.warning({
                "event": "creative_media_audit_write_failed",
                "error_type": type(exc).__name__,
            })
        except Exception:
            pass


def _store_prepared_item(prepared_item: dict[str, Any], *, base_url: str | None) -> dict[str, Any]:
    """Save already-validated bytes through the public storage service."""
    data = prepared_item["data"]
    try:
        stored = image_storage_service.save(data, base_url)
    except CreativeMediaError:
        raise
    except Exception:
        raise CreativeMediaError(
            502, "upstream_media_store_failed", "图片本地保存失败，请稍后重试"
        ) from None
    local_url = _clean(getattr(stored, "url", ""))
    rel = _clean(getattr(stored, "rel", ""))
    storage = _clean(getattr(stored, "storage", ""))
    if not local_url:
        raise CreativeMediaError(
            502, "upstream_media_store_failed", "图片本地保存失败，请稍后重试"
        )
    return {
        "url": local_url,
        "rel": rel,
        "storage": storage,
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "width": prepared_item["width"],
        "height": prepared_item["height"],
        "content_type": prepared_item["content_type"],
        "declared_content_type": prepared_item["declared_content_type"],
        "source_kind": prepared_item["source_kind"],
        "upstream_host": prepared_item["upstream_host"],
        "upstream_origin": prepared_item["upstream_origin"],
        "upstream_url_sha256": prepared_item["upstream_url_sha256"],
        "upstream_url": prepared_item["upstream_url"],
    }


def _audit_record(record: dict[str, Any], *, call_id: str) -> dict[str, Any]:
    return {
        "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "call_id": str(call_id or ""),
        "protocol": "openai",
        "source_protocol": "openai",
        "source_kind": record["source_kind"],
        "upstream_host": record["upstream_host"],
        "upstream_origin": record["upstream_origin"],
        "upstream_url_sha256": record["upstream_url_sha256"],
        "upstream_url": record["upstream_url"],
        "declared_content_type": record["declared_content_type"],
        "content_type": record["content_type"],
        "width": record["width"],
        "height": record["height"],
        "bytes": record["bytes"],
        "sha256": record["sha256"],
        "local_rel": record["rel"],
        "local_url": record["url"],
        "storage": record["storage"],
    }


def localize_image_source(
    source: object = None,
    *,
    b64_json: object = None,
    mime_type: object = None,
    base_url: str | None = None,
    timeout: float = FETCH_TIMEOUT_SECONDS,
    call_id: str = "",
) -> dict[str, Any]:
    """Localize one upstream URL / data URI / base64 image.

    Returns ``{"url", "rel", "storage", "bytes", "sha256", "width", "height",
    "content_type", ...}`` where ``url`` is the local image-store link (with
    the default ``mode=local`` this is ``{base_url}/images/{rel}``).
    """
    item: dict[str, Any] = {}
    if _clean(source):
        item["url"] = source
    if _clean(b64_json):
        item["b64_json"] = b64_json
    if _clean(mime_type):
        item["mime_type"] = mime_type
    if not item:
        raise _fetch_failed("上游返回的图片结果缺少可用地址")
    try:
        budget = float(timeout)
    except (TypeError, ValueError):
        budget = 0.0
    if budget <= 0:
        raise _timeout_error()
    prepared = _prepare_item(item, deadline=time.monotonic() + budget)
    record = _store_prepared_item(prepared, base_url=base_url)
    _persist_media_audit([_audit_record(record, call_id=call_id)])
    return record


def normalize_generated_media(
    result: object,
    *,
    protocol: str = "openai",
    base_url: str | None = None,
    call_id: str = "",
    timeout: float = FETCH_TIMEOUT_SECONDS,
) -> object:
    """Download/validate every image in a response and rewrite ``data[].url``.

    Only ``protocol == "openai"`` is handled.  All images are fetched and
    validated before the first asset is stored, so one bad image aborts the
    whole call with a structured error instead of leaving a partial 200 or an
    upstream link behind.  ``b64_json`` is kept for compatibility after the
    image has been written locally.
    """
    if str(protocol or "").strip().lower() != "openai" or not isinstance(result, dict):
        return result
    if isinstance(result.get("_creative_media_audit"), list):
        return result  # already localized
    items = result.get("data")
    if not isinstance(items, list) or not items:
        return result
    try:
        budget = float(timeout)
    except (TypeError, ValueError):
        budget = 0.0
    if budget <= 0:
        raise _timeout_error()
    deadline = time.monotonic() + budget

    prepared: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for raw in items:
        if not isinstance(raw, dict):
            raise _fetch_failed("上游返回的图片结果格式无效")
        prepared.append((raw, _prepare_item(raw, deadline=deadline)))

    audit_records: list[dict[str, Any]] = []
    for raw, prepared_item in prepared:
        record = _store_prepared_item(prepared_item, base_url=base_url)
        raw["url"] = record["url"]
        raw["width"] = record["width"]
        raw["height"] = record["height"]
        raw["content_type"] = record["content_type"]
        audit_records.append(_audit_record(record, call_id=call_id))

    result["_creative_media_audit"] = audit_records
    _persist_media_audit(audit_records)
    return result


__all__ = [
    "CreativeMediaError",
    "FETCH_TIMEOUT_SECONDS",
    "MAX_MEDIA_BYTES",
    "decode_base64_image",
    "decode_data_uri",
    "fetch_remote_image",
    "inspect_image_bytes",
    "localize_image_source",
    "normalize_generated_media",
    "sniff_image_type",
    "validate_remote_url",
]
