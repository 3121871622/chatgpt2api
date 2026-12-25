"""FIFO hand-off mode of ``InstrumentedLock``.

The account lock switched to ``fair=True`` because a plain ``threading.Lock``
starved readers behind a continuous stream of short writers (measured
2026-11-28: 87s max wait, 20k slow waits, image requests failing with 503 after
waiting for a pool read).  These tests pin the fair mode's contract: mutual
exclusion, FIFO order, timeout behaviour, ``Condition`` compatibility and the
diagnostics counters.
"""
import threading
import time

from services.lock_diagnostics import InstrumentedLock


def test_fair_lock_provides_mutual_exclusion():
    lock = InstrumentedLock("fair", fair=True)
    counter = 0
    iterations = 200

    def worker():
        nonlocal counter
        for _ in range(iterations):
            with lock:
                value = counter
                time.sleep(0)
                counter = value + 1

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert counter == 8 * iterations


def test_fair_lock_hands_off_in_arrival_order():
    lock = InstrumentedLock("fair", fair=True)
    lock.acquire()
    order: list[int] = []
    started = [threading.Event() for _ in range(3)]

    def waiter(index: int):
        started[index].wait(5)
        with lock:
            order.append(index)

    threads = [
        threading.Thread(target=waiter, args=(index,)) for index in range(3)
    ]
    for index, thread in enumerate(threads):
        thread.start()
        started[index].set()
        # Give the thread time to queue up before the next arrival.
        time.sleep(0.15)
    lock.release()
    for thread in threads:
        thread.join(timeout=10)
    assert order == [0, 1, 2]


def test_fair_lock_timeout_returns_false_and_keeps_queue_intact():
    lock = InstrumentedLock("fair", fair=True)
    lock.acquire()
    result: list[bool] = []

    def timed():
        result.append(lock.acquire(timeout=0.2))

    thread = threading.Thread(target=timed)
    thread.start()
    thread.join(timeout=5)
    assert result == [False]

    # The timed-out waiter must not leave ownership dangling.
    lock.release()
    assert lock.acquire(timeout=1) is True
    lock.release()


def test_fair_lock_non_blocking_acquire():
    lock = InstrumentedLock("fair", fair=True)
    assert lock.acquire(blocking=False) is True
    assert lock.acquire(blocking=False) is False
    lock.release()


def test_fair_lock_works_as_condition_lock():
    lock = InstrumentedLock("fair", fair=True)
    condition = threading.Condition(lock)
    state = {"ready": False}

    def consumer():
        with condition:
            deadline = time.monotonic() + 5
            while not state["ready"] and time.monotonic() < deadline:
                condition.wait(0.1)

    thread = threading.Thread(target=consumer)
    thread.start()
    time.sleep(0.1)
    with condition:
        state["ready"] = True
        condition.notify_all()
    thread.join(timeout=10)
    assert not thread.is_alive()
    assert state["ready"] is True


def test_fair_lock_records_diagnostics():
    lock = InstrumentedLock("fair", slow_seconds=0.0, fair=True)
    with lock:
        pass
    snapshot = lock.snapshot()
    assert snapshot["name"] == "fair"
    assert snapshot["fifo"] is True
    assert snapshot["slow_waits"] >= 1
