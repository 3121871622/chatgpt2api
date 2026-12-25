import threading

from services.account_service import account_service


def _account(**extra):
    base = {
        "status": "正常",
        "quota": 10,
        "access_token": "tok-valid",
        "refresh_token": "rt-valid",
    }
    base.update(extra)
    return base


def test_total_quota_only_counts_selectable_accounts(monkeypatch):
    accounts = {
        "valid": _account(quota=10),
        "dead": _account(
            quota=99,
            last_remote_check_result="invalid",
            refresh_token_invalid_at=1,
        ),
        "pending": _account(quota=50, last_remote_check_result="pending"),
        "disabled": _account(quota=77, status="禁用"),
    }
    monkeypatch.setattr(account_service, "_accounts", accounts)
    monkeypatch.setattr(account_service, "_lock", threading.RLock())
    monkeypatch.setattr(
        account_service,
        "_refresh_accounts_snapshot_if_stale",
        lambda *args, **kwargs: None,
    )
    stats = account_service.get_stats()
    assert stats["total_quota"] == 10
