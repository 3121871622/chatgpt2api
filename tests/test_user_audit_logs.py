"""User-facing audit log tests (1.9.97)."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.user_growth as user_growth_api
import api.user_portal as user_portal_api
import services.user_portal_service as portal_module
from services.user_portal_service import UserPortalService


def test_user_audit_log_lists_own_login_and_key_actions(tmp_path, monkeypatch):
    service = UserPortalService(
        data_dir=tmp_path,
        database_url=f"sqlite:///{(tmp_path / 'audit.db').as_posix()}",
        password_iterations=10_000,
    )
    monkeypatch.setattr(portal_module, "user_portal_service", service)
    app = FastAPI()
    app.include_router(user_portal_api.create_router())
    app.include_router(user_growth_api.create_router())
    client = TestClient(app)
    registered = client.post(
        "/api/user/auth/register",
        json={"email": "audit@example.test", "password": "secret-123"},
    )
    assert registered.status_code == 200, registered.text
    csrf = client.get("/api/user/auth/status").json()["csrf_token"]
    headers = {"X-CSRF-Token": csrf}
    created = client.post("/api/user/keys", headers=headers, json={"name": "audit-key"})
    assert created.status_code == 200, created.text
    key_id = created.json()["item"]["id"]
    assert client.patch(
        f"/api/user/keys/{key_id}", headers=headers, json={"name": "audit-key-2"}
    ).status_code == 200
    assert client.post("/api/user/auth/logout", headers=headers).status_code == 200
    assert client.post(
        "/api/user/auth/login",
        json={"email": "audit@example.test", "password": "secret-123"},
    ).status_code == 200

    response = client.get("/api/user/audit-logs")
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    actions = [item["action"] for item in items]
    assert "user.register" in actions
    assert "user.login" in actions
    assert "user.logout" in actions
    assert "user.key_create" in actions
    assert "user.key_update" in actions
    key_event = next(item for item in items if item["action"] == "user.key_create")
    assert key_event["target_id"] == key_id
    assert "audit-key" in key_event["summary"]
