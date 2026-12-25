"""Secondary password / security verification tests (1.9.91)."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.user_portal as user_portal_api
import api.user_security as user_security_api
import services.user_portal_service as portal_module
from services.admin_auth_service import admin_auth_service
from services.user_portal_service import UserPortalService
from services.user_two_factor_service import _hotp, _now_counter


def _app(tmp_path, monkeypatch):
    service = UserPortalService(
        data_dir=tmp_path,
        database_url=f"sqlite:///{(tmp_path / 'portal.db').as_posix()}",
        password_iterations=10_000,
    )
    monkeypatch.setattr(portal_module, "user_portal_service", service)
    monkeypatch.setattr(admin_auth_service, "current_admin_path", lambda: "/ops-console")
    app = FastAPI()
    app.include_router(user_portal_api.create_router())
    app.include_router(user_security_api.create_router())
    return TestClient(app)


def _register(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/user/auth/register",
        json={"email": "secure@example.test", "password": "secret-123"},
    )
    assert response.status_code == 200, response.text
    csrf = client.get("/api/user/auth/status").json()["csrf_token"]
    return {"X-CSRF-Token": csrf}


def test_secondary_password_gates_key_creation_and_delete_with_one_shot_token(tmp_path, monkeypatch):
    client = _app(tmp_path, monkeypatch)
    headers = _register(client)
    assert client.get("/api/user/security/status").json()["has_secondary_password"] is False

    # Wrong login password must not set a second password.
    bad = client.post(
        "/api/user/security/secondary-password",
        headers=headers,
        json={"login_password": "not-the-login", "new_password": "654321"},
    )
    assert bad.status_code == 400

    response = client.post(
        "/api/user/security/secondary-password",
        headers=headers,
        json={"login_password": "secret-123", "new_password": "654321"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["has_secondary_password"] is True

    denied = client.post("/api/user/keys", headers=headers, json={"name": "needs-2fa"})
    assert denied.status_code == 403
    assert denied.json()["detail"]["code"] == "secondary_password_required"

    verified = client.post("/api/user/security/verify", headers=headers, json={"password": "654321"})
    assert verified.status_code == 200
    token = verified.json()["token"]

    created = client.post(
        "/api/user/keys", headers={**headers, "X-Secondary-Token": token}, json={"name": "needs-2fa"}
    )
    assert created.status_code == 200, created.text
    key_id = created.json()["item"]["id"]

    # The same verification token must not unlock a second action.
    reused = client.post(
        "/api/user/keys", headers={**headers, "X-Secondary-Token": token}, json={"name": "again"}
    )
    assert reused.status_code == 403

    deleted_without = client.delete(f"/api/user/keys/{key_id}", headers=headers)
    assert deleted_without.status_code == 403
    second = client.post("/api/user/security/verify", headers=headers, json={"password": "654321"}).json()
    deleted = client.delete(
        f"/api/user/keys/{key_id}",
        headers={**headers, "X-Secondary-Token": second["token"]},
    )
    assert deleted.status_code == 200, deleted.text


def test_secondary_password_can_be_changed_and_disabled(tmp_path, monkeypatch):
    client = _app(tmp_path, monkeypatch)
    headers = _register(client)
    client.post(
        "/api/user/security/secondary-password",
        headers=headers,
        json={"login_password": "secret-123", "new_password": "654321"},
    )
    changed = client.post(
        "/api/user/security/secondary-password",
        headers=headers,
        json={
            "login_password": "secret-123",
            "current_password": "654321",
            "new_password": "777777",
        },
    )
    assert changed.status_code == 200, changed.text
    assert client.post("/api/user/security/verify", headers=headers, json={"password": "654321"}).status_code == 400
    assert client.post("/api/user/security/verify", headers=headers, json={"password": "777777"}).status_code == 200

    disabled = client.post(
        "/api/user/security/secondary-password/disable",
        headers=headers,
        json={"login_password": "secret-123", "current_password": "777777"},
    )
    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["has_secondary_password"] is False
    assert client.post("/api/user/keys", headers=headers, json={"name": "no-gate"}).status_code == 200


def test_totp_two_factor_is_required_at_login(tmp_path, monkeypatch):
    client = _app(tmp_path, monkeypatch)
    headers = _register(client)
    setup = client.post("/api/user/security/two-factor/setup", headers=headers)
    assert setup.status_code == 200, setup.text
    secret = setup.json()["secret"]
    code = _hotp(secret, _now_counter())
    enabled = client.post(
        "/api/user/security/two-factor/enable", headers=headers, json={"code": code}
    )
    assert enabled.status_code == 200, enabled.text
    assert enabled.json()["enabled"] is True

    second_client = TestClient(client.app)
    login = second_client.post(
        "/api/user/auth/login",
        json={"email": "secure@example.test", "password": "secret-123"},
    )
    assert login.status_code == 200, login.text
    assert login.json()["requires_2fa"] is True
    challenge = login.json()["challenge_token"]
    assert second_client.get("/api/user/auth/status").json()["authenticated"] is False

    bad = second_client.post(
        "/api/user/auth/login/2fa", json={"challenge_token": challenge, "code": "000000"}
    )
    assert bad.status_code == 400
    verified = second_client.post(
        "/api/user/auth/login/2fa",
        json={"challenge_token": challenge, "code": _hotp(secret, _now_counter())},
    )
    assert verified.status_code == 200, verified.text
    assert verified.json()["user"]["email"] == "secure@example.test"
    assert second_client.get("/api/user/auth/status").json()["authenticated"] is True
    # The challenge is single-use.
    replay = second_client.post(
        "/api/user/auth/login/2fa",
        json={"challenge_token": challenge, "code": _hotp(secret, _now_counter())},
    )
    assert replay.status_code == 400


def test_change_login_password_keeps_current_session_and_revokes_others(tmp_path, monkeypatch):
    client = _app(tmp_path, monkeypatch)
    headers = _register(client)
    other = TestClient(client.app)
    assert other.post(
        "/api/user/auth/login", json={"email": "secure@example.test", "password": "secret-123"}
    ).status_code == 200
    assert other.get("/api/user/auth/status").json()["authenticated"] is True

    wrong = client.post(
        "/api/user/security/password",
        headers=headers,
        json={"current_password": "wrong-password", "new_password": "new-secret-456"},
    )
    assert wrong.status_code == 400

    changed = client.post(
        "/api/user/security/password",
        headers=headers,
        json={"current_password": "secret-123", "new_password": "new-secret-456"},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["changed"] is True
    assert changed.json()["revoked_sessions"] >= 1
    assert client.get("/api/user/auth/status").json()["authenticated"] is True
    assert other.get("/api/user/auth/status").json()["authenticated"] is False
    assert TestClient(client.app).post(
        "/api/user/auth/login", json={"email": "secure@example.test", "password": "secret-123"}
    ).status_code == 401
    assert TestClient(client.app).post(
        "/api/user/auth/login", json={"email": "secure@example.test", "password": "new-secret-456"}
    ).status_code == 200
