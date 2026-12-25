import pytest

from services.admin_auth_service import (
    AdminAuthError,
    AdminAuthService,
    normalize_admin_path,
)


def test_admin_path_normalization():
    assert normalize_admin_path("/secret-console") == "/secret-console"
    assert normalize_admin_path("secret/") == "/secret"
    with pytest.raises(AdminAuthError):
        normalize_admin_path("/login")
    with pytest.raises(AdminAuthError):
        normalize_admin_path("/api")
    with pytest.raises(AdminAuthError):
        normalize_admin_path("/")


def test_key_mode_is_default(tmp_path):
    service = AdminAuthService(tmp_path)
    view = service.view()
    assert view["mode"] == "key"
    assert view["password_login_enabled"] is False


def test_password_mode_requires_password(tmp_path):
    service = AdminAuthService(tmp_path)
    with pytest.raises(AdminAuthError):
        service.update(mode="password", username="admin")


def test_password_login_and_reset(tmp_path):
    service = AdminAuthService(tmp_path)
    service.update(mode="password", username="owner", password="secret-123", admin_path="/owner-console")
    assert service.current_admin_path() == "/owner-console"
    assert service.verify("owner", "secret-123") is not None
    assert service.verify("owner", "wrong-pass") is None
    assert service.verify("admin", "secret-123") is None

    identity = service.verify("owner", "secret-123")
    token = service.issue_session(identity)
    assert service.verify_session(token)["name"] == "owner"

    service.reset_password("new-secret-456")
    assert service.verify("owner", "secret-123") is None
    assert service.verify("owner", "new-secret-456") is not None
