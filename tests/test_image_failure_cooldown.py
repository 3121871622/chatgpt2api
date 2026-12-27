import threading
import time

from services.account_service import account_service


def _account(**extra):
    base = {
        "status": "正常",
        "quota": 10,
        "access_token": "test-token",
        "refresh_token": "test-refresh",
    }
    base.update(extra)
    return base


def test_failed_image_account_is_skipped_until_cooldown_expires():
    now = time.time()
    assert not account_service._is_image_account_available(
        _account(image_fail_until_ts=now + 60)
    )
    assert account_service._is_image_account_available(
        _account(image_fail_until_ts=now - 60)
    )


def test_note_image_failure_sets_cooldown(monkeypatch):
    account = _account()
    monkeypatch.setattr(account_service, "_accounts", {"test-token": account})
    monkeypatch.setattr(account_service, "_lock", threading.RLock())
    monkeypatch.setattr(account_service, "_save_account_row_locked", lambda token: None)
    assert account_service.note_image_generation_failure("test-token", "no_image_generated")
    assert account["image_fail_until_ts"] > time.time()
    assert account["last_image_failure"] == "no_image_generated"


def test_note_quota_exhaustion_sets_cooldown(monkeypatch):
    account = _account()
    monkeypatch.setattr(account_service, "_accounts", {"test-token": account})
    monkeypatch.setattr(account_service, "_lock", threading.RLock())
    monkeypatch.setattr(account_service, "_save_account_row_locked", lambda token: None)
    assert account_service.note_image_generation_failure("test-token", "image_quota_exhausted")
    assert account["image_fail_until_ts"] > time.time()
    assert account["last_image_failure"] == "image_quota_exhausted"
    assert account["quota"] == 0
    assert account["image_quota_unknown"] is False
    assert not account_service._is_image_account_available(account)
