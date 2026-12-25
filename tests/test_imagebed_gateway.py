"""Tests for the Go-gateway image-bed upload delegation (1.9.54).

The real gateway is exercised in Go tests; here a local HTTP stub asserts the
Python side of the contract: switch semantics, request shape, timeout granularity,
token redaction and error mapping.  No real network is used.
"""

from __future__ import annotations

import base64
import json
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

import services.gateway_client as gw
from services.gateway_client import GatewayImagebedError

GATEWAY_TOKEN = "test-gateway-token-0123456789"
IMAGEBED_TOKEN = "secret-imagebed-token"

DEFAULT_GATEWAY_PAYLOAD: dict[str, object] = {
    "ok": True,
    "url": "https://image.317ak.com/GPT/uploads/2026/12/16/x.png",
    "rel": "2026/12/16/x.png",
    "attempts": 1,
    "elapsed_ms": 17,
    "id": "gw-img-1",
    "path": "2026/12/16/x.png",
    "thumb_url": "https://image.317ak.com/GPT/thumbs/x.png",
    "mime": "image/png",
    "size": 12,
    "width": 2,
    "height": 2,
}

class _GatewayState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.requests: list[dict[str, object]] = []
        self.status = 200
        self.payload: dict[str, object] = dict(DEFAULT_GATEWAY_PAYLOAD)
        self.raw: bytes | None = None
        self.delay = 0.0
        # Route-specific replies (path -> (status, payload)); the default
        # status/payload above keeps the 1.9.54 upload tests unchanged.
        self.routes: dict[str, tuple[int, dict[str, object]]] = {}

    def set_route(
        self,
        path: str,
        payload: dict[str, object],
        *,
        status: int = 200,
    ) -> None:
        with self.lock:
            self.routes[path] = (status, dict(payload))


class _GatewayHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return

    def _handle(self) -> None:
        length = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(length) if length else b""
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            payload = None
        parsed = urlsplit(self.path)
        state: _GatewayState = self.server.state  # type: ignore[attr-defined]
        with state.lock:
            state.requests.append({
                "method": self.command,
                "path": self.path,
                "query": parse_qs(parsed.query),
                "headers": {key.lower(): value for key, value in self.headers.items()},
                "payload": payload,
            })
            route = state.routes.get(parsed.path)
            if route is not None:
                status, route_payload = route
                response = dict(route_payload)
                raw = None
            else:
                status = state.status
                response = dict(state.payload)
                raw = state.raw
            delay = state.delay
        if delay:
            time.sleep(delay)
        if raw is not None:
            body_bytes = raw
            content_type = "text/plain"
        else:
            body_bytes = json.dumps(response).encode("utf-8")
            content_type = "application/json"
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body_bytes)))
            self.end_headers()
            self.wfile.write(body_bytes)
        except OSError:
            # The client may have timed out and closed the connection; the
            # stub must not fail loudly for that expected path.
            pass

    do_GET = _handle
    do_POST = _handle


class _GatewayServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], state: _GatewayState) -> None:
        super().__init__(address, _GatewayHandler)
        self.state = state


@pytest.fixture()
def gateway_stub(monkeypatch):
    """Run a stub Go gateway and point the env (and client snapshot) at it.

    Environment changes go through the function-scoped ``monkeypatch``
    instance so they are undone in LIFO order: test-body overrides first,
    then these fixture defaults.  A manual restore here would race with
    ``monkeypatch.setenv`` in tests and leak GATEWAY_TOKEN into later modules.
    """
    state = _GatewayState()
    server = _GatewayServer(("127.0.0.1", 0), state)
    thread = threading.Thread(
        target=server.serve_forever,
        kwargs={"poll_interval": 0.05},
        daemon=True,
    )
    thread.start()
    monkeypatch.setenv("GATEWAY_URL", f"http://127.0.0.1:{server.server_address[1]}")
    monkeypatch.setenv("GATEWAY_TOKEN", GATEWAY_TOKEN)
    monkeypatch.setenv("QINGMENG_IMAGEBED_VIA_GATEWAY", "1")
    monkeypatch.delenv("QINGMENG_IMAGEBED_GATEWAY_TIMEOUT_SECS", raising=False)
    gw._cfg._refresh()
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


