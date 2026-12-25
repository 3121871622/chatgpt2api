"""1.1.8 regression guards for image-account selection.

The release made ``get_available_access_token`` reuse a recent successful
``/me`` result instead of calling upstream for every candidate.  The existing
suite only covers the fresh / stale / failed tri-state; these two cases pin the
parts that would silently serve the wrong account or re-open the 20 serial
round-trips if the freshness path regressed.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from services.account_service import AccountService


def _account(**overrides):
    now = datetime.now(timezone.utc).isoformat()
    account = {
        "access_token": "tok-1",
        "status": "正常",
        "quota": 10,
        "image_quota_unknown": False,
        "last_remote_check_result": "ok",
        "last_remote_checked_at": now,
        "type": "free",
        "source_type": "web",
    }
    account.update(overrides)
    return account


def test_fresh_remote_check_window_stops_at_two_minutes() -> None:
    # 1.9.4 widened the window from 20s to 120s: with a 60s image holding the
    # account, a 20s window made every reuse pay a fresh /me round-trip.
    now = datetime.now(timezone.utc)
    inside = (now - timedelta(seconds=110)).isoformat()
    outside = (now - timedelta(seconds=130)).isoformat()

    assert AccountService._remote_check_fresh(_account(last_remote_checked_at=inside)) is True
    # Stored production rows use ``+00:00``, but imported rows may carry ``Z``.
    assert (
        AccountService._remote_check_fresh(
            _account(last_remote_checked_at=inside.replace("+00:00", "Z"))
        )
        is True
    )
    assert AccountService._remote_check_fresh(_account(last_remote_checked_at=outside)) is False


def test_fresh_remote_check_is_not_reused_for_another_plan() -> None:
    """A cached ``free`` result must not satisfy a ``plus`` image request."""
    service = object.__new__(AccountService)
    service._refresh_accounts_snapshot_if_stale = lambda **kwargs: None
    service._acquire_next_candidate_token = lambda **kwargs: "tok-1"
    service.get_account = lambda token: _account(type="free")
    service.release_image_slot = lambda token: None
    calls: list[tuple] = []

    def fake_fetch(*args, **kwargs):
        calls.append(args)
        return _account(type="plus")

    service.fetch_remote_info = fake_fetch

    token = AccountService.get_available_access_token(service, plan_type="plus")

    assert token == "tok-1"
    # The cache entry fails the plan filter, so upstream is consulted once.
    assert len(calls) == 1
