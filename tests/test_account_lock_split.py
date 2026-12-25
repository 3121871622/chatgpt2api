"""1.9.57: image slot lock split from the global account lock.

Image selection, slot waiting and slot release used to share the global
account lock (via ``Condition(self._lock)``).  A small image burst could then
queue every get_account()/batch read behind image slot timing.  These tests pin
the lock split: the image path must not take the account lock, waits must be
fair and deadlines must still work, and token rotation / snapshot refresh must
keep inflight counts and aliases intact.
"""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import pytest

import services.account_service as account_module
from services.account_service import AccountService, ImageAccountSelectionError
from services.storage.database_storage import DatabaseStorageBackend


def _wait_until(predicate: Any, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture()
def service(tmp_path: Path) -> AccountService:
    instance = AccountService(
        DatabaseStorageBackend(f"sqlite:///{(tmp_path / 'lock-split.db').as_posix()}"),
    )
    instance.add_account_items(
        [
            {
                "access_token": f"split-token-{index}-{'x' * 24}",
                "refresh_token": f"split-refresh-{index}",
                "email": f"split{index}@example.com",
                "status": "正常",
                "quota": 10,
                "image_quota_unknown": False,
                "type": "free",
                "source_type": "web",
            }
            for index in range(4)
        ],
        return_items=False,
    )
    return instance


@contextmanager
def _hold_account_lock(service: AccountService) -> Iterator[threading.Event]:
    """Hold the global account lock in another thread for the block duration."""
    entered = threading.Event()
    release = threading.Event()

    def holder() -> None:
        with service._lock:
            entered.set()
            release.wait(3)

    thread = threading.Thread(target=holder, name="account-lock-holder", daemon=True)
    thread.start()
    assert entered.wait(2), "lock holder did not acquire the account lock"
    try:
        yield release
    finally:
        release.set()
        thread.join(timeout=2)


def _acquire_in_thread(service: AccountService, **kwargs: Any) -> dict[str, Any]:
    result: dict[str, Any] = {}

    def run() -> None:
        try:
            result["token"] = service._acquire_next_candidate_token(**kwargs)
        except BaseException as exc:  # noqa: BLE001
            result["error"] = exc

    thread = threading.Thread(target=run, name="image-acquire", daemon=True)
    thread.start()
    result["thread"] = thread
    return result


def test_get_account_is_not_blocked_while_image_selection_holds_image_lock(
    service: AccountService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: image selection used to hold the global account lock."""
    entered = threading.Event()
    release = threading.Event()
    original_acquire = service._selection_index.acquire

    def slow_acquire(*args: Any, **kwargs: Any) -> str | None:
        entered.set()
        release.wait(3)
        return original_acquire(*args, **kwargs)

    monkeypatch.setattr(service._selection_index, "acquire", slow_acquire)
    diagnostics_before = service.lock_diagnostics()
    result = _acquire_in_thread(service, wait=False)
    assert entered.wait(2), "image selection did not reach the selection index"

    read_done = threading.Event()
    read_result: dict[str, Any] = {}

    def read() -> None:
        read_result["account"] = service.get_account("split-token-0-" + "x" * 24)
        read_done.set()

    reader = threading.Thread(target=read, name="get-account", daemon=True)
    reader.start()
    try:
        assert read_done.wait(1.0), "get_account blocked behind image selection"
        assert read_result["account"]["access_token"].startswith("split-token-0-")
        assert (
            service.lock_diagnostics()["slow_waits"]
            == diagnostics_before["slow_waits"]
        )
    finally:
        release.set()
        reader.join(timeout=2)
        result["thread"].join(timeout=2)
    assert "error" not in result
    assert result["token"] in {account["access_token"] for account in service.list_accounts()}


def test_get_account_is_not_blocked_while_image_slot_release_holds_image_lock(
    service: AccountService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entered = threading.Event()
    release = threading.Event()
    original_release = service._selection_index.release

    def slow_release(*args: Any, **kwargs: Any) -> None:
        entered.set()
        release.wait(3)
        return original_release(*args, **kwargs)

    leased = service._acquire_next_candidate_token()
    assert leased
    monkeypatch.setattr(service._selection_index, "release", slow_release)
    diagnostics_before = service.lock_diagnostics()
    release_result: dict[str, Any] = {}

    def release_slot() -> None:
        service.release_image_slot(leased)
        release_result["done"] = True

    releaser = threading.Thread(target=release_slot, name="image-release", daemon=True)
    releaser.start()
    assert entered.wait(2), "release_image_slot did not reach the selection index"

    read_done = threading.Event()
    read_result: dict[str, Any] = {}

    def read() -> None:
        read_result["account"] = service.get_account(leased)
        read_done.set()

    reader = threading.Thread(target=read, name="get-account", daemon=True)
    reader.start()
    try:
        assert read_done.wait(1.0), "get_account blocked behind image slot release"
        assert read_result["account"]["access_token"] == leased
        assert (
            service.lock_diagnostics()["slow_waits"]
            == diagnostics_before["slow_waits"]
        )
    finally:
        release.set()
        reader.join(timeout=2)
        releaser.join(timeout=2)
    assert release_result == {"done": True}
    assert service._image_inflight == {}


def test_image_selection_does_not_take_account_lock(
    service: AccountService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A local image acquire must complete while another thread holds _lock."""
    tokens = service.list_tokens()
    with _hold_account_lock(service):
        started = time.perf_counter()
        result = _acquire_in_thread(service, wait=False)
        result["thread"].join(timeout=1.0)
        assert not result["thread"].is_alive(), "image acquire blocked on the account lock"
        elapsed = time.perf_counter() - started
        assert "error" not in result
        assert result["token"] in tokens
        assert elapsed < 1.0
    if result.get("token"):
        service.release_image_slot(result["token"])


def test_waiting_image_request_does_not_hold_account_lock_and_wakes_on_release(
    service: AccountService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Make exactly one account image-ready so the second acquire waits for it.
    all_tokens = service.list_tokens()
    keeper = all_tokens[0]
    with service._lock:
        for token in all_tokens[1:]:
            account = dict(service._accounts[token])
            account["status"] = "禁用"
            service._accounts[token] = account
    leased = service._acquire_next_candidate_token()
    assert leased == keeper

    waiter = _acquire_in_thread(
        service,
        deadline_monotonic=time.monotonic() + 5,
    )
    assert _wait_until(lambda: service._image_slot_waiting == 1, timeout=2)
    diagnostics_before = service.lock_diagnostics()

    read_done = threading.Event()

    def read() -> None:
        assert service.get_account(keeper) is not None
        read_done.set()

    reader = threading.Thread(target=read, name="waiter-reader", daemon=True)
    reader.start()
    try:
        assert read_done.wait(1.0), "get_account queued behind waiting image request"
        assert (
            service.lock_diagnostics()["slow_waits"]
            == diagnostics_before["slow_waits"]
        )
    finally:
        service.release_image_slot(leased)
    waiter["thread"].join(timeout=5)
    reader.join(timeout=2)
    assert "error" not in waiter
    assert waiter["token"] == keeper
    assert _wait_until(lambda: service._image_slot_waiting == 0, timeout=2)
    service.release_image_slot(waiter["token"])
    assert service.image_inflight_total() == 0


def test_image_slot_waiters_do_not_starve_under_reacquire_loop(
    service: AccountService,
) -> None:
    """Workers that keep re-acquiring must queue behind waiting requests."""
    tokens = service.list_tokens()
    # Only two slots total; six workers loop acquire/hold/release.
    with service._lock:
        for token in tokens[2:]:
            account = dict(service._accounts[token])
            account["status"] = "禁用"
            service._accounts[token] = account

    stop = threading.Event()
    leases: dict[int, int] = {}
    errors: list[BaseException] = []
    guard = threading.Lock()

    def worker(index: int) -> None:
        try:
            while not stop.is_set():
                token = service._acquire_next_candidate_token(
                    deadline_monotonic=time.monotonic() + 5,
                )
                with guard:
                    leases[index] = leases.get(index, 0) + 1
                time.sleep(0.01)
                service.release_image_slot(token)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    workers = [
        threading.Thread(target=worker, args=(index,), name=f"slot-worker-{index}", daemon=True)
        for index in range(6)
    ]
    for thread in workers:
        thread.start()
    time.sleep(0.7)
    stop.set()
    for thread in workers:
        thread.join(timeout=8)

    assert errors == []
    assert all(not thread.is_alive() for thread in workers)
    assert all(leases.get(index, 0) >= 1 for index in range(6)), leases
    assert service.image_inflight_total() == 0
    assert _wait_until(lambda: service._image_slot_waiting == 0, timeout=2)


def test_rotation_moves_inflight_alias_and_selection_saturation(
    service: AccountService,
) -> None:
    first = service._acquire_next_candidate_token()
    assert first
    account = service.get_account(first)
    assert account is not None
    new_token = f"rotated-{first}-{'y' * 12}"
    rotated = service._apply_refreshed_tokens(
        first,
        {"access_token": new_token},
        "lock_split_test",
        expected_refresh_token=str(account.get("refresh_token") or ""),
    )
    assert rotated == new_token

    # Inflight and the rotation alias moved with the token.
    assert service._image_inflight == {new_token: 1}
    assert first not in service._image_inflight
    assert service.get_account(first)["access_token"] == new_token
    stats = service._selection_index.stats()
    assert stats["inflight"] == 1
    assert stats["saturated"] == 1

    # The rotated token stays at max_concurrency until its slot is released;
    # the next local lease must come from another account.
    second = service._acquire_next_candidate_token(wait=False)
    assert second and second != new_token and second != first
    service.release_image_slot(first)
    service.release_image_slot(second)
    assert service._image_inflight == {}
    assert service._image_slot_waiting == 0


def test_snapshot_refresh_rotation_preserves_inflight_alias_and_saturation(
    service: AccountService,
) -> None:
    first = service._acquire_next_candidate_token()
    assert first
    account = service.get_account(first)
    assert account is not None
    new_token = f"snapshot-rotated-{first}-{'z' * 12}"

    loaded: dict[str, dict[str, Any]] = {}
    for record in service.list_accounts():
        item = {
            key: value
            for key, value in record.items()
            if key != "image_inflight"
        }
        if record["access_token"] == first:
            item["access_token"] = new_token
            loaded[new_token] = item
        else:
            loaded[record["access_token"]] = item

    with service._lock:
        service._apply_account_view_locked(
            loaded,
            persisted_accounts=loaded,
            revision="lock-split-snapshot-2",
        )

    assert service._image_inflight == {new_token: 1}
    assert service.get_account(first)["access_token"] == new_token
    stats = service._selection_index.stats()
    assert stats["inflight"] == 1
    assert stats["saturated"] == 1

    second = service._acquire_next_candidate_token(wait=False)
    assert second and second != new_token and second != first
    service.release_image_slot(first)
    service.release_image_slot(second)
    assert service._image_inflight == {}
    assert service.image_inflight_total() == 0


def test_manual_token_replacement_moves_inflight_alias_and_saturation(
    service: AccountService,
) -> None:
    first = service._acquire_next_candidate_token()
    assert first
    new_token = f"manual-rotated-{first}-{'w' * 12}"
    updated = service.update_account(
        first,
        {"access_token": new_token},
        quiet=True,
    )
    assert updated is not None
    assert updated["access_token"] == new_token
    assert service._image_inflight == {new_token: 1}
    assert service.get_account(first)["access_token"] == new_token
    stats = service._selection_index.stats()
    assert stats["inflight"] == 1
    assert stats["saturated"] == 1

    second = service._acquire_next_candidate_token(wait=False)
    assert second and second != new_token and second != first
    service.release_image_slot(first)
    service.release_image_slot(second)
    assert service._image_inflight == {}
    assert service.image_inflight_total() == 0


def test_gateway_fast_path_mirrors_inflight_and_release_under_image_lock(
    service: AccountService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tokens = service.list_tokens()
    target = tokens[0]
    old_lease = "gateway-old-lease"
    with service._lock:
        service._token_aliases[old_lease] = target
    monkeypatch.setattr(account_module._gw, "is_enabled", lambda: True)
    monkeypatch.setattr(account_module._gw, "acquire", lambda **kwargs: old_lease)
    released: list[str] = []
    monkeypatch.setattr(
        account_module._gw,
        "release",
        lambda token, *, limit=1: released.append(token),
    )

    # The gateway fast path must not need the global account lock either.
    with _hold_account_lock(service):
        leased = service._acquire_next_candidate_token(wait=False)
    assert leased == target
    assert service._image_inflight == {target: 1}
    assert service._image_slot_waiting == 0

    service.release_image_slot(old_lease)
    assert service._image_inflight == {}
    # Release must use the raw token the gateway leased, not the alias-resolved
    # token returned to the caller (1.9.59 gateway lease pairing fix).
    assert released == [old_lease]
    assert service._gateway_lease_tokens == {}


def test_image_wait_deadline_still_raises_and_releases_waiter_count(
    service: AccountService,
) -> None:
    tokens = service.list_tokens()
    with service._lock:
        for token in tokens[1:]:
            account = dict(service._accounts[token])
            account["status"] = "禁用"
            service._accounts[token] = account
    leased = service._acquire_next_candidate_token()
    assert leased
    started = time.monotonic()
    with pytest.raises(ImageAccountSelectionError) as excinfo:
        service._acquire_next_candidate_token(
            deadline_monotonic=time.monotonic() + 0.15,
        )
    assert excinfo.value.kind == "deadline_exceeded"
    assert time.monotonic() - started < 1.5
    assert service._image_slot_waiting == 0
    service.release_image_slot(leased)
    assert service.image_inflight_total() == 0


def test_image_burst_plus_readers_keeps_account_lock_free_of_slow_waits(
    service: AccountService,
) -> None:
    tokens = service.list_tokens()
    diagnostics_before = service.lock_diagnostics()
    stop = threading.Event()
    errors: list[BaseException] = []

    def image_worker() -> None:
        try:
            while not stop.is_set():
                token = service._acquire_next_candidate_token(
                    deadline_monotonic=time.monotonic() + 5,
                )
                if not token:
                    continue
                try:
                    time.sleep(0.005)
                finally:
                    service.release_image_slot(token)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    def reader() -> None:
        try:
            cursor = 0
            while not stop.is_set():
                account = service.get_account(tokens[cursor % len(tokens)])
                if account is None:
                    raise AssertionError("account vanished during image burst")
                cursor += 1
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [
        threading.Thread(target=image_worker, name=f"burst-image-{i}", daemon=True)
        for i in range(8)
    ] + [
        threading.Thread(target=reader, name=f"burst-reader-{i}", daemon=True)
        for i in range(2)
    ]
    for thread in threads:
        thread.start()
    time.sleep(0.5)
    stop.set()
    for thread in threads:
        thread.join(timeout=8)

    assert errors == []
    assert all(not thread.is_alive() for thread in threads)
    diagnostics = service.lock_diagnostics()
    assert diagnostics["slow_waits"] == diagnostics_before["slow_waits"]
    assert diagnostics["slow_holds"] == diagnostics_before["slow_holds"]
    assert service.image_inflight_total() == 0