def _upload(**overrides):
    params = {
        "rel": "2026/12/16/x.png",
        "base_url": "https://image.317ak.com",
        "api_path": "/GPT/api.php",
        "token": IMAGEBED_TOKEN,
        "public_base": "https://cdn.example.com",
        "timeout_secs": 300.0,
    }
    params.update(overrides)
    return gw.upload_imagebed(**params)


# ---------------------------------------------------------------------------
# switch / configuration
# ---------------------------------------------------------------------------


def test_imagebed_upload_enabled_defaults_on_with_gateway_token(gateway_stub, monkeypatch) -> None:
    monkeypatch.delenv("QINGMENG_IMAGEBED_VIA_GATEWAY", raising=False)
    assert gw.imagebed_upload_enabled() is True

    monkeypatch.setenv("QINGMENG_IMAGEBED_VIA_GATEWAY", "0")
    assert gw.imagebed_upload_enabled() is False

    monkeypatch.setenv("QINGMENG_IMAGEBED_VIA_GATEWAY", "1")
    monkeypatch.setenv("GATEWAY_TOKEN", "")
    assert gw.imagebed_upload_enabled() is False

    monkeypatch.setenv("GATEWAY_TOKEN", GATEWAY_TOKEN)
    assert gw.imagebed_upload_enabled() is True


def test_imagebed_upload_enabled_reads_env_without_manual_refresh(gateway_stub) -> None:
    """The switch must not stick to an import-time snapshot."""
    os.environ["QINGMENG_IMAGEBED_VIA_GATEWAY"] = "0"
    assert gw.imagebed_upload_enabled() is False
    os.environ["QINGMENG_IMAGEBED_VIA_GATEWAY"] = "1"
    assert gw.imagebed_upload_enabled() is True
    # gateway_stub's teardown restores the previous environment.


def test_gateway_timeout_math(monkeypatch) -> None:
    monkeypatch.delenv("QINGMENG_IMAGEBED_GATEWAY_TIMEOUT_SECS", raising=False)
    assert gw._imagebed_gateway_timeout(300) == 320.0
    assert gw._imagebed_gateway_timeout(60) == 80.0
    assert gw._imagebed_gateway_timeout(None) == 320.0
    assert gw._imagebed_gateway_timeout(0) == 30.0

    monkeypatch.setenv("QINGMENG_IMAGEBED_GATEWAY_TIMEOUT_SECS", "1.5")
    assert gw._imagebed_gateway_timeout(300) == 1.5


# ---------------------------------------------------------------------------
# request / response contract
# ---------------------------------------------------------------------------


def test_upload_imagebed_sends_contract_and_normalizes_response(gateway_stub) -> None:
    result = _upload()

    assert result["url"] == "https://image.317ak.com/GPT/uploads/2026/12/16/x.png"
    assert result["id"] == "gw-img-1"
    assert result["path"] == "2026/12/16/x.png"
    assert result["mime"] == "image/png"
    assert result["thumb_url"] == "https://image.317ak.com/GPT/thumbs/x.png"
    assert result["size"] == 12
    assert result["width"] == 2
    assert result["height"] == 2
    assert result["gateway_attempts"] == 1
    assert result["gateway_elapsed_ms"] == 17

    assert len(gateway_stub.requests) == 1
    request = gateway_stub.requests[0]
    assert request["method"] == "POST"
    assert request["path"] == "/v1/imagebed/upload"
    assert request["headers"]["x-gateway-token"] == GATEWAY_TOKEN
    assert request["headers"]["content-type"].startswith("application/json")
    payload = request["payload"]
    assert payload == {
        "rel": "2026/12/16/x.png",
        "base_url": "https://image.317ak.com",
        "api_path": "/GPT/api.php",
        "token": IMAGEBED_TOKEN,
        "public_base": "https://cdn.example.com",
        "timeout_secs": 300,
    }
    assert "content_b64" not in payload


