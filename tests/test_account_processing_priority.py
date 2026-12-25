from __future__ import annotations

import threading
import time

from services import account_processing


from services.account_processing import foreground_reserve


def test_foreground_reserve_is_twenty_on_production_capacity() -> None:
    assert foreground_reserve(512) == 20
    assert foreground_reserve(128) == 20
    assert foreground_reserve(32) == 6
    assert foreground_reserve(5) == 1


def test_priority_slot_reserves_headroom(monkeypatch) -> None:
    monkeypatch.setattr(account_processing, "account_processing_concurrency", lambda: 5)
    limiter = account_processing.AccountProcessingLimiter()
    priority_held = threading.Event()
    release_priority = threading.Event()
    normal_acquired = threading.Event()

    def priority_worker() -> None:
        with limiter.priority_slot():
            priority_held.set()
            release_priority.wait(2.0)

    def normal_worker() -> None:
        with limiter.slot():
            normal_acquired.set()

    priority = threading.Thread(target=priority_worker)
    priority.start()
    assert priority_held.wait(2.0)

    normal = threading.Thread(target=normal_worker)
    normal.start()
    # While a foreground request is active the normal (batch) path is capped at
    # limit - reserve, but there is still headroom for it here.
    assert normal_acquired.wait(2.0)

    release_priority.set()
    priority.join(2.0)
    normal.join(2.0)


def test_batch_slots_always_leave_priority_headroom(monkeypatch) -> None:
    monkeypatch.setattr(account_processing, "account_processing_concurrency", lambda: 5)
    limiter = account_processing.AccountProcessingLimiter()
    acquired: list[int] = []
    acquired_lock = threading.Lock()
    release = threading.Event()
    slots = [threading.Event() for _ in range(5)]

    def batch_worker(index: int) -> None:
        with limiter.slot():
            with acquired_lock:
                acquired.append(index)
            slots[index].set()
            release.wait(2.0)

    threads = [threading.Thread(target=batch_worker, args=(index,)) for index in range(5)]
    for thread in threads:
        thread.start()

    # limit=5 reserves one slot, so only four batch workers may run at once.
    assert all(slots[index].wait(2.0) for index in range(4))
    assert not slots[4].wait(0.3)

    priority_acquired: list[float] = []

    def priority_worker() -> None:
        with limiter.priority_slot():
            priority_acquired.append(time.monotonic())

    priority = threading.Thread(target=priority_worker)
    priority.start()
    priority.join(1.0)
    assert priority_acquired

    release.set()
    priority.join(2.0)
    for thread in threads:
        thread.join(2.0)
    with acquired_lock:
        assert sorted(acquired) == [0, 1, 2, 3, 4]
