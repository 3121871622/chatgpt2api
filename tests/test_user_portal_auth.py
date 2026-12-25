"""User portal account/session/profile/key tests (task-17)."""
from __future__ import annotations

import json
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.user_admin as user_admin_api
import api.user_portal as user_portal_api
import services.user_portal_service as portal_module
from services.admin_auth_service import admin_auth_service
from services.auth_service import auth_service
from services.config import config
from services.user_portal_service import (
    UserPortalService,
    UserPortalError,
    hash_password,
    normalize_portal_path,
    paths_overlap,
    verify_password,
)


ADMIN_PATH = "/ops-console"


@pytest.fixture
def svc(tmp_path, monkeypatch):
    service = UserPortalService(
        data_dir=tmp_path,
        database_url=f"sqlite:///{(tmp_path / 'portal.db').as_posix()}",
        password_iterations=10_000,
    )
    monkeypatch.setattr(portal_module, "user_portal_service", service)
    monkeypatch.setattr(admin_auth_service, "current_admin_path", lambda: ADMIN_PATH)
    return service


@pytest.fixture
def app(svc):
    application = FastAPI()
    application.include_router(user_portal_api.create_router())
    application.include_router(user_admin_api.create_router())
    return application


@pytest.fixture
def client(app):
    return TestClient(app)


