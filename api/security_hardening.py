"""Phase3-H application-level hardening middleware.

Two small pure-ASGI middlewares:

* ``RequestBodyLimitMiddleware`` — reject oversized JSON bodies on the public
  login/registration and JSON creative endpoints *before* FastAPI loads them
  into memory.  Multipart uploads are deliberately exempt (their per-file /
  total limits are enforced by ``api.image_inputs`` and the legacy upload
  guard); image-edit JSON endpoints are exempt too because they legitimately
  carry 50 MB ``data:`` URLs.
* ``SecurityHeadersMiddleware`` — conservative headers for every response.
  A CSP is sent as ``Content-Security-Policy-Report-Only`` by default (it
  cannot break the SPA's inline theme script); operators can switch to
  enforcement with ``QINGMENG_CSP_MODE=enforce`` once the report-only traffic
  is clean.

Environment knobs (all optional, safe defaults):

* ``QINGMENG_SMALL_JSON_BODY_LIMIT_BYTES`` — default 2 MiB.
* ``QINGMENG_CSP_MODE`` — ``report-only`` (default) | ``enforce`` | ``off``.
* ``QINGMENG_ENABLE_API_DOCS`` — ``1`` re-enables /docs, /redoc and
  /openapi.json (off by default; /api/api-docs is unaffected).
"""

from __future__ import annotations

import json
import os
from typing import Any, Awaitable, Callable, MutableMapping

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[], Awaitable[None]]

_SMALL_JSON_LIMIT_ENV = "QINGMENG_SMALL_JSON_BODY_LIMIT_BYTES"
_DEFAULT_SMALL_JSON_LIMIT = 2 * 1024 * 1024
_CSP_MODE_ENV = "QINGMENG_CSP_MODE"
_DOCS_ENV = "QINGMENG_ENABLE_API_DOCS"
_TRUTHY = frozenset({"1", "true", "yes", "on"})

# The JSON endpoints that unauthenticated or low-privilege callers can use and
# that never carry image data.  /api/user/workshop/edit and /api/image-tasks/
# edits are intentionally absent: their JSON form accepts data: URLs.
_SMALL_JSON_EXACT = frozenset({
    "/auth/login",
    "/auth/password/reset",
    "/api/system/admin-path/recover",
    "/api/user/profile",
    "/api/user/workshop/assistant",
    "/api/user/workshop/generate",
})
_SMALL_JSON_PREFIXES = (
    "/api/user/auth/",
    "/api/user/profile/",
    "/api/user/keys",
    "/api/user/security/",
    "/api/user/creative/",
)

_REQUEST_TOO_LARGE_MESSAGE = (
    "请求体过大：普通 JSON 请求最多 2MB。请缩小请求内容后重试；图片请用 multipart 上传。"
)

_SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"SAMEORIGIN"),
    (b"referrer-policy", b"strict-origin-when-cross-origin"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
)

# Reports violations without changing behaviour.  The policy is intentionally
# liberal enough for the current SPA: Vue/Vite use inline styles, the user
# shell has one inline theme script, images may come from arbitrary https
# origins, and VITE_API_URL can point at another origin.  Tighten only after a
# report-only observation window.
_CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob: https: http:; "
    "font-src 'self' data: https:; "
    "connect-src 'self' https: http: ws: wss:; "
    "media-src 'self' blob: https: http:; "
    "frame-src 'self' https: http:; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'self'"
)


def small_json_body_limit() -> int:
    raw = str(os.environ.get(_SMALL_JSON_LIMIT_ENV) or "").strip()
    if not raw:
        return _DEFAULT_SMALL_JSON_LIMIT
    try:
        value = int(raw)
    except ValueError:
        return _DEFAULT_SMALL_JSON_LIMIT
    return value if value > 0 else _DEFAULT_SMALL_JSON_LIMIT


def csp_mode() -> str:
    raw = str(os.environ.get(_CSP_MODE_ENV) or "").strip().lower().replace("_", "-")
    if raw in {"off", "none", "disabled", "0", "false"}:
        return "off"
    if raw in {"enforce", "on", "1", "true"}:
        return "enforce"
    return "report-only"


def default_api_docs_enabled() -> bool:
    raw = str(os.environ.get(_DOCS_ENV) or "").strip().lower()
    return raw in _TRUTHY


def _is_small_json_path(path: str) -> bool:
    if path in _SMALL_JSON_EXACT:
        return True
    return path.startswith(_SMALL_JSON_PREFIXES)


def _content_type(scope: Scope) -> str:
    for key, value in scope.get("headers") or []:
        if key.lower() == b"content-type":
            return value.decode("latin-1", "ignore").split(";", 1)[0].strip().lower()
    return ""


def _declared_length(scope: Scope) -> int | None:
    for key, value in scope.get("headers") or []:
        if key.lower() == b"content-length":
            try:
                return int(value.decode("ascii", "ignore").strip())
            except ValueError:
                return None
    return None


async def _send_payload_too_large(send: Send) -> None:
    body = json.dumps(
        {
            "detail": {
                "error": _REQUEST_TOO_LARGE_MESSAGE,
                "code": "request_too_large",
            }
        },
        ensure_ascii=False,
    ).encode("utf-8")
    await send({
        "type": "http.response.start",
        "status": 413,
        "headers": [
            (b"content-type", b"application/json; charset=utf-8"),
            (b"content-length", str(len(body)).encode("ascii")),
            (b"connection", b"close"),
        ],
    })
    await send({"type": "http.response.body", "body": body, "more_body": False})


class RequestBodyLimitMiddleware:
    """Bound small JSON request bodies, including chunked/lying Content-Length.

    The body is read up to ``limit`` bytes and then replayed to the downstream
    app, so a missing/forged Content-Length cannot bypass the cap.  Only the
    paths above are touched; multipart and every other endpoint pass through
    untouched.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        method = str(scope.get("method") or "").upper()
        if method in {"GET", "HEAD", "OPTIONS", "TRACE"}:
            await self.app(scope, receive, send)
            return
        path = str(scope.get("path") or "")
        if not _is_small_json_path(path):
            await self.app(scope, receive, send)
            return
        if _content_type(scope) == "multipart/form-data":
            # Multipart uploads have their own route-level limits.
            await self.app(scope, receive, send)
            return
        limit = small_json_body_limit()
        declared = _declared_length(scope)
        if declared is not None and declared > limit:
            await _send_payload_too_large(send)
            return
        body = bytearray()
        while True:
            message = await receive()
            message_type = message.get("type")
            if message_type == "http.disconnect":
                return
            if message_type != "http.request":
                continue
            chunk = message.get("body") or b""
            body.extend(chunk)
            if len(body) > limit:
                await _send_payload_too_large(send)
                return
            if not message.get("more_body"):
                break
        buffered = bytes(body)
        replayed = False

        async def replay_receive() -> Message:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": buffered, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)


class SecurityHeadersMiddleware:
    """Attach conservative security headers to every HTTP response."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message.get("type") == "http.response.start":
                headers = list(message.get("headers") or [])
                present = {name.lower() for name, _value in headers}
                for name, value in _SECURITY_HEADERS:
                    if name not in present:
                        headers.append((name, value))
                has_csp = b"content-security-policy" in present
                has_report_only = b"content-security-policy-report-only" in present
                mode = csp_mode()
                if mode == "enforce" and not has_csp:
                    headers.append((b"content-security-policy", _CSP_POLICY.encode("ascii")))
                elif mode == "report-only" and not has_csp and not has_report_only:
                    headers.append((
                        b"content-security-policy-report-only",
                        _CSP_POLICY.encode("ascii"),
                    ))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)
