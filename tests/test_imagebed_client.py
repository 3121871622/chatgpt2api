"""Contract tests for the self-hosted PHP image bed client.

The PHP side lives outside this repository, so every request shape asserted
here is the frozen client contract: multipart uploads, token header, JSON
envelope and the Chinese error surface.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from services.imagebed_client import (
    ImagebedClient,
    ImagebedError,
    download_imagebed_bytes,
    looks_masked_secret,
    normalize_api_path,
    normalize_base_url,
)

TOKEN = "secret-imagebed-token"


class _StubState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.requests: list[dict[str, object]] = []
        self.responses: dict[str, tuple[int, object, bytes | None]] = {}
        self.delay_seconds = 0.0

    def set(
        self,
        action: str,
        *,
        status: int = 200,
        payload: object | None = None,
        raw: bytes | None = None,
    ) -> None:
        with self.lock:
            self.responses[action] = (status, payload, raw)

    def requests_for(self, action: str) -> list[dict[str, object]]:
        with self.lock:
            return [
                item
                for item in self.requests
                if (item.get("action") == action)
            ]

    @property
    def last(self) -> dict[str, object]:
        with self.lock:
            assert self.requests, "no request recorded"
            return self.requests[-1]


class _StubHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return

    def _handle(self) -> None:
        parsed = urlsplit(self.path)
        action = (parse_qs(parsed.query).get("action") or [""])[0]
        length = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(length) if length else b""
        request = {
            "method": self.command,
            "path": self.path,
            "action": action,
            "headers": {key.lower(): value for key, value in self.headers.items()},
            "body": body,
        }
        state: _StubState = self.server.state  # type: ignore[attr-defined]
        with state.lock:
            state.requests.append(request)
            response = state.responses.get(action)
            delay = state.delay_seconds
        if delay:
            time.sleep(delay)
        if response is None:
            self._send(
                404,
                json.dumps({"code": 404, "message": "unknown action"}).encode("utf-8"),
                "application/json",
            )
            return
        status, payload, raw = response
        if raw is not None:
            self._send(status, raw, "application/octet-stream")
            return
        self._send(status, json.dumps(payload).encode("utf-8"), "application/json")

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = _handle
    do_POST = _handle


class _StubServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], state: _StubState) -> None:
        super().__init__(address, _StubHandler)
        self.state = state


@pytest.fixture()
def imagebed_stub():
    state = _StubState()
    server = _StubServer(("127.0.0.1", 0), state)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield state, f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _client(
    base_url: str,
    *,
    token: str = TOKEN,
    api_path: str = "/GPT/api.php",
    public_base: str = "",
    timeout: int = 5,
) -> ImagebedClient:
    return ImagebedClient(
        {
            "imagebed_base_url": base_url,
            "imagebed_api_path": api_path,
            "imagebed_token": token,
            "imagebed_public_base": public_base,
            "imagebed_timeout_seconds": timeout,
        }
    )


def test_health_parses_php_payload_and_needs_no_token(imagebed_stub) -> None:
    state, base_url = imagebed_stub
    state.set(
        "health",
        payload={
            "code": 0,
            "data": {
                "ok": True,
                "storage_writable": True,
                "php": "8.2.20",
                "formats": "jpg,png,webp,gif",
            },
        },
    )
    client = _client(base_url, token="")
    health = client.health()

    assert health == {
        "ok": True,
        "storage_writable": True,
        "php": "8.2.20",
        "formats": ["jpg", "png", "webp", "gif"],
    }
    request = state.last
    assert request["method"] == "GET"
    assert request["path"].endswith("/GPT/api.php?action=health")
    assert "x-api-token" not in request["headers"]


def test_health_keeps_token_header_when_configured(imagebed_stub) -> None:
    state, base_url = imagebed_stub
    state.set("health", payload={"code": 0, "data": {"ok": True, "storage_writable": True}})
    _client(base_url).health()
    assert state.last["headers"]["x-api-token"] == TOKEN


def test_stats_sends_token_and_returns_data(imagebed_stub) -> None:
    state, base_url = imagebed_stub
    payload = {
        "images": 3,
        "thumbs": 3,
        "total_files": 6,
        "total_bytes": 2048,
        "total_mb": 0.0,
        "oldest_at": "2026-12-01 00:00:00",
        "newest_at": "2026-12-11 12:00:00",
        "by_day": [{"date": "2026-12-11", "count": 1, "bytes": 512}],
    }
    state.set("stats", payload={"code": 0, "data": payload})

    assert _client(base_url).stats() == payload
    request = state.last
    assert request["method"] == "GET"
    assert request["path"].endswith("/GPT/api.php?action=stats")
    assert request["headers"]["x-api-token"] == TOKEN


def test_upload_sends_multipart_file_and_name(imagebed_stub) -> None:
    state, base_url = imagebed_stub
    state.set(
        "upload",
        payload={
            "code": 0,
            "data": {
                "id": "img-123",
                "url": "https://image.317ak.com/GPT/uploads/2026/12/11/a.png",
                "path": "2026/12/11/a.png",
                "mime": "image/png",
                "size": 12,
                "width": 2,
                "height": 2,
                "thumb_url": "https://image.317ak.com/GPT/thumbs/a.png",
            },
        },
    )
    image = b"\x89PNG\r\n\x1a\nfakepayload"
    result = _client(base_url).upload_bytes(image, "2026/12/11/a.png", "image/png")

    assert result["id"] == "img-123"
    assert result["url"].endswith("/GPT/uploads/2026/12/11/a.png")
    assert result["path"] == "2026/12/11/a.png"
    assert result["thumb_url"].endswith("/GPT/thumbs/a.png")

    request = state.last
    assert request["method"] == "POST"
    assert request["path"].endswith("/GPT/api.php?action=upload")
    assert request["headers"]["x-api-token"] == TOKEN
    content_type = str(request["headers"]["content-type"])
    assert content_type.startswith("multipart/form-data; boundary=")
    boundary = content_type.split("boundary=", 1)[1]
    body = request["body"]
    assert isinstance(body, bytes)
    assert f"--{boundary}".encode("ascii") in body
    assert b'name="file"; filename="2026/12/11/a.png"' in body
    assert b"Content-Type: image/png" in body
    assert image in body
    assert b'name="name"' in body


def test_upload_builds_public_url_from_path_when_url_missing(imagebed_stub) -> None:
    state, base_url = imagebed_stub
    state.set(
        "upload",
        payload={
            "code": 0,
            "data": {
                "id": "img-9",
                "path": "2026/12/11/b c.png",
                "mime": "image/png",
                "size": 4,
            },
        },
    )
    client = _client(base_url, public_base="https://cdn.example.com")
    result = client.upload_bytes(b"\x89PNG", "b.png", "image/png")
    assert result["url"] == "https://cdn.example.com/2026/12/11/b%20c.png"


def test_upload_rejects_missing_public_url(imagebed_stub) -> None:
    state, base_url = imagebed_stub
    state.set("upload", payload={"code": 0, "data": {"id": "img-1"}})
    with pytest.raises(ImagebedError, match="公开访问地址"):
        _client(base_url).upload_bytes(b"\x89PNG", "a.png", "image/png")


def test_upload_nonzero_code_raises_chinese_error(imagebed_stub) -> None:
    state, base_url = imagebed_stub
    state.set("upload", payload={"code": 1, "message": "令牌错误"})
    with pytest.raises(ImagebedError, match="令牌错误"):
        _client(base_url).upload_bytes(b"\x89PNG", "a.png", "image/png")


def test_upload_http_error_raises_chinese_error(imagebed_stub) -> None:
    state, base_url = imagebed_stub
    state.set("upload", status=500, raw=b"server error")
    with pytest.raises(ImagebedError, match="HTTP 500"):
        _client(base_url).upload_bytes(b"\x89PNG", "a.png", "image/png")


def test_non_json_response_raises_chinese_error(imagebed_stub) -> None:
    state, base_url = imagebed_stub
    state.set("stats", raw=b"<html>not json</html>")
    with pytest.raises(ImagebedError, match="非 JSON"):
        _client(base_url).stats()


def test_chinese_error_message_from_server_is_kept(imagebed_stub) -> None:
    state, base_url = imagebed_stub
    state.set("stats", payload={"code": 403, "message": "令牌无效或已过期"})
    with pytest.raises(ImagebedError, match="令牌无效或已过期"):
        _client(base_url).stats()


def test_cleanup_posts_form_and_returns_summary(imagebed_stub) -> None:
    state, base_url = imagebed_stub
    state.set(
        "cleanup",
        payload={
            "code": 0,
            "data": {
                "removed": 4,
                "freed_mb": 12.5,
                "after": {"images": 10, "total_bytes": 1024, "total_mb": 0.0},
            },
        },
    )
    result = _client(base_url).cleanup(max_mb=500, retention_hours=24)

    assert result["removed"] == 4
    assert result["freed_mb"] == 12.5
    request = state.last
    assert request["method"] == "POST"
    assert request["path"].endswith("/GPT/api.php?action=cleanup")
    assert request["headers"]["x-api-token"] == TOKEN
    form = parse_qs(str(request["body"], "utf-8"))
    assert form["max_mb"] == ["500"]
    assert form["retention_hours"] == ["24"]


def test_cleanup_clamps_negative_values(imagebed_stub) -> None:
    state, base_url = imagebed_stub
    state.set("cleanup", payload={"code": 0, "data": {"removed": 0, "freed_mb": 0}})
    _client(base_url).cleanup(max_mb=-5, retention_hours=-1)
    form = parse_qs(str(state.last["body"], "utf-8"))
    assert form["max_mb"] == ["0"]
    assert form["retention_hours"] == ["0"]


def test_delete_requires_id_or_path(imagebed_stub) -> None:
    _, base_url = imagebed_stub
    with pytest.raises(ImagebedError, match="id 或 path"):
        _client(base_url).delete()


def test_delete_sends_id(imagebed_stub) -> None:
    state, base_url = imagebed_stub
    state.set("delete", payload={"code": 0, "data": {"deleted": True}})
    _client(base_url).delete(id="img-1")
    request = state.last
    assert request["path"].endswith("/GPT/api.php?action=delete")
    form = parse_qs(str(request["body"], "utf-8"))
    assert form["id"] == ["img-1"]


def test_delete_sends_path(imagebed_stub) -> None:
    state, base_url = imagebed_stub
    state.set("delete", payload={"code": 0, "data": {"deleted": True}})
    _client(base_url).delete(path="2026/12/11/a.png")
    form = parse_qs(str(state.last["body"], "utf-8"))
    assert form["path"] == ["2026/12/11/a.png"]


def test_timeout_raises_readable_error(imagebed_stub) -> None:
    state, base_url = imagebed_stub
    state.delay_seconds = 3.0
    state.set("health", payload={"code": 0, "data": {"ok": True}})
    started = time.monotonic()
    with pytest.raises(ImagebedError, match="连接图床失败"):
        _client(base_url, timeout=1, token="").health()
    assert time.monotonic() - started < 2.5
    state.delay_seconds = 0.0


def test_missing_configuration_raises_chinese_errors() -> None:
    with pytest.raises(ImagebedError, match="域名"):
        ImagebedClient({}).stats()
    with pytest.raises(ImagebedError, match="令牌"):
        ImagebedClient({"imagebed_base_url": "https://image.317ak.com"}).stats()
    with pytest.raises(ImagebedError, match="http"):
        ImagebedClient(
            {"imagebed_base_url": "ftp://image.317ak.com", "imagebed_token": "t"}
        ).stats()


def test_download_imagebed_bytes(imagebed_stub) -> None:
    state, base_url = imagebed_stub
    payload = b"\x89PNG\r\n\x1a\ndownloaded"
    state.set("health", raw=payload)
    url = f"{base_url}/GPT/api.php?action=health"
    assert download_imagebed_bytes(url, timeout=5) == payload


def test_download_rejects_invalid_url() -> None:
    with pytest.raises(ImagebedError, match="http"):
        download_imagebed_bytes("file:///etc/passwd")


def test_normalize_helpers() -> None:
    assert normalize_api_path("") == "/GPT/api.php"
    assert normalize_api_path("GPT/api.php") == "/GPT/api.php"
    assert normalize_api_path("/custom/api.php") == "/custom/api.php"
    assert normalize_base_url("https://image.317ak.com/") == "https://image.317ak.com"


def test_looks_masked_secret() -> None:
    assert looks_masked_secret("") is True
    assert looks_masked_secret("••••••") is True
    assert looks_masked_secret("******") is True
    assert looks_masked_secret("real-token-value") is False
