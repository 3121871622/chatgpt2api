from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

from services.account_service import AccountService


def _service(accounts: dict) -> AccountService:
    service = object.__new__(AccountService)
    service._refresh_accounts_snapshot_if_stale = lambda **kwargs: None
    service._lock = threading.Lock()
    service._accounts = accounts
    return service


def _limited(token: str, restore_at=None, **extra) -> dict:
    item = {"access_token": token, "status": "限流", "restore_at": restore_at}
    item.update(extra)
    return item


def _iso(delta_seconds: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=delta_seconds)).isoformat()


def test_future_restore_at_is_skipped() -> None:
    service = _service({"tok-future": _limited("tok-future", _iso(3600))})
    assert service.list_limited_tokens() == []


def test_past_restore_at_is_rechecked() -> None:
    service = _service({"tok-past": _limited("tok-past", _iso(-60))})
    assert service.list_limited_tokens() == ["tok-past"]


def test_missing_restore_at_is_rechecked() -> None:
    service = _service({"tok-none": _limited("tok-none", None)})
    assert service.list_limited_tokens() == ["tok-none"]


def test_naive_timestamp_is_treated_as_utc() -> None:
    naive_future = (datetime.now(timezone.utc) + timedelta(hours=2)).replace(tzinfo=None).isoformat()
    naive_past = (datetime.now(timezone.utc) - timedelta(hours=2)).replace(tzinfo=None).isoformat()
    service = _service({
        "tok-nf": _limited("tok-nf", naive_future),
        "tok-np": _limited("tok-np", naive_past),
    })
    assert service.list_limited_tokens() == ["tok-np"]


def test_pending_and_non_limited_accounts_are_excluded() -> None:
    service = _service({
        "tok-pending": _limited("tok-pending", None, last_remote_check_result="pending"),
        "tok-normal": {"access_token": "tok-normal", "status": "正常"},
        "tok-ok": _limited("tok-ok", _iso(-1)),
    })
    assert service.list_limited_tokens() == ["tok-ok"]