def _register(client, email: str, password: str = "secret-123", display_name: str | None = None) -> dict:
    payload = {"email": email, "password": password}
    if display_name is not None:
        payload["display_name"] = display_name
    response = client.post("/api/user/auth/register", json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def _csrf(client) -> str:
    response = client.get("/api/user/auth/status")
    assert response.status_code == 200
    data = response.json()
    assert data["authenticated"] is True
    return data["csrf_token"]


# ---------------------------------------------------------------- primitives


def test_password_hash_is_pbkdf2_and_verifies():
    encoded = hash_password("correct horse battery", iterations=10_000)
    assert encoded.startswith("pbkdf2_sha256$10000$")
    assert "correct horse battery" not in encoded
    assert verify_password("correct horse battery", encoded) is True
    assert verify_password("wrong password", encoded) is False
    assert verify_password("x", "not-a-hash") is False
    another = hash_password("correct horse battery", iterations=10_000)
    assert another != encoded


def test_portal_path_normalization_and_overlap():
    assert normalize_portal_path("user") == "/user"
    assert normalize_portal_path("/members/") == "/members"
    assert normalize_portal_path("/a/b") == "/a/b"
    for bad in ("", "/", "/api", "/api/user", "/login", "/status", "/admin-recover", "/v1", "/auth"):
        with pytest.raises(UserPortalError):
            normalize_portal_path(bad)
    for bad in ("//x", "a//b", "../x", "/evil?x=1", "/has space", "http://x"):
        with pytest.raises(UserPortalError):
            normalize_portal_path(bad)
    assert paths_overlap("/user", "/user") is True
    assert paths_overlap("/user", "/user/admin") is True
    assert paths_overlap("/user", "/user-admin") is False
    assert paths_overlap("/Admin", "/admin") is True
    assert paths_overlap("", "/admin") is False


def test_default_settings_and_public_config(svc):
    settings = svc.settings()
    assert settings["path"] == "/user"
    assert settings["enabled"] is True
    assert settings["registration_enabled"] is True
    assert settings["email_verification_required"] is False
    assert 1 <= settings["session_ttl_hours"] <= 720
    assert settings["password_min_length"] >= 6
    public = svc.public_config()
    assert {
        "enabled",
        "path",
        "registration_enabled",
        "password_min_length",
        "email_verification_required",
        "email_domain_restriction_enabled",
        "email_domain_whitelist",
        "email_alias_restriction_enabled",
    }.issubset(public)
    assert svc.current_portal_path() == "/user"


def test_update_settings_persists_and_rejects_static_conflicts(svc, tmp_path):
    updated = svc.update_settings({"path": "/members", "registration_enabled": False})
    assert updated["path"] == "/members"
    assert updated["registration_enabled"] is False
    assert updated["conflict_with_admin_path"] is False
    saved = json.loads((tmp_path / "user_portal.json").read_text(encoding="utf-8"))
    assert saved["path"] == "/members"
    assert saved["registration_enabled"] is False
    assert svc.public_config()["path"] == "/members"

    with pytest.raises(UserPortalError):
        svc.update_settings({"path": "/api"})
    with pytest.raises(UserPortalError):
        svc.update_settings({"path": ADMIN_PATH})
    with pytest.raises(UserPortalError):
        svc.update_settings({"path": f"{ADMIN_PATH}/sub"})
    with pytest.raises(UserPortalError):
        svc.update_settings({"path": "/abcdef/../x"})
    # A sibling that is only a string prefix is not a path prefix.
    assert svc.update_settings({"path": f"{ADMIN_PATH}-user"})["path"] == f"{ADMIN_PATH}-user"


def test_conflicting_path_is_not_served_and_can_be_disabled(svc, monkeypatch):
    monkeypatch.setattr(admin_auth_service, "current_admin_path", lambda: "/user")
    assert svc.current_portal_path() == ""
    assert svc.settings_view()["conflict_with_admin_path"] is True
    # Turning the portal off with the collision present must stay possible.
    updated = svc.update_settings({"enabled": False})
    assert updated["enabled"] is False
    with pytest.raises(UserPortalError):
        svc.update_settings({"enabled": True})
    assert svc.current_portal_path() == ""


def test_public_config_endpoint(client):
    response = client.get("/api/user/auth/config")
    assert response.status_code == 200
    payload = response.json()
    assert {
        "enabled",
        "path",
        "registration_enabled",
        "password_min_length",
        "email_verification_required",
    }.issubset(payload)
    assert "captcha" in payload


def test_session_cookie_is_secure_over_https(app):
    https_client = TestClient(app, base_url="https://testserver")
    response = https_client.post(
        "/api/user/auth/register",
        json={"email": "https-cookie@example.com", "password": "secret-123"},
    )
    assert response.status_code == 200, response.text
    header = response.headers.get("set-cookie", "").lower()
    assert "secure" in header
    assert "httponly" in header
    assert "samesite=lax" in header
    assert "path=/" in header


# --------------------------------------------------------------- auth flows


def test_register_login_status_logout_and_profile(client, svc):
    payload = _register(client, "Alice@Example.com ", display_name="Alice")
    user = payload["user"]
    assert user["email"] == "alice@example.com"
    assert user["display_name"] == "Alice"
    assert user["status"] == "active"
    assert user["group_id"] is None
    assert payload["csrf_token"]
    cookie = client.cookies.get("qm_user_session")
    assert cookie
    status = client.get("/api/user/auth/status")
    assert status.status_code == 200
    status_data = status.json()
    assert status_data["authenticated"] is True
    assert status_data["user"]["id"] == user["id"]
    assert status_data["csrf_token"] == payload["csrf_token"]

    # CSRF required for mutations.
    no_csrf = client.patch("/api/user/profile", json={"display_name": "Nope"})
    assert no_csrf.status_code == 403
    assert no_csrf.json()["detail"]["error"]
    patched = client.patch(
        "/api/user/profile",
        json={"display_name": "Alice Cooper"},
        headers={"X-CSRF-Token": payload["csrf_token"]},
    )
    assert patched.status_code == 200
    assert patched.json()["user"]["display_name"] == "Alice Cooper"
    assert client.get("/api/user/profile").json()["user"]["display_name"] == "Alice Cooper"

    denied_logout = client.post("/api/user/auth/logout")
    assert denied_logout.status_code == 403
    assert client.get("/api/user/auth/status").json()["authenticated"] is True
    logged_out = client.post(
        "/api/user/auth/logout",
        headers={"X-CSRF-Token": payload["csrf_token"]},
    )
    assert logged_out.status_code == 200
    assert client.get("/api/user/auth/status").json() == {"authenticated": False}

    bad = client.post("/api/user/auth/login", json={"email": "alice@example.com", "password": "wrong"})
    assert bad.status_code == 401
    assert "error" in bad.json()["detail"]
    good = client.post("/api/user/auth/login", json={"email": "ALICE@example.com", "password": "secret-123"})
    assert good.status_code == 200
    assert good.json()["user"]["id"] == user["id"]
    set_cookie_header = good.headers.get("set-cookie", "").lower()
    assert "httponly" in set_cookie_header
    assert "samesite=lax" in set_cookie_header
    assert "path=/" in set_cookie_header
    # Session token is never returned in JSON.
    assert "qm_user_session" not in good.text
    assert "session_token" not in good.text
    assert "csrf_token" in good.json()


def test_duplicate_registration_and_validation(client):
    _register(client, "Bob@example.com")
    other = TestClient(client.app)
    duplicate = other.post(
        "/api/user/auth/register",
        json={"email": "bob@example.com", "password": "secret-123"},
    )
    assert duplicate.status_code == 400
    assert duplicate.json()["detail"]["error"]
    short = other.post(
        "/api/user/auth/register",
        json={"email": "short@example.com", "password": "x"},
    )
    assert short.status_code == 400
    invalid = other.post(
        "/api/user/auth/register",
        json={"email": "not-an-email", "password": "secret-123"},
    )
    assert invalid.status_code == 400


def test_registration_can_be_disabled_and_email_verification_waits(client, svc):
    svc.update_settings({"registration_enabled": False})
    disabled = client.post(
        "/api/user/auth/register",
        json={"email": "closed@example.com", "password": "secret-123"},
    )
    assert disabled.status_code == 400
    assert disabled.json()["detail"]["error"]

    svc.update_settings(
        {"registration_enabled": True, "email_verification_required": True}
    )
    response = client.post(
        "/api/user/auth/register",
        json={"email": "pending@example.com", "password": "secret-123"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["pending"] is True
    assert data["user"]["status"] == "pending"
    assert "csrf_token" not in data
    assert data["user"]["email"] == "pending@example.com"
    login = client.post(
        "/api/user/auth/login",
        json={"email": "pending@example.com", "password": "secret-123"},
    )
    assert login.status_code == 401


def test_disabled_portal_blocks_login(client, svc):
    # Registration must be closed even before the disabled check on login.
    _register(client, "enabled-then-disabled@example.com")
    client.post(
        "/api/user/auth/logout",
        headers={"X-CSRF-Token": client.get("/api/user/auth/status").json()["csrf_token"]},
    )
    svc.update_settings({"enabled": False})
    login = client.post(
        "/api/user/auth/login",
        json={"email": "enabled-then-disabled@example.com", "password": "secret-123"},
    )
    assert login.status_code == 403


# ------------------------------------------------------- session boundaries


def test_bearer_tokens_are_not_portal_credentials(client, svc):
    headers = {"Authorization": f"Bearer {config.auth_key}"}
    assert client.get("/api/user/profile", headers=headers).status_code == 401
    assert client.get("/api/user/keys", headers=headers).status_code == 401
    assert client.get("/api/user/auth/status", headers=headers).json() == {"authenticated": False}
    # A user-role auth key is also not a portal login.
    item, legacy_raw = auth_service.create_key(role="user", name=f"legacy-{uuid.uuid4().hex[:8]}")
    try:
        legacy_headers = {"Authorization": f"Bearer {legacy_raw}"}
        assert client.get("/api/user/profile", headers=legacy_headers).status_code == 401
    finally:
        auth_service.delete_key(str(item["id"]), role="user")


def test_tampered_and_expired_session(client, svc):
    user, _ = svc.register_user("expire@example.com", "secret-123")
    token, csrf, _ = svc.create_session(user["id"])
    client.cookies.set("qm_user_session", token)
    assert client.get("/api/user/auth/status").json()["authenticated"] is True

    client.cookies.set("qm_user_session", token + "x")
    assert client.get("/api/user/auth/status").json() == {"authenticated": False}
    client.cookies.set("qm_user_session", token)
    assert client.get("/api/user/auth/status").json()["authenticated"] is True

    from sqlalchemy import select

    from services.storage.user_center_models import UserAccountModel, UserSessionModel

    with svc.Session() as db:
        session = db.scalar(select(UserSessionModel).where(UserSessionModel.user_id == user["id"]))
        assert session is not None
        session.expires_at = "2000-01-01 00:00:00"
        db.commit()
    assert client.get("/api/user/auth/status").json() == {"authenticated": False}

    with svc.Session() as db:
        account = db.get(UserAccountModel, user["id"])
        assert account is not None
        assert account.password_hash != "secret-123"
        assert account.password_hash.startswith("pbkdf2_sha256$")
        account.status = "disabled"
        db.commit()
    assert svc.authenticate("expire@example.com", "secret-123") is None


# --------------------------------------------------------------- user keys


def test_user_keys_are_owner_scoped_and_never_reveal_raw(client, app, svc):
    alice = _register(client, "keys-alice@example.com")
    bob_client = TestClient(app)
    bob = _register(bob_client, "keys-bob@example.com")
    alice_csrf = alice["csrf_token"]
    bob_csrf = bob["csrf_token"]
    key_name = f"alice-key-{uuid.uuid4().hex[:8]}"
    created = client.post(
        "/api/user/keys",
        json={"name": key_name},
        headers={"X-CSRF-Token": alice_csrf},
    )
    assert created.status_code == 200, created.text
    created_data = created.json()
    raw_key = created_data["raw_key"]
    key_id = created_data["item"]["id"]
    assert raw_key.startswith("sk-")
    assert created_data["item"]["name"] == key_name
    assert created_data["item"]["key_prefix"].startswith("sk-")
    assert "raw_key" not in created_data["item"]

    listing = client.get("/api/user/keys")
    assert listing.status_code == 200
    items = listing.json()["items"]
    assert [item["id"] for item in items] == [key_id]
    assert set(items[0]) == {
        "id",
        "name",
        "created_at",
        "last_used_at",
            "enabled",
            "expires_at",
            "key_prefix",
            "image_daily_limit",
            "image_monthly_limit",
            "image_daily_used",
        "image_monthly_used",
        "model_limits",
        "quota_cents",
        "quota_used_cents",
        "allowed_ips",
    }
    assert "raw_key" not in listing.text

    # Bob cannot see, rename or delete Alice's key.
    assert bob_client.get("/api/user/keys").json()["items"] == []
    assert bob_client.delete(
        f"/api/user/keys/{key_id}", headers={"X-CSRF-Token": bob_csrf}
    ).status_code == 404
    assert bob_client.patch(
        f"/api/user/keys/{key_id}",
        json={"name": "stolen"},
        headers={"X-CSRF-Token": bob_csrf},
    ).status_code == 404
    assert client.get("/api/user/keys").json()["items"][0]["name"] == key_name

    # Missing CSRF is rejected before touching the key.
    assert client.patch(
        f"/api/user/keys/{key_id}", json={"name": "renamed"}
    ).status_code == 403
    renamed = client.patch(
        f"/api/user/keys/{key_id}",
        json={"name": f"renamed-{uuid.uuid4().hex[:6]}"},
        headers={"X-CSRF-Token": alice_csrf},
    )
    assert renamed.status_code == 200
    assert renamed.json()["item"]["name"].startswith("renamed-")
    toggled = client.patch(
        f"/api/user/keys/{key_id}",
        json={"enabled": False},
        headers={"X-CSRF-Token": alice_csrf},
    )
    assert toggled.json()["item"]["enabled"] is False

    # A legacy/admin-issued key without owner_user_id is invisible in the portal.
    legacy_name = f"unowned-{uuid.uuid4().hex[:8]}"
    legacy_item, _legacy_raw = auth_service.create_key(role="user", name=legacy_name)
    try:
        current_items = client.get("/api/user/keys").json()["items"]
        assert [item["id"] for item in current_items] == [key_id]
        assert all(item["id"] != legacy_item["id"] for item in current_items)
    finally:
        auth_service.delete_key(str(legacy_item["id"]), role="user")

    deleted = client.delete(
        f"/api/user/keys/{key_id}", headers={"X-CSRF-Token": alice_csrf}
    )
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted_id": key_id}
    assert client.get("/api/user/keys").json()["items"] == []
    # Deleted keys no longer authenticate against auth_service.
    assert auth_service.authenticate(raw_key) is None


# ------------------------------------------------- key name scope (1.9.90)


def test_user_key_names_are_unique_per_owner_but_can_repeat_across_users(client, app):
    alice = _register(client, "name-scope-alice@example.com")
    bob_client = TestClient(app)
    bob = _register(bob_client, "name-scope-bob@example.com")
    shared_name = f"测试-{uuid.uuid4().hex[:8]}"

    first = client.post(
        "/api/user/keys",
        json={"name": shared_name},
        headers={"X-CSRF-Token": alice["csrf_token"]},
    )
    assert first.status_code == 200, first.text

    # Another account may use the same display name in its own namespace.
    other = bob_client.post(
        "/api/user/keys",
        json={"name": shared_name},
        headers={"X-CSRF-Token": bob["csrf_token"]},
    )
    assert other.status_code == 200, other.text

    # Within one account the name is still unique, on create and on rename.
    duplicate = client.post(
        "/api/user/keys",
        json={"name": shared_name},
        headers={"X-CSRF-Token": alice["csrf_token"]},
    )
    assert duplicate.status_code == 400
    assert "名称" in duplicate.json()["detail"]["error"]

    second_id = bob_client.post(
        "/api/user/keys",
        json={"name": f"second-{uuid.uuid4().hex[:8]}"},
        headers={"X-CSRF-Token": bob["csrf_token"]},
    ).json()["item"]["id"]
    renamed = bob_client.patch(
        f"/api/user/keys/{second_id}",
        json={"name": shared_name},
        headers={"X-CSRF-Token": bob["csrf_token"]},
    )
    assert renamed.status_code == 400

    # Alice can also rename into a name Bob owns, as long as it is absent in
    # her own namespace.
    alice_id = first.json()["item"]["id"]
    alice_bob_name = bob_client.post(
        "/api/user/keys",
        json={"name": f"bob-only-{uuid.uuid4().hex[:8]}"},
        headers={"X-CSRF-Token": bob["csrf_token"]},
    ).json()["item"]["name"]
    switched = client.patch(
        f"/api/user/keys/{alice_id}",
        json={"name": alice_bob_name},
        headers={"X-CSRF-Token": alice["csrf_token"]},
    )
    assert switched.status_code == 200, switched.text


# ----------------------------------------------------------- admin settings


def test_admin_portal_settings_requires_admin_and_validates(client):
    assert client.get("/api/admin/user-portal-settings").status_code == 401
    assert client.put(
        "/api/admin/user-portal-settings", json={"enabled": False}
    ).status_code == 401
    headers = {"Authorization": f"Bearer {config.auth_key}"}
    status = client.get("/api/admin/user-portal-settings", headers=headers)
    assert status.status_code == 200
    view = status.json()
    assert view["path"] == "/user"
    assert view["enabled"] is True
    assert view["conflict_with_admin_path"] is False
    assert "updated_at" in view

    reserved = client.put(
        "/api/admin/user-portal-settings",
        json={"path": "/api"},
        headers=headers,
    )
    assert reserved.status_code == 400
    assert reserved.json()["detail"]["error"]

    conflict = client.put(
        "/api/admin/user-portal-settings",
        json={"path": ADMIN_PATH},
        headers=headers,
    )
    assert conflict.status_code == 400

    saved = client.put(
        "/api/admin/user-portal-settings",
        json={"path": "/members", "registration_enabled": False, "session_ttl_hours": 24},
        headers=headers,
    )
    assert saved.status_code == 200, saved.text
    saved_view = saved.json()
    assert saved_view["path"] == "/members"
    assert saved_view["registration_enabled"] is False
    assert saved_view["session_ttl_hours"] == 24
    public = client.get("/api/user/auth/config").json()
    assert public["path"] == "/members"
    assert public["registration_enabled"] is False


def test_user_key_expiry_create_patch_clear_and_enforce(client):
    from datetime import datetime, timedelta, timezone

    data = _register(client, "key-expiry@example.com")
    csrf = data["csrf_token"]
    future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    created = client.post(
        "/api/user/keys",
        headers={"X-CSRF-Token": csrf},
        json={"name": "expiring-key", "expires_at": future},
    )
    assert created.status_code == 200, created.text
    item = created.json()["item"]
    raw_key = created.json()["raw_key"]
    assert item["expires_at"]
    assert auth_service.authenticate(raw_key) is not None

    extended = client.patch(
        f"/api/user/keys/{item['id']}",
        headers={"X-CSRF-Token": csrf},
        json={"expires_at": future},
    )
    assert extended.status_code == 200, extended.text
    assert extended.json()["item"]["expires_at"] == item["expires_at"]

    cleared = client.patch(
        f"/api/user/keys/{item['id']}",
        headers={"X-CSRF-Token": csrf},
        json={"expires_at": None},
    )
    assert cleared.status_code == 200, cleared.text
    assert not cleared.json()["item"]["expires_at"]

    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    rejected = client.patch(
        f"/api/user/keys/{item['id']}",
        headers={"X-CSRF-Token": csrf},
        json={"expires_at": past},
    )
    assert rejected.status_code == 400
    invalid = client.patch(
        f"/api/user/keys/{item['id']}",
        headers={"X-CSRF-Token": csrf},
        json={"expires_at": "not-a-date"},
    )
    assert invalid.status_code == 400

    # The global auth path rejects a key once it is actually expired.
    assert auth_service.update_key(item["id"], {"expires_at": past}, role="user") is not None
    assert auth_service.authenticate(raw_key) is None
