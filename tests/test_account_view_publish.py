"""1.9.58: build account views off-lock and publish them under a short lock.

The snapshot reload path used to rebuild the store and rebuild/re-sync the
selection index while holding the account lock (and then the image lock).
These tests pin the off-lock build/publish contract: reads and image leases
continue while a view is being built, concurrent writes win over a stale
build, repeated refreshes are idempotent, and rotation/inflight/alias state is
migrated through the prebuilt index swap.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Sequence

import pytest

from services.account_service import AccountService
from services.storage.base import (
    StorageMutation,
    StorageMutationResult,
    StorageRevisionConflictError,
    StorageSnapshot,
)


def _token(index: int) -> str:
    return f"view-token-{index:02d}-{'x' * 20}"


def _row(
    index: int,
    *,
    token: str | None = None,
    management_id: str | None = None,
    **overrides: Any,
) -> dict[str, Any]:
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    row: dict[str, Any] = {
        "access_token": token or _token(index),
        "refresh_token": f"view-refresh-{index:02d}",
        "email": f"view{index}@example.com",
        "status": "正常",
        "quota": 10,
        "image_quota_unknown": False,
        "type": "free",
        "source_type": "web",
        "last_remote_check_result": "ok",
        "last_remote_checked_at": now,
    }
    if management_id:
        row["management_id"] = management_id
    row.update(overrides)
    return row


class _MemoryStorage:
    """Tiny in-memory storage with optimistic revisions for view-publish tests."""

    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = {str(row["access_token"]): dict(row) for row in rows}
        self._revision = "mem-1"
        self._seq = 1
        self._lock = threading.Lock()
        self.snapshot_calls = 0
        self.mutation_calls = 0

    @property
    def revision(self) -> str:
        with self._lock:
            return self._revision

    def row_count(self) -> int:
        with self._lock:
            return len(self._rows)

    def row_tokens(self) -> set[str]:
        with self._lock:
            return set(self._rows)

    def _bump_locked(self) -> str:
        self._seq += 1
        self._revision = f"mem-{self._seq}"
        return self._revision

    def load_accounts_snapshot(self) -> StorageSnapshot:
        with self._lock:
            self.snapshot_calls += 1
            return StorageSnapshot(
                items=[dict(row) for row in self._rows.values()],
                revision=self._revision,
            )

    def load_accounts_revision(self) -> str:
        with self._lock:
            return self._revision

    def replace_accounts(
        self,
        accounts: Sequence[dict[str, Any]],
        *,
        expected_revision: str | None = None,
    ) -> StorageMutationResult:
        with self._lock:
            if expected_revision is not None and expected_revision != self._revision:
                raise StorageRevisionConflictError(
                    "accounts",
                    expected_revision,
                    self._revision,
                )
            self._rows = {
                str(account["access_token"]): dict(account)
                for account in accounts
            }
            return StorageMutationResult(
                revision=self._bump_locked(),
                updated=len(self._rows),
            )

    def mutate_accounts(self, mutation: StorageMutation) -> StorageMutationResult:
        with self._lock:
            if (
                mutation.expected_revision is not None
                and mutation.expected_revision != self._revision
            ):
                raise StorageRevisionConflictError(
                    "accounts",
                    mutation.expected_revision,
                    self._revision,
                )
            inserted = updated = deleted = 0
            for account in mutation.upserts:
                token = str(account.get("access_token") or "").strip()
                if token in self._rows:
                    updated += 1
                else:
                    inserted += 1
                self._rows[token] = dict(account)
            for token in mutation.delete_keys:
                if self._rows.pop(str(token), None) is not None:
                    deleted += 1
            self.mutation_calls += 1
            return StorageMutationResult(
                revision=self._bump_locked(),
                inserted=inserted,
                updated=updated,
                deleted=deleted,
            )

    def get_backend_info(self) -> dict[str, Any]:
        return {"type": "memory"}

    # ------------------------------------------------------- test-side writes

    def add_external_row(self, row: dict[str, Any]) -> str:
        with self._lock:
            self._rows[str(row["access_token"])] = dict(row)
            return self._bump_locked()

    def replace_row(self, token: str, row: dict[str, Any]) -> str:
        with self._lock:
            self._rows.pop(token, None)
            self._rows[str(row["access_token"])] = dict(row)
            return self._bump_locked()

    def get_row(self, token: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._rows.get(token)
            return dict(row) if row is not None else None

    def bump_external(self, token: str, **updates: Any) -> str:
        with self._lock:
            row = self._rows.get(token)
            assert row is not None
            row.update(updates)
            return self._bump_locked()


def _service(storage: _MemoryStorage) -> AccountService:
    instance = AccountService(storage)  # type: ignore[arg-type]
    instance._ACCOUNT_SNAPSHOT_TTL_SECONDS = 0.0
    return instance


def _wait_until(predicate: Any, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def _start_refresh(service: AccountService) -> dict[str, Any]:
    result: dict[str, Any] = {}

    def run() -> None:
        try:
            result["applied"] = service._refresh_accounts_snapshot_if_stale(
                wait_for_refresh=True,
            )
        except BaseException as exc:  # noqa: BLE001
            result["error"] = exc

    thread = threading.Thread(target=run, name="view-refresh", daemon=True)
    thread.start()
    result["thread"] = thread
    return result


def test_snapshot_build_runs_off_lock_and_preserves_leases(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage = _MemoryStorage([_row(index) for index in range(3)])
    service = _service(storage)
    external = _row(9, token="external-view-token-09-" + "e" * 16)
    storage.add_external_row(external)

    original_build = service._build_account_store
    entered = threading.Event()
    release = threading.Event()

    def blocked_build(*args: Any, **kwargs: Any):
        entered.set()
        assert release.wait(5), "view build was never released"
        return original_build(*args, **kwargs)

    monkeypatch.setattr(service, "_build_account_store", blocked_build)
    refresh = _start_refresh(service)
    assert entered.wait(2), "snapshot refresh did not start the off-lock store build"

    try:
        # Neither the account lock nor the image slot lock is held while the
        # view is being built: both reads and an image lease make progress.
        started = time.perf_counter()
        account = service.get_account(_token(0))
        read_elapsed = time.perf_counter() - started
        assert account is not None
        assert account["access_token"] == _token(0)
        assert read_elapsed < 1.0

        leased = service._acquire_next_candidate_token(wait=False)
        assert leased
        assert service._image_inflight == {leased: 1}
        # The old view is still active while the build is in progress.
        assert service.get_account(external["access_token"]) is None
    finally:
        release.set()
        refresh["thread"].join(timeout=5)

    assert "error" not in refresh
    assert refresh["applied"] is True
    assert service.get_account(external["access_token"]) is not None
    # A lease taken during the build survives the index swap.
    assert service._image_inflight == {leased: 1}
    stats = service._selection_index.stats()
    assert stats["inflight"] == 1
    assert stats["tracked"] == 4
    service.release_image_slot(leased)
    assert service.image_inflight_total() == 0


def test_snapshot_build_conflict_with_concurrent_write_does_not_overwrite(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage = _MemoryStorage([_row(0), _row(1)])
    service = _service(storage)
    external = _row(2, token="external-conflict-token-" + "x" * 16)
    storage.add_external_row(external)

    original_prepare = service._prepare_account_view
    entered = threading.Event()
    release = threading.Event()
    calls = {"count": 0}

    def blocked_first_prepare(*args: Any, **kwargs: Any):
        calls["count"] += 1
        if calls["count"] == 1:
            entered.set()
            assert release.wait(5), "view build was never released"
        return original_prepare(*args, **kwargs)

    monkeypatch.setattr(service, "_prepare_account_view", blocked_first_prepare)
    refresh = _start_refresh(service)
    assert entered.wait(2)

    concurrent_token = "concurrent-write-token-" + "c" * 16
    try:
        # The write must not wait for the off-lock build. It conflicts with the
        # externally bumped storage revision and merges externally written rows.
        started = time.perf_counter()
        written = service.add_accounts([concurrent_token], return_items=False)
        write_elapsed = time.perf_counter() - started
        assert written["added"] == 1
        assert write_elapsed < 2.0
    finally:
        release.set()
        refresh["thread"].join(timeout=5)

    assert "error" not in refresh
    # The stale prebuilt view must not overwrite the concurrent write/merge.
    assert refresh["applied"] is False
    tokens = {account["access_token"] for account in service.list_accounts()}
    assert concurrent_token in tokens
    assert external["access_token"] in tokens
    assert {_token(0), _token(1)} <= tokens
    assert storage.row_count() == len(tokens)
    assert service._accounts_revision == storage.revision


def test_selection_index_rebuild_runs_off_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import services.account_service as account_module

    storage = _MemoryStorage([_row(index) for index in range(3)])
    service = _service(storage)
    external = _row(8, token="external-index-rebuild-" + "q" * 16)
    storage.add_external_row(external)
    original_sync = account_module.AccountSelectionIndex.sync
    entered = threading.Event()
    release = threading.Event()

    def blocked_sync(self: Any, accounts: Any) -> int:
        entered.set()
        assert release.wait(5), "selection-index sync was never released"
        return original_sync(self, accounts)

    monkeypatch.setattr(account_module.AccountSelectionIndex, "sync", blocked_sync)
    refresh = _start_refresh(service)
    assert entered.wait(2), "snapshot refresh did not reach the index rebuild"
    try:
        started = time.perf_counter()
        assert service.get_account(_token(0)) is not None
        leased = service._acquire_next_candidate_token(wait=False)
        assert leased
        assert time.perf_counter() - started < 1.0
    finally:
        release.set()
        refresh["thread"].join(timeout=5)

    assert "error" not in refresh
    assert refresh["applied"] is True
    assert service.get_account(external["access_token"]) is not None
    assert service._image_inflight == {leased: 1}
    service.release_image_slot(leased)


def test_repeated_refresh_is_idempotent_and_skips_rebuild_without_revision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage = _MemoryStorage([_row(0)])
    service = _service(storage)
    original_prepare = service._prepare_account_view
    prepare_calls: list[float] = []

    def counting_prepare(*args: Any, **kwargs: Any):
        prepare_calls.append(time.monotonic())
        return original_prepare(*args, **kwargs)

    monkeypatch.setattr(service, "_prepare_account_view", counting_prepare)
    external = _row(1, token="external-idempotent-token-" + "i" * 16)
    storage.add_external_row(external)

    assert service._refresh_accounts_snapshot_if_stale(wait_for_refresh=True) is True
    assert len(prepare_calls) == 1
    assert service.get_account(external["access_token"]) is not None

    # Same revision: the cheap probe updates the checked timestamp, no build.
    assert service._refresh_accounts_snapshot_if_stale(wait_for_refresh=True) is False
    assert len(prepare_calls) == 1
    assert service._refresh_accounts_snapshot_if_stale(wait_for_refresh=True) is False
    assert len(prepare_calls) == 1

    storage.bump_external(external["access_token"], quota=7)
    assert service._refresh_accounts_snapshot_if_stale(wait_for_refresh=True) is True
    assert len(prepare_calls) == 2
    assert service.get_account(external["access_token"])["quota"] == 7


def test_concurrent_snapshot_refreshes_build_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage = _MemoryStorage([_row(0)])
    service = _service(storage)
    external = _row(1, token="external-concurrent-refresh-" + "r" * 16)
    storage.add_external_row(external)
    original_prepare = service._prepare_account_view
    calls: list[int] = []
    entered = threading.Event()
    release = threading.Event()

    def blocked_prepare(*args: Any, **kwargs: Any):
        calls.append(1)
        if len(calls) == 1:
            entered.set()
            assert release.wait(5), "view build was never released"
        return original_prepare(*args, **kwargs)

    monkeypatch.setattr(service, "_prepare_account_view", blocked_prepare)
    first = _start_refresh(service)
    assert entered.wait(2)
    second = _start_refresh(service)
    try:
        # Give the second refresh time to queue behind the refresh lock.
        time.sleep(0.05)
        assert second["thread"].is_alive()
    finally:
        release.set()
        first["thread"].join(timeout=5)
        second["thread"].join(timeout=5)

    assert "error" not in first
    assert "error" not in second
    assert len(calls) == 1
    assert sorted([first["applied"], second["applied"]]) == [False, True]
    assert service.get_account(external["access_token"]) is not None
    assert service._accounts_revision == storage.revision


def test_snapshot_refresh_rotation_migrates_inflight_alias_and_saturation() -> None:
    storage = _MemoryStorage([_row(0), _row(1)])
    service = _service(storage)
    leased = service._acquire_next_candidate_token()
    assert leased
    account = service.get_account(leased)
    assert account is not None
    management_id = account["management_id"]
    new_token = f"snapshot-rotated-{leased}-{'z' * 12}"
    row = storage.get_row(leased)
    assert row is not None
    storage.replace_row(
        leased,
        {**row, "access_token": new_token, "management_id": management_id},
    )

    assert service._refresh_accounts_snapshot_if_stale(wait_for_refresh=True) is True

    assert service._image_inflight == {new_token: 1}
    assert service.get_account(leased)["access_token"] == new_token
    stats = service._selection_index.stats()
    assert stats["inflight"] == 1
    assert stats["saturated"] == 1

    second = service._acquire_next_candidate_token(wait=False)
    assert second and second != new_token and second != leased
    service.release_image_slot(leased)
    service.release_image_slot(second)
    assert service._image_inflight == {}
    assert service.image_inflight_total() == 0


def test_concurrent_view_rebuilds_image_leases_and_reads_do_not_deadlock() -> None:
    storage = _MemoryStorage([_row(index) for index in range(12)])
    service = _service(storage)
    stop = threading.Event()
    errors: list[BaseException] = []
    tokens = [_token(index) for index in range(12)]

    def image_worker() -> None:
        try:
            while not stop.is_set():
                token = service._acquire_next_candidate_token(
                    deadline_monotonic=time.monotonic() + 5,
                )
                if not token:
                    continue
                try:
                    time.sleep(0.004)
                finally:
                    service.release_image_slot(token)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    def reader() -> None:
        try:
            cursor = 0
            while not stop.is_set():
                assert service.get_account(tokens[cursor % len(tokens)]) is not None
                cursor += 1
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    def refresher() -> None:
        try:
            revision = 0
            while not stop.is_set():
                revision += 1
                storage.bump_external(tokens[revision % len(tokens)], quota=10 + revision)
                service._refresh_accounts_snapshot_if_stale(wait_for_refresh=True)
                time.sleep(0.01)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [
        threading.Thread(target=image_worker, name=f"view-image-{i}", daemon=True)
        for i in range(4)
    ] + [
        threading.Thread(target=reader, name=f"view-reader-{i}", daemon=True)
        for i in range(2)
    ] + [threading.Thread(target=refresher, name="view-refresher", daemon=True)]
    for thread in threads:
        thread.start()
    time.sleep(0.6)
    stop.set()
    for thread in threads:
        thread.join(timeout=8)

    assert errors == []
    assert all(not thread.is_alive() for thread in threads)
    assert service.image_inflight_total() == 0
    assert _wait_until(lambda: service._image_slot_waiting == 0, timeout=2)
    # Let one final refresh land so the view matches the latest external revision.
    service._refresh_accounts_snapshot_if_stale(wait_for_refresh=True)
    assert service._accounts_revision == storage.revision
    assert service.account_count() == storage.row_count()
    assert {account["access_token"] for account in service.list_accounts()} == storage.row_tokens()
