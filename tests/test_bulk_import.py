from __future__ import annotations

import time
from pathlib import Path

import pytest

from services.account_service import AccountService
from services.storage.database_storage import DatabaseStorageBackend


@pytest.fixture()
def service(tmp_path: Path) -> AccountService:
    database_url = f"sqlite:///{(tmp_path / 'bulk.db').as_posix()}"
    return AccountService(DatabaseStorageBackend(database_url))


def test_bulk_import_is_linear_not_quadratic(service: AccountService) -> None:
    """Bulk import must not rebuild the management-id set per account.

    The old implementation scanned every existing account for every incoming
    account, which made a 200k import effectively infinite.  5k accounts used
    to need ~25M set-comprehension steps; the linear version is a few hundred
    milliseconds plus the single storage write.
    """
    tokens = [f"bulk-{index:05d}-{'z' * 24}" for index in range(5000)]
    started = time.perf_counter()
    result = service.add_accounts(tokens, return_items=False)
    elapsed = time.perf_counter() - started

    assert result["added"] == 5000
    assert service.account_count() == 5000
    assert elapsed < 20.0, f"bulk import took {elapsed:.1f}s (looks quadratic again)"


def test_reimport_keeps_management_ids_stable(service: AccountService) -> None:
    tokens = [f"stable-{index:04d}-{'y' * 24}" for index in range(50)]
    service.add_accounts(tokens, return_items=False)
    before = {
        account["access_token"]: account["management_id"]
        for account in service.iter_account_records()
    }

    result = service.add_accounts(tokens, return_items=False)
    assert result["added"] == 0
    assert result["skipped"] == 50

    after = {
        account["access_token"]: account["management_id"]
        for account in service.iter_account_records()
    }
    assert before == after


def test_oversized_access_token_is_rejected_before_storage(
    service: AccountService,
) -> None:
    """A pasted over-long token must fail fast, not inside the storage write.

    Production 2026-12-07: the SQL column rejected the value with a raw
    StringDataRightTruncation 500 while the add batch held the account lock for
    ~5 s; the browser retried 4 times and each retry queued the whole pool.
    """

    too_long = "x" * (AccountService._MAX_ACCESS_TOKEN_CHARS + 1)
    with pytest.raises(ValueError, match="access_token"):
        service.add_accounts([too_long], return_items=False)
    assert service.account_count() == 0

    # The rejected batch must not leave the lock/store in a bad state.
    result = service.add_accounts(["ok-token-" + "b" * 24], return_items=False)
    assert result["added"] == 1
    assert service.account_count() == 1


def test_single_add_uses_stored_fingerprints_without_rescanning_the_pool(
    service: AccountService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A one-account import must stay O(1) with respect to fingerprint hashing.

    Production 2026-12-21 23:39: several concurrent POST /api/accounts from the
    registration exporter queued behind ``_add_account_payloads_impl`` for up
    to 5.9s (269 slow waits).  The hot loop re-normalised the already-canonical
    ``access_token_fingerprints`` of all 8.4k existing accounts (8.4k SHA-256
    calls per import), so each import held the global account lock for ~1.2s.
    The store keeps these lists normalized; the add path must just read them.
    """
    existing = [f"fingerprint-pool-{index}-{'c' * 24}" for index in range(200)]
    service.add_accounts(existing, return_items=False)

    original = AccountService._normalize_access_token_fingerprints
    calls = 0

    def counting(value: object, access_token: str) -> list[str]:
        nonlocal calls
        calls += 1
        return original(value, access_token)

    monkeypatch.setattr(
        AccountService,
        "_normalize_access_token_fingerprints",
        staticmethod(counting),
    )
    result = service.add_accounts(["fingerprint-new-" + "d" * 24], return_items=False)

    assert result["added"] == 1
    # Only the newly normalised account should be hashed; the previous
    # implementation called this once for every existing account (200+).
    assert calls <= 5, f"add_accounts rescanned stored fingerprints ({calls} calls)"
