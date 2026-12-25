from services.auth_service import AuthService
from services.storage.database_storage import DatabaseStorageBackend


def _service(tmp_path) -> AuthService:
    return AuthService(DatabaseStorageBackend(f"sqlite:///{(tmp_path / 'auth.db').as_posix()}"))


def test_daily_image_limit_is_enforced_and_persisted(tmp_path):
    service = _service(tmp_path)
    item, _raw = service.create_key(
        role="user",
        name="limit-test",
        image_daily_limit=2,
    )
    key_id = str(item["id"])
    assert service.reserve_image_quota(key_id, 1, request_id="req-1", model="gpt-image-2.6")[0] is True
    assert service.reserve_image_quota(key_id, 1)[0] is True
    allowed, reason = service.reserve_image_quota(key_id, 1)
    assert allowed is False
    assert "daily image limit" in reason

    usage = service.get_key_usage(key_id)
    assert usage is not None
    assert usage["events"][0]["request_id"] == "req-1"
    assert usage["events"][0]["action"] == "reserve"

    service.refund_image_quota(key_id, 1)
    assert service.reserve_image_quota(key_id, 1)[0] is True


def test_monthly_image_limit_is_enforced(tmp_path):
    service = _service(tmp_path)
    item, _raw = service.create_key(
        role="user",
        name="monthly-test",
        image_monthly_limit=1,
    )
    key_id = str(item["id"])
    assert service.reserve_image_quota(key_id, 1)[0] is True
    allowed, reason = service.reserve_image_quota(key_id, 1)
    assert allowed is False
    assert "monthly image limit" in reason


def test_disabled_key_cannot_reserve_quota(tmp_path):
    service = _service(tmp_path)
    item, _raw = service.create_key(role="user", name="disabled-test")
    key_id = str(item["id"])
    service.update_key(key_id, {"enabled": False}, role="user")
    allowed, reason = service.reserve_image_quota(key_id, 1)
    assert allowed is False
    assert reason == "key disabled"


def test_user_key_secret_can_be_revealed_and_is_rotated(tmp_path):
    service = _service(tmp_path)
    item, raw_key = service.create_key(role="user", name="reveal-test")
    key_id = str(item["id"])
    assert item["key_available"] is True
    assert service.get_key_secret(key_id, role="user") == raw_key
    assert service.get_key_secret(key_id, role="admin") is None

    # The regular list projection stays secret-free; only the explicit reveal
    # method returns the raw value.
    listed = service.list_keys(role="user")
    assert all(raw_key not in str(entry) for entry in listed)
    assert listed[0]["key_available"] is True

    new_raw = "sk-custom-visible-key-123456"
    updated = service.update_key(key_id, {"key": new_raw}, role="user")
    assert updated is not None
    assert updated["key_available"] is True
    assert service.get_key_secret(key_id, role="user") == new_raw
    assert service.authenticate(raw_key) is None
    assert service.authenticate(new_raw) is not None

    # A fresh service reads the encrypted copy back from the same database.
    restarted = _service(tmp_path)
    assert restarted.get_key_secret(key_id, role="user") == new_raw
