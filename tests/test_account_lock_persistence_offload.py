"""2.8.59: account persistence must not queue readers behind DB round-trips.

Production 2.8.58 (2027-01-02 20:47:44-20:48:09 CST, 8.5k-account PostgreSQL):
all three ``account_lock_slow`` slow_holds were inside ``_apply_image_result``,
which used to hold the account lock AND the image-slot lock across
``_save_accounts()`` (whole-pool diff + PostgreSQL round-trip).  Waiters piled
up on the account lock, and the next completer blocked on the image lock while
already holding the account lock.

These tests pin the fix:
  * the in-memory image-result transaction (slot release + stats + selection
    index) still commits atomically under account -> image locks, and is
    observable (selection may reuse the released slot) before persistence;
  * the storage round-trip runs under the writer gate only: during a blocked
    ``mutate_accounts`` call the account lock and image lock are NOT held, the
    gate IS held, readers complete, and no other writer can interleave;
  * concurrent image results keep exact per-account counters and durable rows;
  * a CAS conflict still retries/merges and records the result exactly once.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import pytest

from services.account_service import AccountService
from services.storage.database_storage import DatabaseStorageBackend
from services.storage.base import StorageRevisionConflictError


def _payload(index: int, quota: int = 10) -> dict[str, Any]:
    return {
        "access_token": f"offload-token-{index}-{'x' * 24}",
        "refresh_token": f"offload-refresh-{index}",
        "email": f"offload{index}@example.com",
        "status": "正常",
        "quota": quota,
        "image_quota_unknown": False,
        "last_remote_checked_at": "2027-01-01T00:00:00Z",
        "type": "free",
        "source_type": "web",
    }


def _make_service(tmp_path: Path, count: int = 2, name: str = "offload.db") -> tuple[AccountService, str, list[str]]:
    url = f"sqlite:///{(tmp_path / name).as_posix()}"
    service = AccountService(DatabaseStorageBackend(url))
    payloads = [_payload(index) for index in range(count)]
    service.add_account_items(payloads, return_items=False)
    return service, url, [item["access_token"] for item in payloads]


class _BlockingMutate:
    """Wrap storage.mutate_accounts so a test can observe the exact moment the
    database round-trip is in flight."""

    def __init__(self, service: AccountService, *, sleep_seconds: float = 0.0) -> None:
        self._original = service.storage.mutate_accounts
        self.entered = threading.Event()
        self.release = threading.Event()
        self.calls = 0
        self._sleep_seconds = sleep_seconds
        service.storage.mutate_accounts = self  # type: ignore[method-assign]

    def __call__(self, mutation: Any) -> Any:
        self.calls += 1
        self.entered.set()
        if self._sleep_seconds:
            time.sleep(self._sleep_seconds)
        if not self.release.is_set():
            self.release.wait(timeout=10)
        return self._original(mutation)


def _run_in_thread(target: Any) -> tuple[threading.Thread, dict[str, Any]]:
    result: dict[str, Any] = {}

    def runner() -> None:
        try:
            result["value"] = target()
        except BaseException as exc:  # noqa: BLE001
            result["error"] = exc

    thread = threading.Thread(target=runner, name="offload-worker", daemon=True)
    thread.start()
    return thread, result


def _assert_reader_not_blocked(service: AccountService, token: str) -> None:
    """A get_account() call must finish while the DB round-trip is blocked."""
    read_done = threading.Event()
    read_result: dict[str, Any] = {}

    def read() -> None:
        read_result["account"] = service.get_account(token)
        read_done.set()

    reader = threading.Thread(target=read, name="offload-reader", daemon=True)
    reader.start()
    try:
        assert read_done.wait(1.0), "get_account queued behind the storage round-trip"
    finally:
        reader.join(timeout=2)
    assert read_result.get("account") is not None


def test_image_result_keeps_locks_free_and_slot_released_during_storage_roundtrip(
    tmp_path: Path,
) -> None:
    service, url, tokens = _make_service(tmp_path, count=1)
    token = tokens[0]
    assert service._acquire_next_candidate_token(wait=False) == token
    blocked = _BlockingMutate(service)

    thread, result = _run_in_thread(
        lambda: service.mark_image_result(token, True, quota_consumed=True)
    )
    try:
        assert blocked.entered.wait(2), "image result never reached the storage round-trip"
        # The writer gate serializes writers, but neither the account lock nor
        # the image-slot lock may be held across the DB round-trip.
        assert service._write_gate.locked() is True
        assert service._lock.locked() is False
        assert service._image_slot_lock.locked() is False

        _assert_reader_not_blocked(service, token)

        # Slot release + stats already committed in memory: the released slot
        # can be leased again for the same account and sees the new quota.
        assert service.image_inflight_total() == 0
        assert service._acquire_next_candidate_token(wait=False) == token
        service.release_image_slot(token)
        assert service.get_account(token)["quota"] == 9
    finally:
        blocked.release.set()
        thread.join(timeout=5)
    assert "error" not in result, result.get("error")
    assert blocked.calls == 1 and result["value"] is not None

    reloaded = AccountService(DatabaseStorageBackend(url))
    persisted = reloaded.get_account(token)
    assert persisted is not None
    assert persisted["success"] == 1
    assert persisted["quota"] == 9


def test_slow_stream_note_keeps_account_lock_free_during_storage_roundtrip(
    tmp_path: Path,
) -> None:
    service, url, tokens = _make_service(tmp_path, count=1)
    token = tokens[0]
    blocked = _BlockingMutate(service)

    thread, result = _run_in_thread(
        lambda: service.note_slow_image_stream(token, 61_000)
    )
    try:
        assert blocked.entered.wait(2), "slow-stream note never reached storage"
        assert service._write_gate.locked() is True
        assert service._lock.locked() is False
        _assert_reader_not_blocked(service, token)
        # The cooldown is already effective in memory; selections skip it.
        assert service.get_account(token)["image_slow_until_ts"] > time.time()
    finally:
        blocked.release.set()
        thread.join(timeout=5)
    assert "error" not in result, result.get("error")
    assert result["value"] is True

    reloaded = AccountService(DatabaseStorageBackend(url))
    persisted = reloaded.get_account(token)
    assert persisted is not None
    assert persisted["last_image_stream_ms"] == 61_000
    assert persisted["image_slow_until_ts"] > time.time()


def test_runtime_update_account_keeps_account_lock_free_during_storage_roundtrip(
    tmp_path: Path,
) -> None:
    service, url, tokens = _make_service(tmp_path, count=1)
    token = tokens[0]
    marker = "2027-01-02T12:48:00+00:00"
    blocked = _BlockingMutate(service)

    thread, result = _run_in_thread(
        lambda: service.update_account(
            token,
            {"last_remote_checked_at": marker, "last_remote_check_result": "ok"},
            quiet=True,
        )
    )
    try:
        assert blocked.entered.wait(2), "update_account never reached storage"
        assert service._write_gate.locked() is True
        assert service._lock.locked() is False
        _assert_reader_not_blocked(service, token)
    finally:
        blocked.release.set()
        thread.join(timeout=5)
    assert "error" not in result, result.get("error")
    assert result["value"] is not None

    reloaded = AccountService(DatabaseStorageBackend(url))
    persisted = reloaded.get_account(token)
    assert persisted is not None
    assert persisted["last_remote_checked_at"] == marker
    assert persisted["last_remote_check_result"] == "ok"


def test_image_result_burst_under_latent_storage_keeps_account_lock_quiet_and_durable(
    tmp_path: Path,
) -> None:
    """A completion burst with slow row writes must not show account-lock waits.

    Old behaviour: every mark_image_result held the account lock across the
    whole storage round-trip, so with a 60 ms slow threshold and 80 ms writes
    each holder was a slow_hold and queued every reader/writer behind it.
    """
    service, url, tokens = _make_service(tmp_path, count=6)
    service._lock._slow_seconds = 0.06
    before = service.lock_diagnostics()

    leased: list[str] = []
    for _ in range(6):
        token = service._acquire_next_candidate_token(wait=False)
        assert token, "pool ran out of image slots before the burst started"
        leased.append(token)
    assert sorted(set(leased)) == sorted(tokens)
    assert service.image_inflight_total() == 6

    blocked = _BlockingMutate(service, sleep_seconds=0.08)
    blocked.release.set()  # no manual gate here: just an 80 ms write each

    errors: list[BaseException] = []

    def mark(token: str) -> None:
        try:
            updated = service.mark_image_result(token, True)
            assert updated is not None
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [
        threading.Thread(target=mark, args=(token,), name=f"burst-{index}", daemon=True)
        for index, token in enumerate(leased)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert errors == []
    assert all(not thread.is_alive() for thread in threads)
    diagnostics = service.lock_diagnostics()
    assert diagnostics["slow_waits"] == before["slow_waits"]
    assert diagnostics["slow_holds"] == before["slow_holds"]
    # The gate serialized all 6 writes; readers never waited on them.
    assert blocked.calls == 6
    assert service.image_inflight_total() == 0

    expected: dict[str, int] = {}
    for token in leased:
        expected[token] = expected.get(token, 0) + 1
    reloaded = AccountService(DatabaseStorageBackend(url))
    for token, count in expected.items():
        in_memory = service.get_account(token)
        persisted = reloaded.get_account(token)
        assert in_memory is not None and persisted is not None
        assert in_memory["success"] == count
        assert persisted["success"] == count
        assert in_memory["quota"] == 10 - count
        assert persisted["quota"] == 10 - count
        assert persisted["last_used_at"]


def test_image_result_conflict_retry_persists_result_exactly_once(
    tmp_path: Path,
) -> None:
    service, url, tokens = _make_service(tmp_path, count=1)
    token = tokens[0]
    original = service.storage.mutate_accounts
    conflicts = {"remaining": 1}

    def flaky(mutation: Any) -> Any:
        if conflicts["remaining"]:
            conflicts["remaining"] -= 1
            raise StorageRevisionConflictError("accounts", "stale", "newer")
        return original(mutation)

    service.storage.mutate_accounts = flaky  # type: ignore[method-assign]
    updated = service.mark_image_result(token, True, quota_consumed=True)

    assert updated is not None
    assert conflicts["remaining"] == 0
    assert updated["success"] == 1
    assert updated["quota"] == 9
    reloaded = AccountService(DatabaseStorageBackend(url))
    persisted = reloaded.get_account(token)
    assert persisted is not None
    assert persisted["success"] == 1
    assert persisted["quota"] == 9


def test_image_result_writes_only_its_own_row_instead_of_diffing_the_pool(
    tmp_path: Path,
) -> None:
    """The 8.5k-account whole-pool diff (~10 ms) must not run for one row."""
    service, url, tokens = _make_service(tmp_path, count=2)
    target, other = tokens
    # Simulate an unrelated runtime row left dirty in memory.
    service._accounts[other]["quota"] = 4242
    recorded: list[Any] = []
    original = service.storage.mutate_accounts

    def recording(mutation: Any) -> Any:
        recorded.append(mutation)
        return original(mutation)

    service.storage.mutate_accounts = recording  # type: ignore[method-assign]
    updated = service.mark_image_result(target, True, quota_consumed=True)

    assert updated is not None
    assert recorded, "image result must be persisted"
    mutation = recorded[-1]
    assert [item["access_token"] for item in mutation.upserts] == [target]
    assert mutation.delete_keys == ()
    assert mutation.upserts[0]["success"] == 1
    assert mutation.upserts[0]["quota"] == 9
    # The unrelated dirty row stays pending for a later full save, exactly like
    # the single-row token-refresh persistence contract.
    assert service._persisted_accounts[other]["quota"] != 4242
    reloaded = AccountService(DatabaseStorageBackend(url))
    assert reloaded.get_account(other)["quota"] != 4242