def test_upload_imagebed_sends_inline_delivery_copy(gateway_stub) -> None:
    delivery = b"RIFF\x00\x00\x00\x00WEBPVP8 delivery-copy"
    result = _upload(
        data=delivery,
        filename="x.webp",
        content_type="image/webp",
        timeout_secs=300.0,
    )
    assert result["url"].startswith("https://image.317ak.com/")
    payload = gateway_stub.requests[0]["payload"]
    assert base64.b64decode(payload["content_b64"]) == delivery
    assert payload["filename"] == "x.webp"
    assert payload["content_type"] == "image/webp"
    assert payload["rel"] == "2026/12/16/x.png"


def test_upload_imagebed_rejects_empty_inline_data(gateway_stub) -> None:
    with pytest.raises(GatewayImagebedError, match="为空"):
        _upload(data=b"")
    assert gateway_stub.requests == []


def test_upload_imagebed_requires_rel(gateway_stub) -> None:
    with pytest.raises(GatewayImagebedError, match="缺少"):
        _upload(rel="  ")
    assert gateway_stub.requests == []


def test_upload_imagebed_disabled_makes_no_request(gateway_stub, monkeypatch) -> None:
    monkeypatch.setenv("QINGMENG_IMAGEBED_VIA_GATEWAY", "0")
    with pytest.raises(GatewayImagebedError, match="未启用"):
        _upload()
    assert gateway_stub.requests == []


def test_upload_imagebed_error_response_raises(gateway_stub) -> None:
    gateway_stub.status = 502
    gateway_stub.payload = {
        "ok": False,
        "error": "imagebed HTTP 500: upstream overloaded",
        "attempts": 2,
        "elapsed_ms": 33,
    }
    with pytest.raises(GatewayImagebedError) as excinfo:
        _upload()
    message = str(excinfo.value)
    assert "HTTP 502" in message
    assert "upstream overloaded" in message
    assert IMAGEBED_TOKEN not in message
    assert GATEWAY_TOKEN not in message


def test_upload_imagebed_success_without_url_raises(gateway_stub) -> None:
    gateway_stub.payload = {"ok": True, "attempts": 1, "elapsed_ms": 3}
    with pytest.raises(GatewayImagebedError, match="公开访问地址"):
        _upload()


def test_upload_imagebed_non_json_response_raises(gateway_stub) -> None:
    gateway_stub.status = 404
    gateway_stub.raw = b"404 page not found\n"
    with pytest.raises(GatewayImagebedError) as excinfo:
        _upload()
    message = str(excinfo.value)
    assert "HTTP 404" in message
    assert "404 page not found" in message


def test_upload_imagebed_redacts_imagebed_token(gateway_stub) -> None:
    gateway_stub.status = 500
    gateway_stub.payload = {
        "ok": False,
        "error": f"token {IMAGEBED_TOKEN} rejected",
        "attempts": 1,
        "elapsed_ms": 5,
    }
    with pytest.raises(GatewayImagebedError) as excinfo:
        _upload()
    message = str(excinfo.value)
    assert IMAGEBED_TOKEN not in message
    assert "***" in message


# ---------------------------------------------------------------------------
# timeouts / transport failures
# ---------------------------------------------------------------------------


def test_upload_imagebed_timeout_falls_back_fast(gateway_stub, monkeypatch) -> None:
    gateway_stub.delay = 0.9
    monkeypatch.setenv("QINGMENG_IMAGEBED_GATEWAY_TIMEOUT_SECS", "0.2")
    started = time.monotonic()
    with pytest.raises(GatewayImagebedError, match="请求失败"):
        _upload()
    elapsed = time.monotonic() - started
    assert elapsed < 0.8
    assert len(gateway_stub.requests) == 1
    gateway_stub.delay = 0.0


