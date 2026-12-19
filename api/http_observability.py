"""Minimal request correlation and Server-Timing headers for admin debugging.

The control panel's slowness is often spread between the browser's network
path, the reverse proxy, and the FastAPI handler.  A per-response
``Server-Timing: app;dur=...`` lets the browser devtools separate server time
from transport time, while ``X-Request-ID`` makes a single failing request
easy to correlate with access logs and client reports.

For streaming responses the duration is time-to-first-response-header (TTFB),
not the lifetime of the stream.  The middleware only adds headers and does not
buffer any body.
"""

from __future__ import annotations

import re
import time
from typing import Any, Awaitable, Callable, MutableMapping
from uuid import uuid4

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


def _request_id(scope: Scope) -> str:
    for key, value in scope.get("headers") or []:
        if key.lower() == b"x-request-id":
            candidate = value.decode("latin-1", "ignore").strip()
            if _REQUEST_ID_RE.match(candidate):
                return candidate
    return uuid4().hex


def _header(headers: list[tuple[bytes, bytes]], name: bytes) -> bytes | None:
    lowered = name.lower()
    for key, value in headers:
        if key.lower() == lowered:
            return value
    return None


class RequestObservabilityMiddleware:
    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        request_id = _request_id(scope)
        state = scope.setdefault("state", {})
        if isinstance(state, dict):
            state["request_id"] = request_id
        started = time.perf_counter()
        sent_start = False

        async def wrapped_send(message: Message) -> None:
            nonlocal sent_start
            if message.get("type") == "http.response.start" and not sent_start:
                sent_start = True
                headers = list(message.get("headers") or [])
                if _header(headers, b"x-request-id") is None:
                    headers.append((b"x-request-id", request_id.encode("ascii")))
                if _header(headers, b"server-timing") is None:
                    duration_ms = (time.perf_counter() - started) * 1000.0
                    headers.append((
                        b"server-timing",
                        f"app;dur={duration_ms:.2f}".encode("ascii"),
                    ))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, wrapped_send)
