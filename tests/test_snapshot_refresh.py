from __future__ import annotations

from typing import Any, Sequence

from services.account_service import AccountService
from services.storage.base import (
    StorageBackend,
    StorageCapabilities,
    StorageMutation,
    StorageMutationResult,
    StorageSnapshot,
)


class _FakeStorage(StorageBackend):
    """Storage whose snapshot load is expensive and whose revision is cheap."""

    def __init__(self) -> None:
        self.snapshot_calls = 0
        self.revision_calls = 0
        self.items: list[dict[str, Any]] = []

    def load_accounts_snapshot(self) -> StorageSnapshot:
        self.snapshot_calls += 1
        return StorageSnapshot(items=[dict(item) for item in self.items], revision="accounts:1")

    def load_accounts_revision(self) -> str | None:
        self.revision_calls += 1
        return "accounts:1"

    def replace_accounts(self, accounts: Sequence[dict[str, Any]], *, expected_revision=None) -> StorageMutationResult:
        self.items = [dict(item) for item in accounts]
        return StorageMutationResult(revision="accounts:1", updated=len(self.items))

    def mutate_accounts(self, mutation: StorageMutation) -> StorageMutationResult:
        return StorageMutationResult(revision="accounts:1")

    def load_auth_keys_snapshot(self) -> StorageSnapshot:
        return StorageSnapshot(items=[], revision="auth_keys:1")

    def replace_auth_keys(self, auth_keys: Sequence[dict[str, Any]], *, expected_revision=None) -> StorageMutationResult:
        return StorageMutationResult(revision="auth_keys:1")

    def mutate_auth_keys(self, mutation: StorageMutation) -> StorageMutationResult:
        return StorageMutationResult(revision="auth_keys:1")

    def get_capabilities(self) -> StorageCapabilities:
        return StorageCapabilities(
            atomic_mutations=True,
            compare_and_swap=True,
            cross_process_safe=True,
            distributed_safe=False,
            transactional=True,
        )

    def health_check(self) -> dict[str, Any]:
        return {"status": "healthy"}

    def get_backend_info(self) -> dict[str, Any]:
        return {"type": "fake"}


def test_revision_probe_skips_full_reload() -> None:
    storage = _FakeStorage()
    service = AccountService(storage)
    assert storage.snapshot_calls == 1  # constructor load

    service._ACCOUNT_SNAPSHOT_TTL_SECONDS = 0.0
    for _ in range(5):
        service._refresh_accounts_snapshot_if_stale()

    # Unchanged revision: no further snapshot loads, only cheap probes.
    assert storage.snapshot_calls == 1
    assert storage.revision_calls >= 1


def test_revision_change_triggers_reload() -> None:
    storage = _FakeStorage()
    service = AccountService(storage)
    service._ACCOUNT_SNAPSHOT_TTL_SECONDS = 0.0

    storage.load_accounts_revision = lambda: "accounts:2"  # type: ignore[method-assign]
    service._refresh_accounts_snapshot_if_stale()
    assert storage.snapshot_calls == 2
