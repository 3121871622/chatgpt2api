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


def test_slow_stream_cooldown_excludes_account_until_expiry():
    now = time.time()
    assert not account_service._is_image_account_available(
        _account(image_slow_until_ts=now + 60)
    )
    assert account_service._is_image_account_available(
        _account(image_slow_until_ts=now - 60)
    )


def test_slow_stream_note_sets_cooldown(monkeypatch):
    account = _account()
    monkeypatch.setattr(account_service, "_accounts", {"test-token": account}, raising=False)
    monkeypatch.setattr(account_service, "_lock", __import__("threading").RLock(), raising=False)
    monkeypatch.setattr(account_service, "_save_account_row_locked", lambda token: None, raising=False)
    assert account_service.note_slow_image_stream("test-token", 60_000)
    assert account["image_slow_until_ts"] > time.time()
