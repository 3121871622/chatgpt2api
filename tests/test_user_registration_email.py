"""Registration email-code and email-policy tests (1.9.91)."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.user_portal as user_portal_api
import services.user_email_service as email_service
import services.user_portal_service as portal_module
from services.admin_auth_service import admin_auth_service
from services.user_portal_service import UserPortalService


def _client(tmp_path, monkeypatch):
    service = UserPortalService(
        data_dir=tmp_path,
        database_url=f"sqlite:///{(tmp_path / 'portal.db').as_posix()}",
        password_iterations=10_000,
    )
    monkeypatch.setattr(portal_module, "user_portal_service", service)
    monkeypatch.setattr(admin_auth_service, "current_admin_path", lambda: "/ops-console")
    app = FastAPI()
    app.include_router(user_portal_api.create_router())
    return service, TestClient(app)


def _capture_emails(monkeypatch):
    captured: list[tuple[str, str]] = []

    def fake_send(email, code, *, background=True, purpose="register"):
        captured.append((str(email), str(code)))
        return True

    monkeypatch.setattr(email_service, "send_verification_code", fake_send)
    return captured


def test_email_code_registration_activates_account(tmp_path, monkeypatch):
    service, client = _client(tmp_path, monkeypatch)
    captured = _capture_emails(monkeypatch)
    service.update_settings({"email_verification_required": True})

    sent = client.post("/api/user/auth/email-code", json={"email": "newuser@example.test"})
    assert sent.status_code == 200, sent.text
    assert len(captured) == 1
    code = captured[0][1]

    bad = client.post(
        "/api/user/auth/register",
        json={
            "email": "newuser@example.test",
            "password": "secret-123",
            "email_code": "not-a-code",
        },
    )
    assert bad.status_code == 400

    response = client.post(
        "/api/user/auth/register",
        json={
            "email": "newuser@example.test",
            "password": "secret-123",
            "email_code": code,
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data.get("pending") is not True
    assert data["user"]["status"] == "active"
    assert data["user"]["email_verified_at"]
    assert client.get("/api/user/auth/status").json()["authenticated"] is True


def test_registration_email_domain_and_alias_restrictions(tmp_path, monkeypatch):
    service, client = _client(tmp_path, monkeypatch)
    service.update_settings(
        {
            "email_domain_restriction_enabled": True,
            "email_domain_whitelist": ["qq.com", "example.test"],
            "email_alias_restriction_enabled": True,
        }
    )
    assert service.validate_registration_email("user@example.test") == "user@example.test"
    for bad in ("user@other.test", "user+tag@qq.com", "first.last@example.test"):
        response = client.post(
            "/api/user/auth/register", json={"email": bad, "password": "secret-123"}
        )
        assert response.status_code == 400, (bad, response.text)

    missing_whitelist = client.post(
        "/api/user/auth/email-code", json={"email": "user@other.test"}
    )
    assert missing_whitelist.status_code == 400


def test_logged_in_user_can_verify_email_with_code(tmp_path, monkeypatch):
    service, client = _client(tmp_path, monkeypatch)
    captured = _capture_emails(monkeypatch)
    service.register_user("verify@example.test", "secret-123")
    login = client.post(
        "/api/user/auth/login",
        json={"email": "verify@example.test", "password": "secret-123"},
    )
    assert login.status_code == 200
    csrf = {"X-CSRF-Token": login.json().get("csrf_token", "")}
    sent = client.post("/api/user/profile/email-code", headers=csrf)
    assert sent.status_code == 200, sent.text
    assert len(captured) == 1
    confirmed = client.post(
        "/api/user/profile/verify-email", json={"code": captured[0][1]}, headers=csrf
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["user"]["email_verified_at"]
    assert client.get("/api/user/profile").json()["user"]["email_verified_at"]


def test_password_reset_email_code_changes_password_and_revokes_sessions(tmp_path, monkeypatch):
    service, client = _client(tmp_path, monkeypatch)
    captured = _capture_emails(monkeypatch)
    _user, pending = service.register_user("reset@example.test", "old-password-123")
    assert pending is False
    assert client.post(
        "/api/user/auth/login",
        json={"email": "reset@example.test", "password": "old-password-123"},
    ).status_code == 200

    unknown = client.post(
        "/api/user/auth/reset-password", json={"email": "missing@example.test"}
    )
    assert unknown.status_code == 200, unknown.text
    assert unknown.json()["sent"] is True
    assert captured == []

    requested = client.post(
        "/api/user/auth/reset-password", json={"email": "reset@example.test"}
    )
    assert requested.status_code == 200, requested.text
    assert len(captured) == 1
    code = captured[0][1]

    # A rejected password policy check must not consume the email code.
    short = client.post(
        "/api/user/auth/reset-password/confirm",
        json={"email": "reset@example.test", "code": code, "password": "123"},
    )
    assert short.status_code == 400
    assert client.get("/api/user/auth/status").json()["authenticated"] is True

    confirmed = client.post(
        "/api/user/auth/reset-password/confirm",
        json={"email": "reset@example.test", "code": code, "password": "new-password-456"},
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["success"] is True
    assert client.get("/api/user/auth/status").json()["authenticated"] is False
    assert client.post(
        "/api/user/auth/login",
        json={"email": "reset@example.test", "password": "old-password-123"},
    ).status_code == 401
    assert client.post(
        "/api/user/auth/login",
        json={"email": "reset@example.test", "password": "new-password-456"},
    ).status_code == 200

    reused = client.post(
        "/api/user/auth/reset-password/confirm",
        json={"email": "reset@example.test", "code": code, "password": "another-password-789"},
    )
    assert reused.status_code == 400
