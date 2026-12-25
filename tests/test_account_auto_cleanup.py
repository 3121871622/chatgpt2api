"""Automatic strict dead-account cleanup (AT+RT both invalid).

2026-11-28: three revocation waves (71 / 90 / 70 dead rows) needed a manual run
of ``POST /api/accounts/credential-cleanup`` because the lifecycle watcher's
verification only retires a couple of accounts per cycle.  These tests pin the
service method and the scheduler that now replays the strict deletion.
"""
from __future__ import annotations

import base64
import json
import threading
import time

from services.account_cleanup_service import (
    run_strict_cleanup_once,
    start_account_cleanup_scheduler,
)


def _jwt(expires_in: int, *, subject: str = "") -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
    now = int(time.time())
    payload = base64.urlsafe_b64encode(
        json.dumps({"iat": now, "exp": now + expires_in, "sub": subject}).encode()
    ).decode().rstrip("=")
    return f"{header}.{payload}.signature"


def _dead_account(index: int) -> dict:
    return {
        "access_token": _jwt(-3600, subject=f"dead-{index}"),
        "management_id": f"acct_dead_{index}",
        "status": "正常",
        "refresh_token": f"rt-{index}",
        "refresh_token_invalid_at": "2026-11-28T00:00:00Z",
    }


def _live_account(index: int) -> dict:
    return {
        "access_token": _jwt(3600, subject=f"live-{index}"),
        "management_id": f"acct_live_{index}",
        "status": "正常",
        "refresh_token": f"rt-live-{index}",
    }


class _CleanupShell:
    """AccountService shell: read-only records plus a recording delete."""

    def __init__(self, records: list[dict]) -> None:
        self.records = records
        self.deleted: list[list[str]] = []

    def iter_account_records(self):
        return iter(self.records)

    def scan_credential_cleanup_candidates(self, limit: int = 5000):
        from services.account_service import AccountService

        shell = object.__new__(AccountService)
        shell.iter_account_records = lambda: iter(self.records)
        shell._now = lambda: "2026-11-28 12:00:00"
        return shell.scan_credential_cleanup_candidates(limit=limit)

    def _credential_projection(self, account: dict):
        from services.account_service import AccountService

        shell = object.__new__(AccountService)
        return shell._credential_projection(account)

    def delete_accounts(self, tokens, return_items: bool = False):
        self.deleted.append(list(tokens))
        return {"removed": len(tokens), "missing_tokens": []}


def _service_with_dead(dead: int, live: int = 3) -> _CleanupShell:
    records = [_live_account(index) for index in range(live)]
    records.extend(_dead_account(index) for index in range(dead))
    return _CleanupShell(records)


def test_auto_cleanup_skips_below_threshold():
    service = _service_with_dead(dead=3)

    result = service_auto_cleanup(service, min_candidates=20)

    assert result["candidates"] == 3
    assert result["removed"] == 0
    assert result["skipped"] is True
    assert service.deleted == []


def test_auto_cleanup_removes_strict_dead_accounts():
    service = _service_with_dead(dead=25, live=2)

    result = service_auto_cleanup(service, min_candidates=20)

    assert result["candidates"] == 25
    assert result["removed"] == 25
    assert len(service.deleted) == 1
    assert len(service.deleted[0]) == 25
    live_tokens = {record["access_token"] for record in service.records[:2]}
    assert not (set(service.deleted[0]) & live_tokens)


def service_auto_cleanup(service: _CleanupShell, *, min_candidates: int):
    from services.account_service import AccountService

    shell = object.__new__(AccountService)
    shell.iter_account_records = service.iter_account_records
    shell.scan_credential_cleanup_candidates = service.scan_credential_cleanup_candidates
    shell.delete_accounts = service.delete_accounts
    return AccountService.auto_cleanup_strict_credentials(
        shell,
        min_candidates=min_candidates,
    )


def test_run_strict_cleanup_once_swallows_errors():
    class _Boom:
        def auto_cleanup_strict_credentials(self, **_kwargs):
            raise RuntimeError("storage offline")

    result = run_strict_cleanup_once(_Boom())

    assert result["removed"] == 0
    assert "storage offline" in result["error"]


def test_scheduler_runs_and_stops():
    calls: list[int] = []

    class _Service:
        def auto_cleanup_strict_credentials(self, *, min_candidates: int):
            calls.append(min_candidates)
            return {"candidates": 0, "removed": 0, "skipped": True}

    stop_event = threading.Event()
    thread = start_account_cleanup_scheduler(
        stop_event,
        interval_secs=60,
        startup_delay_secs=0,
        min_candidates=7,
        service=_Service(),
    )
    deadline = time.monotonic() + 5
    while not calls and time.monotonic() < deadline:
        time.sleep(0.02)
    stop_event.set()
    thread.join(timeout=5)

    assert calls == [7]
    assert not thread.is_alive()
