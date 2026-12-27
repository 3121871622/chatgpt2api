"""OpenAI-compatible creative adapter (P1, minimal usable version).

The channel record (protocol=openai) provides the base URL and API key.  The
adapter only speaks the standard OpenAI HTTP shapes:

* ``chat.complete``     -> ``POST {root}/v1/chat/completions`` (JSON)
* ``image.generate``    -> ``POST {root}/v1/images/generations`` (JSON)
* ``image.edit``        -> ``POST {root}/v1/images/edits`` (multipart)

Base URLs may end with ``/``, already include ``/v1`` or point at a complete
OpenAI endpoint path; all are normalized to the same API root.  Credentials
stay in the server process and must never appear in logs, response bodies or
exception text.  Non-2xx responses, timeouts and malformed JSON are surfaced
as structured ``HTTPException`` errors for ``LoggedCall`` to record and for
the portal to display.
"""
from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from fastapi import HTTPException

from services.creative_media_localizer import normalize_generated_media

_MAX_RESPONSE_BYTES = 64 * 1024 * 1024  # b64 images can be several MB each
_USER_AGENT = "QingMeng-Creative/2.8.21"


class CreativeUpstreamError(HTTPException):
    """Structured upstream failure for portal-facing creative endpoints."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        upstream_status: int | None = None,
    ) -> None:
        detail: dict[str, Any] = {"error": message, "code": code}
        if upstream_status is not None:
            detail["upstream_status"] = int(upstream_status)
        super().__init__(status_code=status_code, detail=detail)


def _clean(value: object) -> str:
    return str(value or "").strip()


def _api_root(base_url: object) -> str:
    """Normalize a channel base URL to the root that gets ``/v1/...`` appended.

    Accepts trailing slashes, an existing ``/v1`` suffix and complete endpoint
    paths pasted by an admin.  The returned value is an origin + optional
    path prefix without a trailing slash.
    """
    text = _clean(base_url).rstrip("/")
    if not text:
        return ""
    for suffix in (
        "/v1/chat/completions",
        "/v1/images/generations",
        "/v1/images/edits",
        "/v1/models",
    ):
        if text.endswith(suffix):
            text = text[: -len(suffix)].rstrip("/")
            break
    if text.endswith("/v1"):
        text = text[:-3].rstrip("/")
    return text


def openai_endpoint_url(base_url: object, path: str) -> str:
    """Build an OpenAI-compatible endpoint URL from a channel base URL.

    ``path`` is relative to ``/v1`` (for example ``/chat/completions``).
    """
    root = _api_root(base_url)
    if not root:
        return ""
    normalized_path = "/" + str(path or "").lstrip("/")
    return f"{root}/v1{normalized_path}"


def _valid_base_url(base_url: object) -> bool:
    root = _api_root(base_url)
    if not root:
        return False
    parsed = urlsplit(root)
    return parsed.scheme in {"http", "https"} and bool(parsed.hostname)


def _clean_filename(filename: object) -> str:
    name = _clean(filename) or "image.png"
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = name.replace('"', "").replace("\r", "").replace("\n", "")
    return name[:200] or "image.png"


def _mime_type(mime: object) -> str:
    value = _clean(mime)
    if "/" in value and " " not in value:
        return value
    return "image/png"


def _multipart(
    fields: list[tuple[str, str]],
    files: list[tuple[str, bytes, str, str]],
) -> tuple[bytes, str]:
    """Build a small RFC 7578 multipart body without extra dependencies."""
    boundary = "----QingMengCreative" + uuid.uuid4().hex
    chunks: list[bytes] = []
    for name, value in fields:
        chunks.append(
            (
                f'--{boundary}\r\n'
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                f"{value}\r\n"
            ).encode("utf-8")
        )
    for field, filename, mime, data in files:
        chunks.append(
            (
                f'--{boundary}\r\n'
                f'Content-Disposition: form-data; name="{field}"; filename="{_clean_filename(filename)}"\r\n'
                f"Content-Type: {_mime_type(mime)}\r\n\r\n"
            ).encode("utf-8")
        )
        chunks.append(bytes(data))
        chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode("ascii"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def _collect_image_files(value: object) -> list[tuple[bytes, str, str]]:
    """Accept a single ImageInput tuple or a list of them from the endpoints."""
    if value is None:
        return []
    items = value if isinstance(value, (list, tuple)) else [value]
    # A single ImageInput is a 3-tuple (bytes, filename, mime).  Do not
    # confuse it with a list of images.
    if isinstance(value, tuple) and len(value) == 3 and isinstance(value[0], (bytes, bytearray)):
        items = [value]
    files: list[tuple[bytes, str, str]] = []
    for item in items:
        if isinstance(item, (bytes, bytearray)):
            files.append((bytes(item), "image.png", "image/png"))
            continue
        if isinstance(item, tuple) and len(item) >= 3 and isinstance(item[0], (bytes, bytearray)):
            files.append((bytes(item[0]), _clean(item[1]) or "image.png", _clean(item[2]) or "image/png"))
    return files


def _json_error_body(payload: object) -> dict[str, Any]:
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, str) and error.strip():
            return {"error": error.strip()[:500], "type": "upstream_error"}
        if isinstance(error, dict):
            message = _clean(error.get("message") or error.get("detail") or "upstream error")
            return {
                "error": message[:500],
                "type": _clean(error.get("type") or "upstream_error"),
                "code": _clean(error.get("code")),
            }
    return {}


def _raise_http_error(status: int) -> None:
    if status in (401, 403):
        raise CreativeUpstreamError(
            502, "upstream_auth_error", "上游渠道鉴权失败，请管理员检查渠道配置", upstream_status=status
        )
    if status == 429:
        raise CreativeUpstreamError(
            503, "upstream_rate_limited", "上游服务繁忙，请稍后重试", upstream_status=status
        )
    if status >= 500:
        raise CreativeUpstreamError(
            502, "upstream_error", "上游服务暂时不可用，请稍后重试", upstream_status=status
        )
    raise CreativeUpstreamError(
        502, "upstream_error", "上游服务拒绝了该请求，请稍后重试", upstream_status=status
    )


def _raise_transport_error(exc: BaseException) -> None:
    if isinstance(exc, (TimeoutError, socket.timeout)):
        raise CreativeUpstreamError(504, "upstream_timeout", "上游服务响应超时，请稍后重试") from None
    if isinstance(exc, urllib.error.URLError):
        reason = getattr(exc, "reason", None)
        if isinstance(reason, (TimeoutError, socket.timeout)) or "timed out" in str(reason).lower():
            raise CreativeUpstreamError(504, "upstream_timeout", "上游服务响应超时，请稍后重试") from None
    raise CreativeUpstreamError(502, "upstream_error", "无法连接上游服务，请稍后重试") from None


def _decode_json(raw: bytes) -> object:
    try:
        return json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        raise CreativeUpstreamError(502, "upstream_error", "上游返回了无法解析的响应") from None


def _normalized_image_response(
    data: object,
    *,
    model: str,
    base_url: str | None = None,
    call_id: str = "",
) -> dict[str, Any]:
    raw_items: object
    if isinstance(data, list):
        raw_items = data
    elif isinstance(data, dict):
        raw_items = data.get("data")
        if raw_items is None:
            raw_items = data.get("images")
    else:
        raw_items = None
    if not isinstance(raw_items, list):
        raise CreativeUpstreamError(502, "upstream_error", "上游返回的图片结果格式无效")

    items: list[dict[str, Any]] = []
    for raw in raw_items:
        if isinstance(raw, str):
            raw = {"url": raw}
        if not isinstance(raw, dict):
            continue
        item = dict(raw)
        url = _clean(item.get("url"))
        b64 = _clean(item.get("b64_json") or item.get("b64"))
        if not url and b64:
            if b64.startswith("data:"):
                url = b64
            else:
                mime = _clean(item.get("mime_type")) or "image/png"
                url = f"data:{mime};base64,{b64}"
        if url:
            item["url"] = url
        if b64 and not item.get("b64_json"):
            item["b64_json"] = b64
        if not url and not b64:
            continue
        item["model"] = model
        items.append(item)
    if not items:
        raise CreativeUpstreamError(502, "upstream_error", "上游没有返回可用图片")

    result: dict[str, Any] = {
        "created": int(data.get("created") or time.time()) if isinstance(data, dict) else int(time.time()),
        "data": items,
    }
    if isinstance(data, dict) and isinstance(data.get("usage"), dict):
        result["usage"] = data["usage"]
    # Third-party channels hand back short-lived CDN links (or inline base64).
    # Both are written to the local image store here so the portal never
    # returns an upstream URL; failures raise a structured 502/504 instead.
    return normalize_generated_media(
        result,
        protocol="openai",
        base_url=base_url,
        call_id=call_id,
    )


def _normalized_chat_response(data: object) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise CreativeUpstreamError(502, "upstream_error", "上游返回的对话结果格式无效")
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise CreativeUpstreamError(502, "upstream_error", "上游没有返回对话结果")
    return data


class OpenAICompatAdapter:
    protocol = "openai"
    operations = frozenset({"chat.complete", "image.generate", "image.edit"})

    def is_ready(self, channel: dict[str, Any] | None) -> bool:
        """Whether this channel record has enough to make an HTTP call."""
        if not isinstance(channel, dict):
            return False
        if channel.get("enabled") is False:
            return False
        if not channel.get("api_key_configured"):
            return False
        return _valid_base_url(channel.get("base_url"))

    def handler_for(
        self, operation: str, *, channel: dict[str, Any] | None = None
    ) -> Callable[[dict[str, Any]], Any]:
        if operation not in self.operations:
            raise ValueError(f"openai adapter does not support operation: {operation}")
        if not isinstance(channel, dict):
            raise CreativeUpstreamError(409, "model_not_available", "该模型暂无可用渠道")
        config = {
            "base_url": _clean(channel.get("base_url")),
            "api_key": _clean(channel.get("api_key")),
            "timeout": _timeout_seconds(channel.get("timeout_seconds")),
            "channel_id": channel.get("id"),
            "channel_name": _clean(channel.get("name")),
        }
        if not config["api_key"] or not _valid_base_url(config["base_url"]):
            raise CreativeUpstreamError(409, "model_not_available", "该模型渠道尚未配置完成")
        return lambda payload: self._invoke(operation, payload, config)

    # -- request building -------------------------------------------------
    @staticmethod
    def _image_generation_body(payload: dict[str, Any], model: str) -> dict[str, Any]:
        allowed = (
            "prompt", "n", "size", "quality", "response_format", "output_format",
            "output_compression", "background", "style", "seed", "user",
        )
        body = {key: payload[key] for key in allowed if key in payload and payload[key] is not None}
        body["model"] = model
        return body

    @staticmethod
    def _chat_body(payload: dict[str, Any], model: str) -> dict[str, Any]:
        allowed = (
            "messages", "temperature", "top_p", "n", "stream", "stop", "max_tokens",
            "max_completion_tokens", "presence_penalty", "frequency_penalty",
            "response_format", "tools", "tool_choice", "parallel_tool_calls", "user", "seed",
        )
        body = {key: payload[key] for key in allowed if key in payload and payload[key] is not None}
        body["model"] = model
        body.setdefault("stream", False)
        return body

    # -- invocation -------------------------------------------------------
    def _invoke(self, operation: str, payload: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
        model = _clean(payload.get("model"))
        if not model:
            raise CreativeUpstreamError(400, "payload_invalid", "模型参数不能为空")
        timeout = max(1, min(int(config.get("timeout") or 120), 3600))
        auth = _clean(config.get("api_key"))
        headers = {
            "Accept": "application/json",
            "User-Agent": _USER_AGENT,
            "Authorization": "Bearer " + auth,
        }

        if operation == "image.generate":
            body = self._image_generation_body(payload, model)
            url = openai_endpoint_url(config["base_url"], "/images/generations")
            raw = self._request(url, body, headers, timeout)
            data = _decode_json(raw)
            return _normalized_image_response(
                data,
                model=model,
                base_url=_clean(payload.get("base_url")),
                call_id=_clean(payload.get("_call_id")),
            )

        if operation == "chat.complete":
            body = self._chat_body(payload, model)
            url = openai_endpoint_url(config["base_url"], "/chat/completions")
            raw = self._request(url, body, headers, timeout)
            data = _decode_json(raw)
            return _normalized_chat_response(data)

        if operation == "image.edit":
            fields: list[tuple[str, str]] = [
                ("model", model),
                ("prompt", _clean(payload.get("prompt"))),
            ]
            for key in ("n", "size", "quality", "response_format", "output_format", "output_compression"):
                value = payload.get(key)
                if value is not None and value != "":
                    fields.append((key, str(value)))
            images = _collect_image_files(payload.get("images") or payload.get("image"))
            if not images:
                raise CreativeUpstreamError(400, "payload_invalid", "缺少参考图片")
            files: list[tuple[str, bytes, str, str]] = [
                ("image", filename, mime, data) for data, filename, mime in images
            ]
            masks = _collect_image_files(payload.get("mask"))
            files.extend(("mask", filename, mime, data) for data, filename, mime in masks)
            raw_body, content_type = _multipart(fields, files)
            url = openai_endpoint_url(config["base_url"], "/images/edits")
            raw = self._request(
                url, None, {**headers, "Content-Type": content_type}, timeout, body=raw_body
            )
            data = _decode_json(raw)
            return _normalized_image_response(
                data,
                model=model,
                base_url=_clean(payload.get("base_url")),
                call_id=_clean(payload.get("_call_id")),
            )

        raise CreativeUpstreamError(422, "operation_not_supported", "该模型不支持此操作")

    @staticmethod
    def _request(
        url: str,
        json_body: dict[str, Any] | None,
        headers: dict[str, str],
        timeout: int,
        *,
        body: bytes | None = None,
    ) -> bytes:
        if not url:
            raise CreativeUpstreamError(409, "model_not_available", "该模型渠道尚未配置完成")
        request_headers = dict(headers)
        if body is None:
            body = json.dumps(json_body or {}, ensure_ascii=False).encode("utf-8")
            request_headers.setdefault("Content-Type", "application/json")
        try:
            request = urllib.request.Request(url, data=body, headers=request_headers, method="POST")
            with urllib.request.urlopen(request, timeout=timeout) as response:
                status = getattr(response, "status", None)
                if status is None:
                    getcode = getattr(response, "getcode", None)
                    status = getcode() if callable(getcode) else None
                if isinstance(status, int) and status and not 200 <= status < 300:
                    _raise_http_error(status)
                raw = response.read(_MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as exc:
            status = int(getattr(exc, "code", 0) or 0)
            try:
                exc.close()
            except Exception:
                pass
            _raise_http_error(status)
            raise AssertionError("unreachable")  # pragma: no cover
        except (urllib.error.URLError, TimeoutError, socket.timeout) as exc:
            _raise_transport_error(exc)
            raise AssertionError("unreachable")  # pragma: no cover
        except Exception:
            raise CreativeUpstreamError(502, "upstream_error", "无法连接上游服务，请稍后重试") from None
        if len(raw) > _MAX_RESPONSE_BYTES:
            raise CreativeUpstreamError(502, "upstream_error", "上游响应体过大，无法处理")
        return raw


def _timeout_seconds(value: object) -> int:
    try:
        return max(1, min(int(value or 120), 3600))
    except (TypeError, ValueError):
        return 120
