"""1.9.54: bulk account reads resolve targets in one account-lock snapshot.

Import identity checks, sync target construction and AT refresh preparation used
to call get_account()/_credential_snapshot() once per account.  On an 8k pool
that queued thousands of acquires on the global account lock before any work
started.  These tests pin the batch paths and keep rotation / RT failure
semantics intact.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.accounts as accounts_api
import services.account_memory_service as account_memory_module
from services.account_service import AccountService
from services.storage.database_storage import DatabaseStorageBackend

TOKEN = "test-auth-key"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


class _CountingLock:
    """Count ``with service._lock`` acquisitions while delegating to the real lock."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.entries = 0
        self._guard = threading.Lock()

    def __enter__(self) -> Any:
        with self._guard:
            self.entries += 1
        return self._inner.__enter__()

    def __exit__(self, *exc: Any) -> Any:
        return self._inner.__exit__(*exc)


class _RecordingAudit:
    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []

    def record(
        self,
        action: str,
        *,
        target: str = "",
        detail: dict[str, Any] | None = None,
        actor: str = "admin",
    ) -> None:
        self.entries.append(
            {
                "action": action,
                "target": target,
                "detail": dict(detail or {}),
                "actor": actor,
            }
        )


@pytest.fixture()
def service(tmp_path: Path) -> AccountService:
    database_url = f"sqlite:///{(tmp_path / 'batch-snapshots.db').as_posix()}"
    return AccountService(DatabaseStorageBackend(database_url))


def _seed_accounts(service: AccountService, count: int) -> list[dict[str, Any]]:
    payloads = [
        {
            "access_token": f"bulk-token-{index:02d}-{'a' * 20}",
            "refresh_token": f"bulk-refresh-{index:02d}",
            "email": f"bulk{index}@example.com",
            "status": "正常",
            "quota": index,
        }
        for index in range(count)
    ]
    service.add_account_items(payloads, return_items=False)
    return [
        {
            "access_token": payload["access_token"],
            "management_id": account["management_id"],
            "email": payload["email"],
        }
        for payload, account in zip(payloads, service.iter_account_records())
    ]


