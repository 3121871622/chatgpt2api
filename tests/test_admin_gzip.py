"""Tests for api.http_compression.AdminGZipMiddleware.

The admin console polls large JSON APIs (monitor ~0.8MB, logs ~0.33MB, accounts
~0.18MB); the middleware compresses only /api/* JSON/text responses that carry
a Content-Length and exceed the minimum size.  /v1/*, streaming and binary
responses must stay byte-identical.
"""

from __future__ import annotations

import asyncio
import gzip
import json

from api.http_compression import AdminGZipMiddleware

BIG_JSON = json.dumps({"items": [{"id": i, "text": "x" * 80} for i in range(40)]}).encode()
SMALL_JSON = b'{"ok":true}'


def _scope(path: str, *, method: str = "GET", accept: str | None = "gzip") -> dict:
    headers = [(b"host", b"test")]
    if accept is not None:
        headers.append((b"accept-encoding", accept.encode()))
    return {"type": "http", "method": method, "path": path, "headers": headers}


async def _collect(app, scope: dict) -> list[dict]:
    sent: list[dict] = []

    async def receive() -> dict:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict) -> None:
        sent.append(message)

    await app(scope, receive, send)
    return sent


def _make_app(
    body: bytes = BIG_JSON,
    *,
    content_type: str = "application/json",
    status: int = 200,
    include_length: bool = True,
    chunks: list[bytes] | None = None,
):
    async def app(scope, receive, send):
        headers = [(b"content-type", content_type.encode())]
        if include_length:
            headers.append((b"content-length", str(len(body)).encode()))
        await send({"type": "http.response.start", "status": status, "headers": headers})
        if chunks is None:
            await send({"type": "http.response.body", "body": body})
        else:
            for index, chunk in enumerate(chunks):
                await send({
                    "type": "http.response.body",
                    "body": chunk,
                    "more_body": index < len(chunks) - 1,
                })

    return app


def _run(app, scope: dict) -> list[dict]:
    return asyncio.run(_collect(app, scope))


def _body(messages: list[dict]) -> bytes:
    return b"".join(bytes(m.get("body") or b"") for m in messages if m["type"] == "http.response.body")


def _start(messages: list[dict]) -> dict:
    return next(m for m in messages if m["type"] == "http.response.start")


def _header(message: dict, name: bytes) -> str:
    for key, value in message.get("headers") or []:
        if key.lower() == name.lower():
            return value.decode("latin-1")
    return ""


def test_compresses_large_api_json_when_client_accepts_gzip() -> None:
    middleware = AdminGZipMiddleware(_make_app(), minimum_size=1024)
    messages = _run(middleware, _scope("/api/accounts?page_size=100"))

    start = _start(messages)
    raw = _body(messages)
    assert _header(start, b"content-encoding") == "gzip"
    assert "Accept-Encoding" in _header(start, b"vary")
    assert int(_header(start, b"content-length")) == len(raw)
    assert len(raw) < len(BIG_JSON)
    assert gzip.decompress(raw) == BIG_JSON


def test_skips_small_responses() -> None:
    middleware = AdminGZipMiddleware(_make_app(SMALL_JSON), minimum_size=1024)
    messages = _run(middleware, _scope("/api/small"))
    start = _start(messages)
    assert _header(start, b"content-encoding") == ""
    assert _body(messages) == SMALL_JSON


def test_skips_when_client_does_not_accept_gzip() -> None:
    middleware = AdminGZipMiddleware(_make_app(), minimum_size=1024)
    messages = _run(middleware, _scope("/api/big", accept="identity"))
    start = _start(messages)
    assert _header(start, b"content-encoding") == ""
    assert _body(messages) == BIG_JSON


def test_never_compresses_v1_model_or_sse_paths() -> None:
    middleware = AdminGZipMiddleware(_make_app(), minimum_size=1024)
    for path in ("/v1/images/generations", "/v1/chat/completions", "/images/x.png"):
        messages = _run(middleware, _scope(path))
        assert _header(_start(messages), b"content-encoding") == "", path
        assert _body(messages) == BIG_JSON


def test_skips_non_compressible_content_types_and_streaming() -> None:
    middleware = AdminGZipMiddleware(_make_app(), minimum_size=1024)
    # content-type decides even when the path is /api/* and a length is present.
    zip_app = _make_app(b"PK\x03\x04" + b"0" * 4000, content_type="application/zip")
    messages = _run(AdminGZipMiddleware(zip_app, minimum_size=1024), _scope("/api/export.zip"))
    assert _header(_start(messages), b"content-encoding") == ""
    assert _body(messages).startswith(b"PK\x03\x04")

    event_stream = _make_app(b"data: hi\n\n" * 500, content_type="text/event-stream")
    messages = _run(AdminGZipMiddleware(event_stream, minimum_size=1024), _scope("/api/stream"))
    assert _header(_start(messages), b"content-encoding") == ""

    # Without Content-Length (streaming/chunked) we cannot know the size upfront;
    # leave the response untouched.
    chunks_app = _make_app(chunks=[BIG_JSON[:500], BIG_JSON[500:]], include_length=False)
    messages = _run(AdminGZipMiddleware(chunks_app, minimum_size=1024), _scope("/api/chunked"))
    assert _header(_start(messages), b"content-encoding") == ""
    assert _body(messages) == BIG_JSON


def test_head_requests_are_not_compressed() -> None:
    middleware = AdminGZipMiddleware(_make_app(), minimum_size=1024)
    messages = _run(middleware, _scope("/api/big", method="HEAD"))
    assert _header(_start(messages), b"content-encoding") == ""


def test_compresses_large_error_json() -> None:
    middleware = AdminGZipMiddleware(_make_app(status=500), minimum_size=1024)
    messages = _run(middleware, _scope("/api/broken"))
    start = _start(messages)
    assert start["status"] == 500
    assert _header(start, b"content-encoding") == "gzip"
    assert gzip.decompress(_body(messages)) == BIG_JSON