def test_upload_imagebed_unreachable_gateway_raises(gateway_stub, monkeypatch) -> None:
    port = _free_port()
    monkeypatch.setenv("GATEWAY_URL", f"http://127.0.0.1:{port}")
    monkeypatch.setenv("QINGMENG_IMAGEBED_GATEWAY_TIMEOUT_SECS", "0.5")
    started = time.monotonic()
    with pytest.raises(GatewayImagebedError, match="请求失败"):
        _upload()
    assert time.monotonic() - started < 2.0
    assert gateway_stub.requests == []


# ---------------------------------------------------------------------------
# operational calls: usage / cleanup / delete / health (1.9.56)
# ---------------------------------------------------------------------------


def test_imagebed_usage_posts_contract_and_returns_data(gateway_stub) -> None:
    usage = {
        "images": 12,
        "thumbs": 12,
        "total_files": 24,
        "total_bytes": 1048576,
        "total_mb": 1.0,
        "oldest_at": "2026-12-01 00:00:00",
        "newest_at": "2026-12-11 12:00:00",
        "by_day": [{"date": "2026-12-11", "count": 2, "bytes": 4096}],
    }
    gateway_stub.set_route(
        "/v1/imagebed/usage",
        {"ok": True, "data": usage, "elapsed_ms": 9},
    )

    result = gw.imagebed_usage(
        base_url="https://image.317ak.com",
        api_path="/GPT/api.php",
        token=IMAGEBED_TOKEN,
    )
    assert result == usage
    request = gateway_stub.requests[0]
    assert request["method"] == "POST"
    assert request["path"] == "/v1/imagebed/usage"
    assert request["headers"]["x-gateway-token"] == GATEWAY_TOKEN
    assert request["payload"] == {
        "base_url": "https://image.317ak.com",
        "api_path": "/GPT/api.php",
        "token": IMAGEBED_TOKEN,
    }


def test_imagebed_cleanup_posts_contract_and_clamps(gateway_stub) -> None:
    cleanup = {
        "removed": 4,
        "freed_mb": 12.5,
        "after": {"images": 10, "total_bytes": 1024, "total_mb": 0.0, "by_day": []},
    }
    gateway_stub.set_route(
        "/v1/imagebed/cleanup",
        {"ok": True, "data": cleanup, "elapsed_ms": 15},
    )

    result = gw.imagebed_cleanup(
        base_url="https://image.317ak.com",
        api_path="/GPT/api.php",
        token=IMAGEBED_TOKEN,
        max_mb=500,
        retention_hours=24,
    )
    assert result == cleanup
    request = gateway_stub.requests[0]
    assert request["path"] == "/v1/imagebed/cleanup"
    assert request["payload"] == {
        "base_url": "https://image.317ak.com",
        "api_path": "/GPT/api.php",
        "token": IMAGEBED_TOKEN,
        "max_mb": 500,
        "retention_hours": 24,
    }

    gw.imagebed_cleanup(
        base_url="https://image.317ak.com",
        token=IMAGEBED_TOKEN,
        max_mb=-5,
        retention_hours=-1,
    )
    assert gateway_stub.requests[1]["payload"]["max_mb"] == 0
    assert gateway_stub.requests[1]["payload"]["retention_hours"] == 0


def test_imagebed_delete_posts_contract(gateway_stub) -> None:
    gateway_stub.set_route(
        "/v1/imagebed/delete",
        {"ok": True, "data": {"deleted": True}, "elapsed_ms": 6},
    )
    result = gw.imagebed_delete(
        base_url="https://image.317ak.com",
        api_path="/GPT/api.php",
        token=IMAGEBED_TOKEN,
        id="img-1",
        path="2026/12/11/x.png",
    )
    assert result == {"deleted": True}
    request = gateway_stub.requests[0]
    assert request["path"] == "/v1/imagebed/delete"
    assert request["payload"] == {
        "base_url": "https://image.317ak.com",
        "api_path": "/GPT/api.php",
        "token": IMAGEBED_TOKEN,
        "id": "img-1",
        "path": "2026/12/11/x.png",
    }

    gw.imagebed_delete(
        base_url="https://image.317ak.com",
        token=IMAGEBED_TOKEN,
        path="2026/12/11/x.png",
    )
    assert gateway_stub.requests[1]["payload"] == {
        "base_url": "https://image.317ak.com",
        "api_path": "/GPT/api.php",
        "token": IMAGEBED_TOKEN,
        "path": "2026/12/11/x.png",
    }