def test_accounts_for_tokens_resolves_aliases_in_one_lock_snapshot(
    service: AccountService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seeded = _seed_accounts(service, 3)
    old_alias = "rotated-alias-token"
    with service._lock:
        service._token_aliases[old_alias] = seeded[0]["access_token"]

    counter = _CountingLock(service._lock)
    monkeypatch.setattr(service, "_lock", counter)
    snapshot = service.accounts_for_tokens(
        [seeded[0]["access_token"], old_alias, "missing-token"]
    )

    assert counter.entries == 1
    assert snapshot[seeded[0]["access_token"]]["email"] == seeded[0]["email"]
    # Rotation aliases resolve exactly like get_account().
    assert snapshot[old_alias]["access_token"] == seeded[0]["access_token"]
    assert snapshot["missing-token"] is None

    counter.entries = 0
    credential_snapshots = service.credential_snapshots(
        [seeded[0]["access_token"], old_alias, "missing-token"]
    )
    assert counter.entries == 1
    assert [item[0] for item in credential_snapshots] == [
        seeded[0]["access_token"],
        seeded[0]["access_token"],
        "missing-token",
    ]
    assert credential_snapshots[0][1] == "bulk-refresh-00"
    assert credential_snapshots[2] == ("missing-token", "", None)


def test_accounts_for_token_identities_resolves_persisted_fingerprint_in_one_lock(
    service: AccountService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old_token = f"old-rotated-token-{'x' * 20}"
    new_token = f"new-rotated-token-{'y' * 20}"
    fingerprint = hashlib.sha256(old_token.encode("utf-8")).hexdigest()
    service.add_account_items(
        [
            {
                "access_token": new_token,
                "refresh_token": "rt-rotated",
                "email": "rotated@example.com",
                "access_token_fingerprints": [fingerprint],
            }
        ],
        return_items=False,
        restore=True,
    )
    assert service.get_account_by_token_identity(old_token)["access_token"] == new_token

    counter = _CountingLock(service._lock)
    monkeypatch.setattr(service, "_lock", counter)
    snapshot = service.accounts_for_token_identities(
        [old_token, new_token, "unknown-token"]
    )

    assert counter.entries == 1
    assert snapshot[old_token]["access_token"] == new_token
    assert snapshot[new_token]["access_token"] == new_token
    assert snapshot["unknown-token"] is None


def test_import_route_uses_one_identity_snapshot_and_keeps_dedup_semantics(
    service: AccountService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    audit = _RecordingAudit()
    monkeypatch.setattr(accounts_api, "account_service", service)
    monkeypatch.setattr(accounts_api, "audit_service", audit)
    app = FastAPI()
    app.include_router(accounts_api.create_router())

    get_account_calls: list[str] = []
    identity_calls: list[str] = []
    original_get_account = service.get_account
    original_identity = service.get_account_by_token_identity

    def counting_get_account(token: str) -> dict[str, Any] | None:
        get_account_calls.append(token)
        return original_get_account(token)

    def counting_identity(token: str) -> dict[str, Any] | None:
        identity_calls.append(token)
        return original_identity(token)

    monkeypatch.setattr(service, "get_account", counting_get_account)
    monkeypatch.setattr(service, "get_account_by_token_identity", counting_identity)

    tokens = [f"import-token-{index:02d}-{'z' * 20}" for index in range(4)]
    with TestClient(app) as client:
        first = client.post(
            "/api/accounts",
            headers=HEADERS,
            json={"tokens": tokens, "sync_after_import": False, "return_items": False},
        )
        assert first.status_code == 200, first.text
        first_body = first.json()
        assert first_body["added"] == 4
        assert first_body["skipped"] == 0
        assert len(first_body["updated_ids"]) == 4

        # Re-importing an existing token must skip it, not duplicate or drop rows.
        second = client.post(
            "/api/accounts",
            headers=HEADERS,
            json={
                "tokens": [tokens[0], "import-token-new-" + "q" * 20],
                "sync_after_import": False,
                "return_items": False,
            },
        )
        assert second.status_code == 200, second.text
        second_body = second.json()
        assert second_body["added"] == 1
        assert second_body["skipped"] == 1
        assert len(second_body["updated_ids"]) == 2

    assert service.account_count() == 5
    accounts = list(service.iter_account_records())
    assert len({account["management_id"] for account in accounts}) == 5
    assert len({account["access_token"] for account in accounts}) == 5
    assert get_account_calls == []
    assert identity_calls == []

    assert [entry["action"] for entry in audit.entries] == [
        "account.import",
        "account.import",
    ]
    assert audit.entries[0]["detail"]["added"] == 4
    assert audit.entries[1]["detail"]["added"] == 1
    assert audit.entries[1]["detail"]["skipped"] == 1
    assert "admin" in audit.entries[0]["actor"]
    serialized = json.dumps(audit.entries, ensure_ascii=False)
    for token in tokens:
        assert token not in serialized


def test_import_rotated_token_still_resolves_and_skips_existing_account(
    service: AccountService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    audit = _RecordingAudit()
    monkeypatch.setattr(accounts_api, "account_service", service)
    monkeypatch.setattr(accounts_api, "audit_service", audit)
    app = FastAPI()
    app.include_router(accounts_api.create_router())

    old_token = "old-import-token-" + "o" * 20
    new_token = "new-import-token-" + "n" * 20
    fingerprint = hashlib.sha256(old_token.encode("utf-8")).hexdigest()
    with TestClient(app) as client:
        created = client.post(
            "/api/accounts",
            headers=HEADERS,
            json={
                "accounts": [
                    {
                        "access_token": new_token,
                        "refresh_token": "rt-import",
                        "email": "rotated-import@example.com",
                        "access_token_fingerprints": [fingerprint],
                    }
                ],
                "restore": True,
                "sync_after_import": False,
                "return_items": False,
            },
        )
        assert created.status_code == 200, created.text
        assert created.json()["added"] == 1

        reimport = client.post(
            "/api/accounts",
            headers=HEADERS,
            json={
                "tokens": [old_token],
                "sync_after_import": False,
                "return_items": False,
            },
        )
        assert reimport.status_code == 200, reimport.text
        body = reimport.json()
        assert body["added"] == 0
        assert body["skipped"] == 1
        assert len(body["updated_ids"]) == 1

    assert service.account_count() == 1
    account = next(service.iter_account_records())
    assert account["access_token"] == new_token
    assert audit.entries[-1]["detail"]["skipped"] == 1


def test_sync_accounts_and_quota_snapshots_targets_before_submitting_workers(
    service: AccountService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seeded = _seed_accounts(service, 6)
    tokens = [item["access_token"] for item in seeded]
    expected_ids = {item["management_id"] for item in seeded}
    fetched: list[str] = []
    fetch_lock = threading.Lock()

    def fake_fetch(token: str, *args: Any, **kwargs: Any) -> dict[str, Any]:
        with fetch_lock:
            fetched.append(token)
        seed = next(item for item in seeded if item["access_token"] == token)
        return {
            "access_token": token,
            "management_id": seed["management_id"],
            "email": seed["email"],
            "status": "正常",
            "quota": 3,
        }

    get_account_calls: list[str] = []
    original_get_account = service.get_account

    def counting_get_account(token: str) -> dict[str, Any] | None:
        get_account_calls.append(token)
        return original_get_account(token)

    counter = _CountingLock(service._lock)
    monkeypatch.setattr(service, "fetch_remote_info", fake_fetch)
    monkeypatch.setattr(service, "get_account", counting_get_account)
    monkeypatch.setattr(service, "_lock", counter)

    result = service.sync_accounts_and_quota(tokens, progress_id="sync-progress")

    assert result["synced"] == 6
    assert result["errors"] == []
    assert sorted(fetched) == sorted(tokens)
    assert get_account_calls == []
    # One snapshot for target identities + one list_accounts() for the result.
    assert counter.entries <= 4

    progress = service.get_refresh_progress("sync-progress")
    assert progress is not None
    assert progress["total"] == 6
    assert progress["processed"] == 6
    assert progress["done"] is True
    assert {
        event["account_id"] for event in progress["events"]
    } == expected_ids


def test_exchange_access_tokens_batches_initial_snapshot_and_rotates_tokens(
    service: AccountService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seeded = _seed_accounts(service, 3)
    tokens = [item["access_token"] for item in seeded]
    snapshot_calls: list[str] = []
    original_snapshot = service._credential_snapshot

    def counting_snapshot(token: str) -> tuple[str, str, dict | None]:
        snapshot_calls.append(token)
        return original_snapshot(token)

    def fake_force_refresh(
        token: str,
        *,
        event: str = "",
        raise_on_error: bool = False,
        image_scope: bool = False,
        expected_credentials: Any = None,
    ) -> str:
        account = service.get_account(token)
        assert account is not None
        new_token = f"rotated-{account['management_id']}"
        service._apply_refreshed_tokens(
            token,
            {"access_token": new_token},
            event,
            expected_refresh_token=str(account.get("refresh_token") or ""),
        )
        return new_token

    monkeypatch.setattr(service, "_credential_snapshot", counting_snapshot)
    monkeypatch.setattr(service, "force_refresh_access_token", fake_force_refresh)

    result = service._exchange_access_tokens(tokens, force=True, event="test_refresh")

    assert result["refreshed"] == 3
    assert result["skipped"] == 0
    assert result["errors"] == []
    assert set(result["updated_ids"]) == {
        item["management_id"] for item in seeded
    }
    assert result["removed_ids"] == []

    # Only the per-account exchange worker calls _credential_snapshot now; the
    # old initial loop called it once more per account (6 calls instead of 3).
    assert len(snapshot_calls) == 3

    for seed in seeded:
        current = service.get_account(seed["access_token"])
        assert current is not None
        assert current["access_token"] == f"rotated-{seed['management_id']}"


def test_exchange_access_tokens_preserves_rt_and_missing_account_semantics(
    service: AccountService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payloads = [
        {
            "access_token": "valid-at-token-" + "v" * 20,
            "refresh_token": "rt-valid",
            "email": "valid@example.com",
        },
        {
            "access_token": "missing-rt-token-" + "m" * 20,
            "email": "missing-rt@example.com",
        },
        {
            "access_token": "invalid-rt-token-" + "i" * 20,
            "refresh_token": "rt-invalid",
            "refresh_token_invalid_at": "2026-10-24T00:00:00Z",
            "email": "invalid-rt@example.com",
        },
    ]
    # restore=True preserves the lifecycle marker (fresh imports intentionally
    # clear refresh_token_invalid_at when the RT changes).
    service.add_account_items(payloads, return_items=False, restore=True)
    tokens = [payload["access_token"] for payload in payloads]

    snapshot_calls: list[str] = []
    forced_calls: list[str] = []
    original_snapshot = service._credential_snapshot

    def counting_snapshot(token: str) -> tuple[str, str, dict | None]:
        snapshot_calls.append(token)
        return original_snapshot(token)

    def fake_force_refresh(
        token: str,
        *,
        event: str = "",
        raise_on_error: bool = False,
        image_scope: bool = False,
        expected_credentials: Any = None,
    ) -> str:
        forced_calls.append(token)
        return token

    monkeypatch.setattr(service, "_credential_snapshot", counting_snapshot)
    monkeypatch.setattr(service, "force_refresh_access_token", fake_force_refresh)

    result = service._exchange_access_tokens(
        [*tokens, "ghost-token"],
        force=True,
        event="test_refresh",
    )

    assert result["refreshed"] == 0
    assert result["skipped"] == 1
    assert result["updated_ids"] == []
    assert result["removed_ids"] == []
    codes = {error.get("code") for error in result["errors"]}
    assert codes == {
        "account_not_found",
        "refresh_token_missing",
        "refresh_token_invalid",
    }
    # Missing/invalid RT accounts never reach the exchange operation.
    assert forced_calls == [tokens[0]]
    # 3 targets (ghost is dropped during target construction), one snapshot each.
    assert len(snapshot_calls) == 3


def test_import_memory_scheduler_resolves_tokens_in_one_snapshot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """JWT-shaped imports schedule memory disable; that probe must not take a lock per token."""
    tokens = [f"header-{index}.payload{index}.signature" for index in range(4)]

    class _FakeAccounts:
        def __init__(self) -> None:
            self.batch_calls = 0

        def accounts_for_tokens(self, requested: list[str]) -> dict[str, dict[str, Any]]:
            self.batch_calls += 1
            return {
                token: {"access_token": token, "memory_state": ""}
                for token in requested
            }

        def get_account(self, token: str) -> dict[str, Any] | None:
            raise AssertionError("schedule_tokens must not call get_account per token")

    fake = _FakeAccounts()
    monkeypatch.setattr(account_memory_module, "account_service", fake)
    scheduled_batches: list[list[str]] = []
    monkeypatch.setattr(
        account_memory_module.account_memory_service,
        "_run_tokens",
        lambda batch, **kwargs: scheduled_batches.append(list(batch)),
    )
    try:
        count = account_memory_module.account_memory_service.schedule_tokens(tokens)
    finally:
        account_memory_module._SCHEDULED.difference_update(tokens)

    assert count == 4
    assert fake.batch_calls == 1
    deadline = time.monotonic() + 2
    while not scheduled_batches and time.monotonic() < deadline:
        time.sleep(0.01)
    assert scheduled_batches == [tokens]
