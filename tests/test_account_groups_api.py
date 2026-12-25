from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api.app import create_app

TOKEN = "test-auth-key"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture(scope="module")
def client() -> TestClient:
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client


def test_account_groups_endpoint_returns_payload(client: TestClient) -> None:
    response = client.get("/api/account-groups", headers=HEADERS)
    assert response.status_code == 200
    payload = response.json()
    assert isinstance(payload.get("groups"), list)
    assert isinstance(payload.get("proxy_groups"), list)


def test_account_group_create_and_delete(client: TestClient) -> None:
    created = client.post(
        "/api/account-groups",
        headers=HEADERS,
        json={"name": "ws15-group", "notes": "test"},
    )
    assert created.status_code == 200
    group = created.json()["group"]
    assert group["name"] == "ws15-group"

    listed = client.get("/api/account-groups", headers=HEADERS)
    assert listed.status_code == 200
    assert any(item["id"] == group["id"] for item in listed.json()["groups"])

    deleted = client.delete(f"/api/account-groups/{group['id']}", headers=HEADERS)
    assert deleted.status_code == 200
