"""S-08 security headers + S-13 default-docs shutdown."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api import public_status
from api.app import create_app

ADMIN_HEADERS = {"Authorization": "Bearer test-auth-key"}


def test_docs_are_off_by_default(monkeypatch):
    monkeypatch.delenv("QINGMENG_ENABLE_API_DOCS", raising=False)
    app = create_app()
    assert app.openapi_url is None
    assert app.docs_url is None
    assert app.redoc_url is None
    paths = {getattr(route, "path", "") for route in app.routes}
    assert "/openapi.json" not in paths
    assert "/docs" not in paths
    assert "/redoc" not in paths
    client = TestClient(app)
    for path in ("/openapi.json", "/docs", "/redoc"):
        assert client.get(path).status_code == 404, path


def test_admin_api_docs_still_works_when_public_docs_are_off(monkeypatch):
    monkeypatch.delenv("QINGMENG_ENABLE_API_DOCS", raising=False)
    app = create_app()
    # The admin reference is built from app.openapi(), not the disabled route.
    schema = app.openapi()
    assert "/v1/chat/completions" in schema["paths"]
    client = TestClient(app)
    assert client.get("/api/api-docs").status_code == 401
    response = client.get("/api/api-docs", headers=ADMIN_HEADERS)
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] > 0
    assert payload["groups"]


def test_docs_can_be_reenabled_by_env(monkeypatch):
    monkeypatch.setenv("QINGMENG_ENABLE_API_DOCS", "1")
    app = create_app()
    assert app.openapi_url == "/openapi.json"
    assert app.docs_url == "/docs"
    assert app.redoc_url == "/redoc"
    client = TestClient(app)
    assert client.get("/openapi.json").status_code == 200
    assert client.get("/docs").status_code == 200
    assert client.get("/redoc").status_code == 200


@pytest.fixture(scope="module")
def client() -> TestClient:
    app = create_app()
    return TestClient(app)


def test_security_headers_on_json_api(client: TestClient):
    response = client.get("/version")
    assert response.status_code == 200
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "SAMEORIGIN"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert response.headers["permissions-policy"] == "camera=(), microphone=(), geolocation=()"


def test_csp_is_report_only_by_default(client: TestClient):
    response = client.get("/version")
    assert "content-security-policy" not in response.headers
    policy = response.headers["content-security-policy-report-only"]
    assert "default-src 'self'" in policy
    assert "object-src 'none'" in policy
    assert "frame-ancestors 'self'" in policy
    # Vue/Vite inline styles and the user-shell theme bootstrap must stay allowed.
    assert "script-src 'self' 'unsafe-inline'" in policy
    assert "style-src 'self' 'unsafe-inline'" in policy


def test_csp_mode_can_be_off_or_enforced(client: TestClient, monkeypatch):
    monkeypatch.setenv("QINGMENG_CSP_MODE", "enforce")
    enforced = client.get("/version")
    assert "content-security-policy" in enforced.headers
    assert "content-security-policy-report-only" not in enforced.headers
    assert "default-src 'self'" in enforced.headers["content-security-policy"]

    monkeypatch.setenv("QINGMENG_CSP_MODE", "off")
    off = client.get("/version")
    assert "content-security-policy" not in off.headers
    assert "content-security-policy-report-only" not in off.headers
    # The plain security headers are independent of the CSP toggle.
    assert off.headers["x-content-type-options"] == "nosniff"


def test_existing_status_csp_is_not_overwritten(client: TestClient):
    response = client.get("/status")
    assert response.status_code == 200
    assert (
        response.headers["content-security-policy"]
        == public_status.STATUS_PAGE_HEADERS["Content-Security-Policy"]
    )
    assert "content-security-policy-report-only" not in response.headers
    assert response.headers["x-content-type-options"] == "nosniff"


def test_security_headers_on_error_responses(client: TestClient):
    response = client.get("/api/user/assets")
    assert response.status_code == 401
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "SAMEORIGIN"
