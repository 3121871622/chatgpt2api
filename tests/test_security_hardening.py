from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from services.config import _auth_key_problem

TOKEN = "test-auth-key"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture(scope="module")
def client() -> TestClient:
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client


def test_placeholder_auth_keys_are_rejected() -> None:
    assert _auth_key_problem("change-me-please")
    assert _auth_key_problem("changeme")
    assert _auth_key_problem("")


def test_short_auth_key_only_rejected_in_strict_mode(monkeypatch) -> None:
    monkeypatch.delenv("QINGMENG_STRICT_AUTH_KEY", raising=False)
    assert _auth_key_problem("abcdefgh") == ""
    monkeypatch.setenv("QINGMENG_STRICT_AUTH_KEY", "1")
    assert _auth_key_problem("abcdefgh")


def test_long_random_key_is_accepted() -> None:
    assert _auth_key_problem("a" * 48) == ""


def test_upload_requires_auth_before_body_parsing(client: TestClient) -> None:
    response = client.post(
        "/api/system/legacy-sync/upload",
        content=b"x" * 16,
        headers={"Content-Type": "application/octet-stream"},
    )
    assert response.status_code == 401


def test_oversized_upload_is_rejected_from_content_length(client: TestClient) -> None:
    response = client.post(
        "/api/system/legacy-sync/upload",
        content=b"x" * 16,
        headers={**HEADERS, "Content-Type": "application/octet-stream", "Content-Length": "3000000000"},
    )
    assert response.status_code == 413
