from __future__ import annotations

import base64
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from services.account_service import AccountService
from services.storage.database_storage import DatabaseStorageBackend


def _token(expires_in_seconds: int) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
    payload = base64.urlsafe_b64encode(
        json.dumps({"exp": int(datetime.now(tz=timezone.utc).timestamp()) + expires_in_seconds}).encode()
    ).decode().rstrip("=")
    return f"{header}.{payload}.signature"


@pytest.fixture()
def service(tmp_path: Path) -> AccountService:
    url = f"sqlite:///{(tmp_path / 'refresh.db').as_posix()}"
    return AccountService(DatabaseStorageBackend(url))


def test_refresh_token_reused_is_terminal() -> None:
    assert AccountService._is_terminal_refresh_error(401, "refresh_token_reused", "")
    assert AccountService._is_terminal_refresh_error(400, "", "Refresh token has already been used")
    # Transient failures stay retryable.
    assert not AccountService._is_terminal_refresh_error(429, "rate_limited", "")
    assert not AccountService._is_terminal_refresh_error(502, "bad_gateway", "")


def test_expiring_scan_skips_backed_off_account(service: AccountService) -> None:
    token = _token(60)  # expires within the refresh skew
    service.add_accounts([token], return_items=False)
    with service._lock:
        account = dict(service._accounts[token])
        account["refresh_token"] = "rt-123"
        account["last_token_refresh_error_at"] = datetime.now(tz=timezone.utc).isoformat()
        service._accounts[token] = account

    assert token not in service.list_expiring_access_tokens()

    with service._lock:
        account = dict(service._accounts[token])
        account["last_token_refresh_error_at"] = (
            datetime.now(tz=timezone.utc) - timedelta(hours=2)
        ).isoformat()
        service._accounts[token] = account

    assert token in service.list_expiring_access_tokens()


def test_expiring_scan_skips_terminal_refresh_tokens(service: AccountService) -> None:
    token = _token(60)
    service.add_accounts([token], return_items=False)
    with service._lock:
        account = dict(service._accounts[token])
        account["refresh_token"] = "rt-123"
        account["refresh_token_invalid_at"] = datetime.now(tz=timezone.utc).isoformat()
        service._accounts[token] = account
    assert token not in service.list_expiring_access_tokens()


def test_expiring_scan_does_not_hold_account_lock_while_filtering(
        service: AccountService,
        monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: the per-account JWT check must run outside the account lock.

    Scanning 10k accounts while holding the global lock blocked
    ``_update_account_impl`` for seconds and produced multi-second lock waits
    (observed max_wait 9076ms in production).  The lock is now held only long
    enough to copy the account references.
    """
    token = _token(60)  # expires within the refresh skew -> needs refresh
    service.add_accounts([token], return_items=False)
    with service._lock:
        account = dict(service._accounts[token])
        account["refresh_token"] = "rt-lock-test"
        service._accounts[token] = account

    lock_free_during_check: list[bool] = []
    original = AccountService._token_needs_refresh.__func__

    def spy(cls, access_token, *, force=False):
        # The lock must be acquirable here; if the scan still held it this
        # non-blocking acquire would fail.
        acquired = service._lock.acquire(blocking=False)
        lock_free_during_check.append(acquired)
        if acquired:
            service._lock.release()
        return original(cls, access_token, force=force)

    monkeypatch.setattr(AccountService, "_token_needs_refresh", classmethod(spy))

    tokens = service.list_expiring_access_tokens()

    assert token in tokens
    assert lock_free_during_check, "expected the JWT check to run at least once"
    assert all(lock_free_during_check), (
        "account lock must be released while filtering accounts"
    )
