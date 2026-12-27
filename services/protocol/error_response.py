from __future__ import annotations

from typing import Any

from fastapi.responses import JSONResponse


_UPSTREAM_UNAVAILABLE_MESSAGE = "上游服务暂时不可用，请稍后重试"

# Internal failure code -> (public message, OpenAI error type, public short code).
# The message is deliberately fixed text: upstream bodies (UpstreamHTTPError
# embeds up to 500 characters of the response) must never reach a /v1 caller.
_PUBLIC_PROTOCOL_ERRORS: dict[str, tuple[str, str, str]] = {
    "upstream_connection_timeout": ("上游响应超时，请稍后重试", "server_error", "upstream_timeout"),
    "image_poll_timeout": ("上游响应超时，请稍后重试", "server_error", "upstream_timeout"),
    "image_stream_timeout": ("上游响应超时，请稍后重试", "server_error", "upstream_timeout"),
    "upstream_rate_limited": ("上游请求过于频繁，请稍后重试", "rate_limit_error", "upstream_rate_limited"),
    "file_upload_throttled": ("上游请求过于频繁，请稍后重试", "rate_limit_error", "upstream_rate_limited"),
    "upstream_connection_failed": ("无法连接上游服务，请稍后重试", "server_error", "upstream_unreachable"),
    "upstream_unavailable": (_UPSTREAM_UNAVAILABLE_MESSAGE, "server_error", "upstream_error"),
    "upstream_error": (_UPSTREAM_UNAVAILABLE_MESSAGE, "server_error", "upstream_error"),
    "internal_error": ("服务器内部错误，请稍后重试", "server_error", "internal_error"),
    "no_available_account": ("当前没有可用账号，请稍后重试", "server_error", "no_available_account"),
    "image_payload_too_large": (
        "请求体超过上游限制：请减少历史条数、工具结果长度或图片体积后重试",
        "invalid_request_error",
        "request_too_large",
    ),
}
_PUBLIC_PROTOCOL_DEFAULT = (_UPSTREAM_UNAVAILABLE_MESSAGE, "server_error", "upstream_error")


def protocol_public_error_fields(exc: BaseException) -> tuple[str, str, str]:
    """Return a client-safe ``(message, error_type, code)`` for a non-image failure.

    Uses the existing failure taxonomy only for its internal code; the original
    exception text stays in the call record / debug log (S-10).
    """
    code = ""
    try:
        from services.image_failure import classify_image_exception

        failure = classify_image_exception(exc)
        code = str(getattr(failure, "code", "") or "")
    except Exception:
        code = ""
    return _PUBLIC_PROTOCOL_ERRORS.get(code, _PUBLIC_PROTOCOL_DEFAULT)


def protocol_public_error_detail(exc: BaseException) -> dict[str, Any]:
    """The ``{"error": {...}}`` detail shape accepted by both error builders."""
    message, error_type, code = protocol_public_error_fields(exc)
    return {
        "error": {
            "message": message,
            "type": error_type,
            "code": code,
        }
    }


def _message_from_value(value: object) -> str:
    if isinstance(value, str):
        return value
    if not isinstance(value, dict):
        return ""
    message = value.get("message")
    if isinstance(message, str) and message:
        return message
    return _message_from_value(value.get("error"))


_CONNECT_TIMEOUT_HINT = (
    "（上游连接超时：优先检查该账号是否走了可用代理；"
    "若容器内 chatgpt.com 被解析到不可用的 IPv6，请改用代理出口）"
)


def _with_connect_hint(message: str) -> str:
    if not message:
        return message
    lowered = message.lower()
    if "代理" in message:
        return message
    if (
        "curl: (28)" in lowered
        or "connection timed out" in lowered
        or "failed to perform" in lowered
        or "connection refused" in lowered
    ):
        return f"{message}{_CONNECT_TIMEOUT_HINT}"
    return message


def error_message_from_detail(detail: object) -> str:
    return _with_connect_hint(_raw_error_message_from_detail(detail))


def _raw_error_message_from_detail(detail: object) -> str:
    if isinstance(detail, list):
        messages = []
        for item in detail:
            if not isinstance(item, dict):
                continue
            location = ".".join(str(part) for part in item.get("loc", []) if part != "body")
            message = str(item.get("msg") or "").strip()
            if location and message:
                messages.append(f"{location}: {message}")
            elif message:
                messages.append(message)
        return "; ".join(messages)
    if isinstance(detail, dict):
        message = _message_from_value(detail.get("error")) or _message_from_value(detail)
        if message:
            return message
    return str(detail or "").strip()


def _default_error_type(status_code: int) -> str:
    if status_code == 401:
        return "authentication_error"
    if status_code == 403:
        return "permission_error"
    if status_code == 429:
        return "rate_limit_error"
    if 400 <= status_code < 500:
        return "invalid_request_error"
    return "server_error"


def _default_error_code(status_code: int) -> str:
    if status_code == 401:
        return "invalid_api_key"
    if status_code == 403:
        return "permission_denied"
    if status_code == 429:
        return "rate_limit_exceeded"
    if 400 <= status_code < 500:
        return "bad_request"
    return "upstream_error"


def openai_error_payload(
    detail: object,
    status_code: int,
    *,
    error_type: str | None = None,
    code: object | None = None,
    param: object | None = None,
) -> dict[str, Any]:
    error_detail = detail.get("error") if isinstance(detail, dict) else None
    if isinstance(error_detail, dict):
        return {
            "error": {
                "message": error_message_from_detail(error_detail) or "request failed",
                "type": str(error_detail.get("type") or error_type or _default_error_type(status_code)),
                "param": error_detail.get("param", param),
                "code": error_detail.get("code", code if code is not None else _default_error_code(status_code)),
            }
        }
    return {
        "error": {
            "message": error_message_from_detail(detail) or "request failed",
            "type": error_type or _default_error_type(status_code),
            "param": param,
            "code": code if code is not None else _default_error_code(status_code),
        }
    }


def openai_error_response(
    detail: object,
    status_code: int,
    *,
    headers: dict[str, str] | None = None,
    error_type: str | None = None,
    code: object | None = None,
    param: object | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=openai_error_payload(detail, status_code, error_type=error_type, code=code, param=param),
        headers=headers,
    )


def anthropic_error_response(
    detail: object,
    status_code: int,
    *,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    error_type = "api_error" if status_code >= 500 else _default_error_type(status_code)
    return JSONResponse(
        status_code=status_code,
        content={
            "type": "error",
            "error": {
                "type": error_type,
                "message": error_message_from_detail(detail) or "request failed",
            },
        },
        headers=headers,
    )
