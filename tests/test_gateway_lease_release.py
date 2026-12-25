"""1.9.59: gateway leases must be released under the raw leased token.

The gateway may lease an old access token after the local store rotated the
account; callers receive the alias-resolved active token.  Releases must pair
with the token the gateway actually leased, not the resolved token, and every
slot-finalization path (release_image_slot, mark_image_result, rotation, view
publish, deletion) must keep the mapping consistent.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

import services.account_service as account_module
from services.account_service import AccountService, ImageAccountSelectionError
from services.storage.database_storage import DatabaseStorageBackend


def _payload(token: str, *, index: int = 0) -> dict[str, Any]:
    return {
        "access_token": token,
        "refresh_token": f"gw-lease-refresh-{index}-{'r' * 12}",
        "email": f"gw-lease-{index}@example.com",
        "status": "正常",
        "quota": 10,
        "image_quota_unknown": False,
        "type": "free",
        "source_type": "web",
        "last_remote_check_result": "ok",
        "last_remote_checked_at": "2026-12-16T00:00:00Z",
    }


class _FakeGateway:
    """Records gateway acquire/release calls without network I/O."""

    def __init__(self, service: AccountService) -> None:
        self.service = service
        self._lock = threading.Lock()
        self.acquire_queue: deque[str] = deque()
        self.acquired: list[str] = []
        self.released: list[str] = []
        self.active: list[str] = []
        self.release_limits: list[int] = []
        self.lock_owned_during_release: list[bool] = []
        self.acquire_delay = 0.0
        self.acquire_error: BaseException | None = None
        self.sync_calls = 0

    def queue(self, *tokens: str) -> None:
        with self._lock:
            self.acquire_queue.extend(tokens)

    def acquire(self, **kwargs: Any) -> str | None:
        if self.acquire_delay:
            time.sleep(self.acquire_delay)
        if self.acquire_error is not None:
            raise self.acquire_error
        with self._lock:
            if not self.acquire_queue:
                return None
            token = self.acquire_queue.popleft()
            self.acquired.append(token)
            self.active.append(token)
            return token

    def release(self, token: str, *, limit: int = 1) -> bool:
        with self._lock:
            self.released.append(token)
            self.release_limits.append(limit)
            self.lock_owned_during_release.append(
                bool(self.service._image_slot_lock._is_owned())
            )
            if token in self.active:
                self.active.remove(token)
                return True
            return False

    def sync_accounts(self, accounts: list[dict], **kwargs: Any) -> tuple[int, int]:
        with self._lock:
            self.sync_calls += 1
        return len(accounts), 0


def _make_service(tmp_path: Path, tokens: list[str]) -> AccountService:
    service = AccountService(
        DatabaseStorageBackend(
            f"sqlite:///{(tmp_path / 'gateway-lease.db').as_posix()}",
        ),
    )
    service.add_account_items(
        [_payload(token, index=index) for index, token in enumerate(tokens)],
        return_items=False,
    )
    return service


def _install_gateway(
    monkeypatch: pytest.MonkeyPatch,
    service: AccountService,
) -> _FakeGateway:
    fake = _FakeGateway(service)
    monkeypatch.setattr(account_module._gw, "is_enabled", lambda: True)
    monkeypatch.setattr(account_module._gw, "acquire", fake.acquire)
    monkeypatch.setattr(account_module._gw, "release", fake.release)
    monkeypatch.setattr(account_module._gw, "sync_accounts", fake.sync_accounts)
    return fake


def _set_alias(service: AccountService, old_token: str, active_token: str) -> None:
    with service._image_slot_condition:
        service._token_aliases[old_token] = active_token


def _assert_clean(service: AccountService, fake: _FakeGateway) -> None:
    assert service.image_inflight_total() == 0
    assert service._gateway_lease_tokens == {}
    assert fake.active == []
    assert all(owned is False for owned in fake.lock_owned_during_release)
    assert all(limit >= 1 for limit in fake.release_limits)


def test_release_uses_raw_gateway_lease_token_after_alias(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    active_token = "active-token-B-" + "b" * 16
    service = _make_service(tmp_path, [active_token])
    fake = _install_gateway(monkeypatch, service)
    old_token = "gateway-old-A-" + "a" * 16
    _set_alias(service, old_token, active_token)
    fake.queue(old_token)

    leased = service._acquire_next_candidate_token()
    assert leased == active_token
    assert fake.acquired == [old_token]
    assert list(service._gateway_lease_tokens[active_token]) == [old_token]
    assert service._image_inflight == {active_token: 1}

    service.release_image_slot(active_token)
    assert fake.released == [old_token]
    assert fake.lock_owned_during_release == [False]
    _assert_clean(service, fake)

    # Passing the old alias token on release must also pop the raw gateway
    # lease from the resolved active token's FIFO.
    old_token_2 = "gateway-old-A2-" + "c" * 16
    _set_alias(service, old_token_2, active_token)
    fake.queue(old_token_2)
    assert service._acquire_next_candidate_token() == active_token
    assert list(service._gateway_lease_tokens[active_token]) == [old_token_2]
    service.release_image_slot(old_token_2)
    assert fake.released == [old_token, old_token_2]
    _assert_clean(service, fake)


def test_release_by_rotated_token_finds_mapping_under_old_alias(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    active_token = "late-alias-active-B-" + "j" * 16
    service = _make_service(tmp_path, [active_token])
    fake = _install_gateway(monkeypatch, service)
    old_lease = "late-alias-old-A-" + "k" * 16
    fake.queue(old_lease)
    # Acquire before the alias exists, so both mapping and inflight start under
    # the raw gateway token; then install the alias and release by the new
    # active token.
    assert service._acquire_next_candidate_token() == old_lease
    assert service._image_inflight == {old_lease: 1}
    _set_alias(service, old_lease, active_token)

    service.release_image_slot(active_token)
    assert fake.released == [old_lease]
    assert service._image_inflight == {}
    _assert_clean(service, fake)


def test_mark_image_result_releases_gateway_lease(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    active_token = "mark-active-B-" + "d" * 16
    service = _make_service(tmp_path, [active_token])
    fake = _install_gateway(monkeypatch, service)
    old_token = "mark-gateway-old-" + "e" * 16
    _set_alias(service, old_token, active_token)
    fake.queue(old_token)

    assert service._acquire_next_candidate_token() == active_token
    assert list(service._gateway_lease_tokens[active_token]) == [old_token]
    updated = service.mark_image_result(active_token, True)
    assert updated is not None
    assert fake.released == [old_token]
    _assert_clean(service, fake)

    # mark_image_result called with the old alias token follows the same path.
    old_token_2 = "mark-gateway-old2-" + "f" * 16
    _set_alias(service, old_token_2, active_token)
    fake.queue(old_token_2)
    assert service._acquire_next_candidate_token() == active_token
    updated = service.mark_image_result(old_token_2, True)
    assert updated is not None
    assert fake.released == [old_token, old_token_2]
    _assert_clean(service, fake)


def test_mark_image_result_releases_gateway_lease_even_when_save_raises(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    active_token = "mark-error-active-" + "p" * 16
    service = _make_service(tmp_path, [active_token])
    fake = _install_gateway(monkeypatch, service)
    gateway_lease = "mark-error-gateway-" + "q" * 16
    _set_alias(service, gateway_lease, active_token)
    fake.queue(gateway_lease)
    assert service._acquire_next_candidate_token() == active_token

    def failing_save(*args: Any, **kwargs: Any) -> bool:
        raise RuntimeError("simulated save failure")

    monkeypatch.setattr(service, "_save_accounts", failing_save)
    with pytest.raises(RuntimeError, match="simulated save failure"):
        service.mark_image_result(active_token, True)
    # Slot + gateway lease are released even though the account update failed.
    assert fake.released == [gateway_lease]
    assert service._gateway_lease_tokens == {}
    assert service._image_inflight == {}

    # Conversation.finalize_image_slot calls release_image_slot after a
    # mark_image_result exception; that fallback must not duplicate the release.
    service.release_image_slot(active_token)
    assert fake.released == [gateway_lease]
    _assert_clean(service, fake)


def test_multiple_gateway_leases_pop_fifo_and_duplicate_release_is_idempotent(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    active_token = "fifo-active-B-" + "1" * 16
    service = _make_service(tmp_path, [active_token])
    fake = _install_gateway(monkeypatch, service)
    leases = [f"fifo-gateway-{index}-{'g' * 16}" for index in range(3)]
    for lease in leases:
        _set_alias(service, lease, active_token)
    fake.queue(*leases)

    for _ in range(3):
        assert service._acquire_next_candidate_token() == active_token
    assert list(service._gateway_lease_tokens[active_token]) == leases
    assert service._image_inflight[active_token] == 3

    service.release_image_slot(active_token)
    assert fake.released == [leases[0]]
    service.release_image_slot(leases[1])
    assert fake.released == [leases[0], leases[1]]
    service.release_image_slot(leases[2])
    assert fake.released == leases
    _assert_clean(service, fake)

    # A duplicate release after the slot/lease is gone must not send another
    # gateway release (which could release another request's lease).
    service.release_image_slot(active_token)
    assert fake.released == leases
    _assert_clean(service, fake)


def test_selection_releases_extra_leases_when_aliases_resolve_to_same_active_token(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    active_token = "select-active-B-" + "l" * 16
    service = _make_service(tmp_path, [active_token])
    fake = _install_gateway(monkeypatch, service)
    monkeypatch.setenv("QINGMENG_IMAGE_SELECTION_TRUST_GATEWAY", "1")
    gateway_tokens = [
        f"select-gateway-{index}-{'m' * 16}" for index in range(3)
    ]
    for lease in gateway_tokens:
        _set_alias(service, lease, active_token)
    fake.queue(*gateway_tokens)

    # Power-of-three leases three gateway tokens; all resolve to the same
    # active token.  Selection must release the two extras, keep exactly one
    # slot for the winner, and finalization must release the last lease.
    selected = service.get_available_access_token()
    assert selected == active_token
    assert len(fake.acquired) == 3
    assert len(fake.released) == 2
    assert service._image_inflight == {active_token: 1}
    assert sum(len(queue) for queue in service._gateway_lease_tokens.values()) == 1

    service.mark_image_result(selected, True)
    assert len(fake.released) == 3
    assert sorted(fake.released) == sorted(fake.acquired)
    _assert_clean(service, fake)


def test_selection_releases_first_candidate_if_next_acquire_raises_unexpectedly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    active_token = "select-error-active-" + "n" * 16
    service = _make_service(tmp_path, [active_token])
    fake = _install_gateway(monkeypatch, service)
    old_lease = "select-error-gateway-" + "o" * 16
    _set_alias(service, old_lease, active_token)
    fake.queue(old_lease)

    original_acquire = service._acquire_next_candidate_token
    calls = {"count": 0}

    def flaky_acquire(*args: Any, **kwargs: Any) -> str | None:
        calls["count"] += 1
        if calls["count"] == 2:
            raise RuntimeError("simulated second candidate failure")
        return original_acquire(*args, **kwargs)

    monkeypatch.setattr(service, "_acquire_next_candidate_token", flaky_acquire)
    with pytest.raises(ImageAccountSelectionError):
        service.get_available_access_token()
    assert calls["count"] == 2
    # The first candidate was leased before the second acquisition raised; it
    # must be released rather than stranded as an orphaned gateway lease.
    assert fake.acquired == [old_lease]
    assert fake.released == [old_lease]
    _assert_clean(service, fake)


def test_concurrent_gateway_leases_and_releases_balance_to_zero(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    active_token = "concurrent-active-B-" + "2" * 16
    service = _make_service(tmp_path, [active_token])
    fake = _install_gateway(monkeypatch, service)
    leases = [f"concurrent-gateway-{index}-{'h' * 16}" for index in range(3)]
    for lease in leases:
        _set_alias(service, lease, active_token)
    fake.queue(*leases)
    barrier = threading.Barrier(3)
    acquired: list[str] = []
    errors: list[BaseException] = []

    def acquire_worker() -> None:
        try:
            barrier.wait(timeout=5)
            acquired.append(service._acquire_next_candidate_token())
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [
        threading.Thread(target=acquire_worker, name=f"gw-acquire-{i}", daemon=True)
        for i in range(3)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)
    assert errors == []
    assert acquired == [active_token, active_token, active_token]
    assert len(service._gateway_lease_tokens[active_token]) == 3
    assert service._image_inflight[active_token] == 3

    release_barrier = threading.Barrier(3)

    def release_worker() -> None:
        try:
            release_barrier.wait(timeout=5)
            service.release_image_slot(active_token)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    release_threads = [
        threading.Thread(target=release_worker, name=f"gw-release-{i}", daemon=True)
        for i in range(3)
    ]
    for thread in release_threads:
        thread.start()
    for thread in release_threads:
        thread.join(timeout=5)
    assert errors == []
    assert len(fake.released) == 3
    assert sorted(fake.released) == sorted(leases)
    assert len(set(fake.released)) == 3
    _assert_clean(service, fake)


def test_refreshed_token_rotation_migrates_gateway_lease_mapping(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old_token = "refresh-rot-old-" + "3" * 16
    new_token = "refresh-rot-new-" + "4" * 16
    service = _make_service(tmp_path, [old_token])
    fake = _install_gateway(monkeypatch, service)
    account = service.get_account(old_token)
    assert account is not None
    gateway_old = "refresh-gateway-old-" + "5" * 16
    _set_alias(service, gateway_old, old_token)
    fake.queue(gateway_old)
    assert service._acquire_next_candidate_token() == old_token
    assert service._gateway_lease_tokens[old_token] == deque([gateway_old])

    result = service._apply_refreshed_tokens(
        old_token,
        {"access_token": new_token},
        "test_rotation",
        expected_refresh_token=str(account.get("refresh_token") or ""),
    )
    assert result == new_token
    assert old_token not in service._gateway_lease_tokens
    assert list(service._gateway_lease_tokens[new_token]) == [gateway_old]
    assert service._image_inflight == {new_token: 1}
    assert service.get_account(old_token)["access_token"] == new_token

    service.release_image_slot(old_token)
    assert fake.released == [gateway_old]
    _assert_clean(service, fake)


def test_update_account_rotation_migrates_gateway_lease_mapping(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old_token = "update-rot-old-" + "6" * 16
    new_token = "update-rot-new-" + "7" * 16
    service = _make_service(tmp_path, [old_token])
    fake = _install_gateway(monkeypatch, service)
    gateway_old = "update-gateway-old-" + "8" * 16
    _set_alias(service, gateway_old, old_token)
    fake.queue(gateway_old)
    assert service._acquire_next_candidate_token() == old_token
    assert service._gateway_lease_tokens[old_token] == deque([gateway_old])

    updated = service.update_account(old_token, {"access_token": new_token})
    assert updated is not None
    assert updated["access_token"] == new_token
    assert list(service._gateway_lease_tokens[new_token]) == [gateway_old]
    assert service._image_inflight == {new_token: 1}

    service.release_image_slot(new_token)
    assert fake.released == [gateway_old]
    _assert_clean(service, fake)


def test_deleting_account_cleans_gateway_lease_mapping_and_releases_leases(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    active_token = "delete-active-B-" + "9" * 16
    service = _make_service(tmp_path, [active_token])
    fake = _install_gateway(monkeypatch, service)
    gateway_lease = "delete-gateway-old-" + "a" * 16
    _set_alias(service, gateway_lease, active_token)
    fake.queue(gateway_lease)
    assert service._acquire_next_candidate_token() == active_token
    assert service._gateway_lease_tokens[active_token] == deque([gateway_lease])

    removed = service.delete_accounts([active_token], return_items=False)
    assert removed["removed"] == 1
    assert service._gateway_lease_tokens == {}
    assert service.image_inflight_total() == 0
    # The public delete path releases popped gateway leases after the account
    # lock is released, so by return time the gateway has seen the release.
    assert fake.released == [gateway_lease]
    assert gateway_lease not in fake.active
    _assert_clean(service, fake)


def test_view_publish_preserves_and_rekeys_gateway_lease_mapping(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    active_token = "view-active-B-" + "b" * 16
    service = _make_service(tmp_path, [active_token])
    fake = _install_gateway(monkeypatch, service)
    gateway_lease = "view-gateway-old-" + "c" * 16
    _set_alias(service, gateway_lease, active_token)
    fake.queue(gateway_lease)
    assert service._acquire_next_candidate_token() == active_token

    # A view replacement with the same token keeps the mapping and inflight.
    same_view = deepcopy({token: dict(account) for token, account in service._accounts.items()})
    with service._lock:
        service._apply_account_view_locked(
            same_view,
            persisted_accounts=same_view,
            revision="view-test-preserve",
            snapshot_checked=False,
            preserve_index=True,
        )
    assert list(service._gateway_lease_tokens[active_token]) == [gateway_lease]
    assert service._image_inflight == {active_token: 1}

    # A rotated view moves the mapping to the new token; releasing via the old
    # token still pairs with the raw gateway lease.
    new_token = "view-rotated-new-" + "d" * 16
    rotated_view = {
        (new_token if token == active_token else token): dict(account)
        for token, account in service._accounts.items()
    }
    rotated_view[new_token]["access_token"] = new_token
    with service._lock:
        service._apply_account_view_locked(
            rotated_view,
            persisted_accounts=rotated_view,
            revision="view-test-rotated",
            snapshot_checked=False,
            preserve_index=True,
        )
    assert active_token not in service._gateway_lease_tokens
    assert list(service._gateway_lease_tokens[new_token]) == [gateway_lease]
    assert service._image_inflight == {new_token: 1}

    service.release_image_slot(active_token)
    assert fake.released == [gateway_lease]
    _assert_clean(service, fake)


def test_local_path_release_fallback_is_best_effort_and_idempotent(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    active_token = "local-active-B-" + "e" * 16
    service = _make_service(tmp_path, [active_token])
    fake = _install_gateway(monkeypatch, service)
    # Force the local index path while the gateway is configured.
    monkeypatch.setattr(service, "gateway_auth_bypass_remaining", lambda: 1.0)

    leased = service._acquire_next_candidate_token()
    assert leased == active_token
    assert fake.acquired == []
    assert service._gateway_lease_tokens == {}
    assert service._image_inflight == {active_token: 1}

    service.release_image_slot(active_token)
    # Existing best-effort fallback: resolved token is sent once; the gateway
    # ignores an unknown lease and does not raise.
    assert fake.released == [active_token]
    _assert_clean(service, fake)

    # Duplicate release with no local slot and no mapped lease must not emit a
    # second gateway release.
    service.release_image_slot(active_token)
    assert fake.released == [active_token]
    _assert_clean(service, fake)


def test_gateway_lease_after_deadline_is_released_and_deadline_raised(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    active_token = "deadline-active-B-" + "f" * 16
    service = _make_service(tmp_path, [active_token])
    fake = _install_gateway(monkeypatch, service)
    late_lease = "deadline-gateway-late-" + "g" * 16
    fake.queue(late_lease)
    fake.acquire_delay = 0.08

    with pytest.raises(ImageAccountSelectionError) as exc_info:
        service._acquire_next_candidate_token(
            deadline_monotonic=time.monotonic() + 0.02,
        )
    assert exc_info.value.kind == "deadline_exceeded"
    assert fake.released == [late_lease]
    assert service._gateway_lease_tokens == {}
    assert service._image_inflight == {}
    _assert_clean(service, fake)


def test_gateway_lease_is_released_when_local_recording_raises(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    active_token = "exception-active-B-" + "h" * 16
    service = _make_service(tmp_path, [active_token])
    fake = _install_gateway(monkeypatch, service)
    error_lease = "exception-gateway-old-" + "i" * 16
    _set_alias(service, error_lease, active_token)
    fake.queue(error_lease)

    def broken_resolve(token: str) -> str:
        raise RuntimeError("simulated alias resolver failure")

    monkeypatch.setattr(service, "_resolve_access_token_unlocked", broken_resolve)
    with pytest.raises(RuntimeError, match="simulated alias resolver failure"):
        service._acquire_next_candidate_token()
    assert fake.released == [error_lease]
    assert service._gateway_lease_tokens == {}
    assert service._image_inflight == {}
    _assert_clean(service, fake)
