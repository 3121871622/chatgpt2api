"""S-04: X-Forwarded-For is only trusted when the socket peer is a trusted proxy."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from api import support
from api.app import create_app


def _request(client_host: str | None, xff: str | None = None) -> Request:
    headers = [(b"x-forwarded-for", xff.encode("latin-1"))] if xff is not None else []
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/",
        "raw_path": b"/",
        "query_string": b"",
        "root_path": "",
        "headers": headers,
        "client": (client_host, 54321) if client_host is not None else None,
        "server": ("testserver", 80),
    }
    return Request(scope)


def test_client_ip_uses_socket_peer_when_xff_is_client_supplied(monkeypatch):
    monkeypatch.delenv("QINGMENG_TRUSTED_PROXIES", raising=False)
    request = _request("203.0.113.9", "1.2.3.4")
    assert support.request_client_ip(request) == "203.0.113.9"


def test_client_ip_ignores_spoofed_leftmost_xff_from_loopback_proxy(monkeypatch):
    """nginx appends $remote_addr; the attacker-supplied left-most value must lose."""
    monkeypatch.delenv("QINGMENG_TRUSTED_PROXIES", raising=False)
    request = _request("127.0.0.1", "1.2.3.4, 198.51.100.7")
    assert support.request_client_ip(request) == "198.51.100.7"


def test_client_ip_accepts_loopback_direct_with_no_xff(monkeypatch):
    monkeypatch.delenv("QINGMENG_TRUSTED_PROXIES", raising=False)
    assert support.request_client_ip(_request("127.0.0.1")) == "127.0.0.1"
    assert support.request_client_ip(_request("::1")) == "::1"


def test_client_ip_walks_past_additional_trusted_proxies(monkeypatch):
    monkeypatch.setenv(
        "QINGMENG_TRUSTED_PROXIES", "127.0.0.1/32, ::1/128, 10.20.0.0/16"
    )
    request = _request("127.0.0.1", "203.0.113.50, 10.20.3.4, 10.20.3.5")
    assert support.request_client_ip(request) == "203.0.113.50"


def test_client_ip_returns_peer_for_custom_untrusted_peer(monkeypatch):
    monkeypatch.setenv("QINGMENG_TRUSTED_PROXIES", "127.0.0.1/32")
    request = _request("203.0.113.9", "127.0.0.1")
    assert support.request_client_ip(request) == "203.0.113.9"


def test_client_ip_trusts_configured_docker_gateway(monkeypatch):
    """Production nginx -> docker bridge: gateway IP is the peer uvicorn sees."""
    monkeypatch.setenv("QINGMENG_TRUSTED_PROXIES", "127.0.0.1/32, 172.17.0.1/32")
    request = _request("172.17.0.1", "6.6.6.6, 203.0.113.8")
    assert support.request_client_ip(request) == "203.0.113.8"


def test_client_ip_ignores_invalid_xff_entry_and_fails_closed(monkeypatch):
    monkeypatch.delenv("QINGMENG_TRUSTED_PROXIES", raising=False)
    request = _request("127.0.0.1", "not-an-ip")
    assert support.request_client_ip(request) == "not-an-ip"


def test_client_ip_handles_ipv6_chain(monkeypatch):
    monkeypatch.delenv("QINGMENG_TRUSTED_PROXIES", raising=False)
    request = _request("::1", "[2001:db8::5], ::1")
    assert support.request_client_ip(request) == "2001:db8::5"


def test_trusted_proxy_default_is_loopback_only(monkeypatch):
    monkeypatch.delenv("QINGMENG_TRUSTED_PROXIES", raising=False)
    networks = support.trusted_proxies()
    assert len(networks) == 2
    assert all(network.is_loopback for network in networks)
    assert support.trusted_proxies_display() == "127.0.0.1/32,::1/128"


def test_invalid_trusted_proxy_entry_is_ignored(monkeypatch):
    monkeypatch.setenv("QINGMENG_TRUSTED_PROXIES", "not-an-ip, 127.0.0.1/32")
    networks = support.trusted_proxies()
    assert len(networks) == 1
    assert support._is_trusted_proxy("127.0.0.1") is True
    assert support._is_trusted_proxy("203.0.113.9") is False


def test_request_context_uses_trusted_resolution(monkeypatch):
    """End-to-end through the real app middleware: context var = resolved IP."""
    monkeypatch.delenv("QINGMENG_TRUSTED_PROXIES", raising=False)
    app = create_app()

    @app.get("/__test_client_ip")
    def _client_ip_probe():
        return {"ip": support.get_request_client_ip()}

    # The SPA catch-all is registered last by create_app(); put the probe in
    # front of it so the real route lookup reaches the handler.
    app.router.routes.insert(0, app.router.routes.pop())

    client = TestClient(app, client=("203.0.113.9", 44444))
    spoofed = client.get(
        "/__test_client_ip", headers={"X-Forwarded-For": "1.2.3.4"}
    )
    assert spoofed.status_code == 200
    assert spoofed.json() == {"ip": "203.0.113.9"}

    loopback = TestClient(app, client=("127.0.0.1", 44444))
    through_proxy = loopback.get(
        "/__test_client_ip", headers={"X-Forwarded-For": "1.2.3.4, 198.51.100.7"}
    )
    assert through_proxy.status_code == 200
    assert through_proxy.json() == {"ip": "198.51.100.7"}


@pytest.mark.parametrize(
    ("xff", "expected"),
    [
        ("127.0.0.1", "127.0.0.1"),
        ("127.0.0.1, 127.0.0.1", "127.0.0.1"),
    ],
)
def test_all_trusted_hops_fall_back_to_leftmost(monkeypatch, xff, expected):
    monkeypatch.delenv("QINGMENG_TRUSTED_PROXIES", raising=False)
    assert support.request_client_ip(_request("127.0.0.1", xff)) == expected
