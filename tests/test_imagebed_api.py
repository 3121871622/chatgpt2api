"""HTTP-level tests for the self-hosted image bed admin endpoints.

The default test configuration has no image bed configured, so these tests
exercise authentication, response shapes and validation without touching the
network.  ``PUT`` writes are restored to disabled before the test ends because
the application database is shared by the whole test session.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api.app import create_app

TOKEN = "test-auth-key"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}
BASE = "/api/image-storage/imagebed"


@pytest.fixture(scope="module")
def client():
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client


def test_imagebed_endpoints_require_admin(client: TestClient) -> None:
    assert client.get(f"{BASE}/settings").status_code == 401
    assert client.post(f"{BASE}/test").status_code == 401
    assert client.get(f"{BASE}/usage").status_code == 401
    assert client.post(f"{BASE}/cleanup").status_code == 401
    assert client.put(f"{BASE}/settings", json={"enabled": False}).status_code == 401


def test_get_settings_default_shape(client: TestClient) -> None:
    response = client.get(f"{BASE}/settings", headers=HEADERS)
    assert response.status_code == 200
    payload = response.json()
    assert payload == {
        "enabled": False,
        "base_url": "",
        "api_path": "/GPT/api.php",
        "token": "",
        "has_token": False,
        "public_base": "",
        "max_mb": 0,
        "retention_hours": 0,
        "cleanup_interval_minutes": 60,
        "timeout_seconds": 60,
    }


def test_test_endpoint_reports_missing_configuration(client: TestClient) -> None:
    response = client.post(f"{BASE}/test", headers=HEADERS)
    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is False
    assert "域名" in payload["message"]
    assert payload["storage"] is False
    assert payload["formats"] == []


def test_usage_endpoint_reports_configuration_error(client: TestClient) -> None:
    response = client.get(f"{BASE}/usage", headers=HEADERS)
    assert response.status_code == 400
    assert "域名" in response.json()["detail"]["error"]


def test_cleanup_endpoint_requires_imagebed_mode(client: TestClient) -> None:
    response = client.post(f"{BASE}/cleanup", headers=HEADERS)
    assert response.status_code == 400
    assert "未启用" in response.json()["detail"]["error"]


def test_put_settings_rejects_invalid_ranges(client: TestClient) -> None:
    invalid_interval = client.put(
        f"{BASE}/settings",
        headers=HEADERS,
        json={"cleanup_interval_minutes": 1},
    )
    assert invalid_interval.status_code == 422
    invalid_timeout = client.put(
        f"{BASE}/settings",
        headers=HEADERS,
        json={"timeout_seconds": 1},
    )
    assert invalid_timeout.status_code == 422


def test_put_settings_validates_required_fields(client: TestClient) -> None:
    response = client.put(
        f"{BASE}/settings",
        headers=HEADERS,
        json={"enabled": True, "base_url": "", "token": ""},
    )
    assert response.status_code == 400
    assert "图床域名" in response.json()["detail"]["error"]


def test_put_settings_round_trips_and_masks_token(client: TestClient) -> None:
    try:
        saved = client.put(
            f"{BASE}/settings",
            headers=HEADERS,
            json={
                "enabled": True,
                "base_url": "https://image.317ak.com",
                "api_path": "/GPT/api.php",
                "token": "api-token-value",
                "public_base": "https://cdn.317ak.com",
                "max_mb": 2048,
                "retention_hours": 72,
                "cleanup_interval_minutes": 30,
                "timeout_seconds": 45,
            },
        )
        assert saved.status_code == 200
        payload = saved.json()
        assert payload["enabled"] is True
        assert payload["base_url"] == "https://image.317ak.com"
        assert payload["api_path"] == "/GPT/api.php"
        assert payload["token"] == ""
        assert payload["has_token"] is True
        assert payload["public_base"] == "https://cdn.317ak.com"
        assert payload["max_mb"] == 2048
        assert payload["retention_hours"] == 72
        assert payload["cleanup_interval_minutes"] == 30
        assert payload["timeout_seconds"] == 45

        fetched = client.get(f"{BASE}/settings", headers=HEADERS)
        assert fetched.status_code == 200
        assert fetched.json()["enabled"] is True
        assert fetched.json()["has_token"] is True
        assert fetched.json()["token"] == ""
    finally:
        restored = client.put(
            f"{BASE}/settings",
            headers=HEADERS,
            json={"enabled": False, "clear_token": True},
        )
        assert restored.status_code == 200
        assert restored.json()["enabled"] is False
        assert restored.json()["has_token"] is False


def test_dashboard_contract_accepts_imagebed_mode() -> None:
    from api.dashboard_contract import DashboardImageStorageView

    view = DashboardImageStorageView(
        enabled=True,
        mode="imagebed",
        status="not_checked",
        available=None,
        image_count=None,
        image_size_bytes=None,
    )
    assert view.mode == "imagebed"
