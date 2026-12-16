"""Gzip compression for admin console JSON responses.

The console read APIs are JSON-heavy and polled by open admin tabs:

* ``/api/monitor/realtime`` was ~0.8MB per poll (every 10s)
* ``/api/logs?limit=200`` ~0.33MB, ``/api/accounts?page_size=100`` ~0.18MB
* ``/api/dashboard`` ~0.03MB

Static assets are served by nginx, but these ``/api/*`` responses went out
uncompressed over the public network.  Compressing only ``/api/*`` JSON/text
responses with a known ``Content-Length`` keeps the model request / SSE path
(``/v1/*``) and streaming downloads untouched.
"""

from __future__ import annotations

import gzip
from typing import Any, Awaitable, Callable, MutableMapping

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]

_COMPRESSIBLE_PREFIXES = ("/api/",)
_COMPRESSIBLE_TYPES = ("application/json", "text/plain", "text/csv", "text/markdown")
_SKIP_PREFIX_TYPES = ("text/event-stream",)
_SKIP_STATUSES = frozenset({204, 206, 304})


def _header_value(headers: list[tuple[bytes, bytes]], name: bytes) -> str:
    lowered = name.lower()
    for key, value in headers:
        if key.lower() == lowered:
            try:
                return value.decode("latin-1")
            except Exception:
                return ""
    return ""


class AdminGZipMiddleware:
    """Compress ``/api/*`` JSON/text responses larger than ``minimum_size``."""

    def __init__(
        self,
        app: Any,
        *,
        minimum_size: int = 1024,
        compresslevel: int = 5,
    ) -> None:
        self.app = app
        self.minimum_size = max(0, int(minimum_size))
        self.compresslevel = max(1, min(9, int(compresslevel)))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http" or scope.get("method") == "HEAD":
            await self.app(scope, receive, send)
            return
        path = str(scope.get("path") or "")
        if not path.startswith(_COMPRESSIBLE_PREFIXES):
            await self.app(scope, receive, send)
            return
        request_headers = list(scope.get("headers") or [])
        accept_encoding = _header_value(request_headers, b"accept-encoding").lower()
        if "gzip" not in accept_encoding:
            await self.app(scope, receive, send)
            return

        state: dict[str, Any] = {
            "start": None,
            "headers": [],
            "compress": False,
            "chunks": [],
        }

        async def wrapped_send(message: Message) -> None:
            message_type = message.get("type")
            if message_type == "http.response.start":
                status = int(message.get("status") or 0)
                headers = list(message.get("headers") or [])
                content_type = (
                    _header_value(headers, b"content-type").split(";", 1)[0].strip().lower()
                )
                content_encoding = _header_value(headers, b"content-encoding").strip()
                raw_length = _header_value(headers, b"content-length").strip()
                try:
                    content_length = int(raw_length) if raw_length else -1
                except ValueError:
                    content_length = -1
                compress = (
                    status not in _SKIP_STATUSES
                    and not content_encoding
                    and content_type.startswith(_COMPRESSIBLE_TYPES)
                    and not content_type.startswith(_SKIP_PREFIX_TYPES)
                    and content_length >= self.minimum_size
                )
                state["start"] = dict(message)
                state["headers"] = headers
                state["compress"] = compress
                if not compress:
                    await send(message)
                return

            if message_type == "http.response.body":
                if not state["compress"]:
                    await send(message)
                    return
                body = message.get("body") or b""
                if body:
                    state["chunks"].append(bytes(body))
                if message.get("more_body"):
                    return
                raw = b"".join(state["chunks"])
                start = state["start"]
                headers = state["headers"]
                if len(raw) < self.minimum_size:
                    await send(start)
                    await send({"type": "http.response.body", "body": raw, "more_body": False})
                    return
                compressed = gzip.compress(raw, compresslevel=self.compresslevel)
                if len(compressed) >= len(raw):
                    await send(start)
                    await send({"type": "http.response.body", "body": raw, "more_body": False})
                    return
                new_headers = [
                    (key, value)
                    for key, value in headers
                    if key.lower() not in (b"content-length", b"content-encoding")
                ]
                vary_values = [
                    value.decode("latin-1")
                    for key, value in headers
                    if key.lower() == b"vary"
                ]
                vary_tokens = [
                    token.strip()
                    for value in vary_values
                    for token in value.split(",")
                    if token.strip()
                ]
                if not any(token.lower() == "accept-encoding" for token in vary_tokens):
                    vary_tokens.append("Accept-Encoding")
                new_headers = [
                    (key, value)
                    for key, value in new_headers
                    if key.lower() != b"vary"
                ]
                if vary_tokens:
                    new_headers.append((b"vary", ", ".join(vary_tokens).encode("latin-1")))
                new_headers.append((b"content-encoding", b"gzip"))
                new_headers.append((b"content-length", str(len(compressed)).encode("ascii")))
                new_start = dict(start)
                new_start["headers"] = new_headers
                await send(new_start)
                await send({"type": "http.response.body", "body": compressed, "more_body": False})
                return

            await send(message)

        await self.app(scope, receive, wrapped_send)
