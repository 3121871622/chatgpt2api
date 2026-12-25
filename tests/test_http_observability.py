import asyncio

from api.http_observability import RequestObservabilityMiddleware


def _run(app, scope):
    messages = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        messages.append(message)

    asyncio.run(app(scope, receive, send))
    return messages


def _scope(headers=None):
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/api/logs",
        "raw_path": b"/api/logs",
        "query_string": b"",
        "headers": list(headers or []),
        "client": ("127.0.0.1", 1234),
        "server": ("127.0.0.1", 3100),
    }


def _app():
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok", "more_body": False})

    return app


def test_observability_adds_request_id_and_server_timing():
    messages = _run(RequestObservabilityMiddleware(_app()), _scope())
    headers = dict(messages[0]["headers"])
    assert len(headers[b"x-request-id"]) > 0
    assert headers[b"server-timing"].startswith(b"app;dur=")


def test_observability_echoes_valid_request_id():
    messages = _run(
        RequestObservabilityMiddleware(_app()),
        _scope([(b"x-request-id", b"trace-abc-123")]),
    )
    assert dict(messages[0]["headers"])[b"x-request-id"] == b"trace-abc-123"


def test_observability_rejects_bad_request_id_and_uses_fresh_one():
    messages = _run(
        RequestObservabilityMiddleware(_app()),
        _scope([(b"x-request-id", b"bad id with spaces")]),
    )
    rid = dict(messages[0]["headers"])[b"x-request-id"]
    assert b" " not in rid and len(rid) >= 32


def test_observability_does_not_buffer_response_body():
    body_calls = []

    async def stream_app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"a", "more_body": True})
        body_calls.append("after-first-chunk")
        await send({"type": "http.response.body", "body": b"b", "more_body": False})

    messages = _run(RequestObservabilityMiddleware(stream_app), _scope())
    assert body_calls == ["after-first-chunk"]
    bodies = [m for m in messages if m["type"] == "http.response.body"]
    assert [m["body"] for m in bodies] == [b"a", b"b"]