def test_imagebed_delete_requires_id_or_path(gateway_stub) -> None:
    with pytest.raises(GatewayImagebedError, match="id 或 path"):
        gw.imagebed_delete(base_url="https://image.317ak.com", token=IMAGEBED_TOKEN)
    assert gateway_stub.requests == []


def test_imagebed_health_get_contract(gateway_stub) -> None:
    health = {
        "ok": True,
        "storage_writable": True,
        "php": "8.2.20",
        "formats": ["jpg", "png", "webp"],
    }
    gateway_stub.set_route(
        "/v1/imagebed/health",
        {"ok": True, "health": health, "elapsed_ms": 5},
    )

    result = gw.imagebed_health(
        base_url="https://image.317ak.com",
        api_path="/GPT/api.php",
    )
    assert result == health
    request = gateway_stub.requests[0]
    assert request["method"] == "GET"
    assert request["path"].startswith("/v1/imagebed/health?")
    assert request["query"]["base_url"] == ["https://image.317ak.com"]
    assert request["query"]["api_path"] == ["/GPT/api.php"]
    assert request["headers"]["x-gateway-token"] == GATEWAY_TOKEN
    assert request["payload"] is None


def test_imagebed_ops_error_response_raises_and_redacts(gateway_stub) -> None:
    gateway_stub.set_route(
        "/v1/imagebed/usage",
        {
            "ok": False,
            "error": f"token {IMAGEBED_TOKEN} rejected",
            "attempts": 1,
            "elapsed_ms": 5,
        },
        status=502,
    )
    with pytest.raises(GatewayImagebedError) as excinfo:
        gw.imagebed_usage(base_url="https://image.317ak.com", token=IMAGEBED_TOKEN)
    message = str(excinfo.value)
    assert "HTTP 502" in message
    assert "rejected" in message
    assert IMAGEBED_TOKEN not in message
    assert GATEWAY_TOKEN not in message
    assert "***" in message


def test_imagebed_ops_disabled_make_no_request(gateway_stub, monkeypatch) -> None:
    monkeypatch.setenv("QINGMENG_IMAGEBED_VIA_GATEWAY", "0")
    with pytest.raises(GatewayImagebedError, match="未启用"):
        gw.imagebed_usage(base_url="https://image.317ak.com", token=IMAGEBED_TOKEN)
    with pytest.raises(GatewayImagebedError, match="未启用"):
        gw.imagebed_cleanup(base_url="https://image.317ak.com", token=IMAGEBED_TOKEN)
    with pytest.raises(GatewayImagebedError, match="未启用"):
        gw.imagebed_delete(base_url="https://image.317ak.com", token=IMAGEBED_TOKEN, id="img-1")
    with pytest.raises(GatewayImagebedError, match="未启用"):
        gw.imagebed_health(base_url="https://image.317ak.com")
    assert gateway_stub.requests == []


def test_imagebed_ops_non_json_response_raises(gateway_stub) -> None:
    gateway_stub.status = 404
    gateway_stub.raw = b"404 page not found\n"
    with pytest.raises(GatewayImagebedError) as excinfo:
        gw.imagebed_usage(base_url="https://image.317ak.com", token=IMAGEBED_TOKEN)
    message = str(excinfo.value)
    assert "HTTP 404" in message
    assert "404 page not found" in message


def test_imagebed_health_timeout_falls_back_fast(gateway_stub) -> None:
    gateway_stub.delay = 0.9
    started = time.monotonic()
    with pytest.raises(GatewayImagebedError, match="请求失败"):
        gw.imagebed_health(base_url="https://image.317ak.com", timeout=0.2)
    assert time.monotonic() - started < 0.8
    assert len(gateway_stub.requests) == 1
    gateway_stub.delay = 0.0
