import threading
import time

from services.lock_diagnostics import InstrumentedLock


def test_records_slow_hold_and_holder():
    events = []
    lock = InstrumentedLock('t', slow_seconds=0.05, on_slow=events.append)

    def hold_it():
        with lock:
            time.sleep(0.12)

    hold_it()
    snap = lock.snapshot()
    assert snap['slow_holds'] == 1
    assert snap['max_hold_ms'] >= 100
    assert snap['current_holder'] == ''
    assert events[-1]['kind'] == 'slow_hold'
    assert events[-1]['caller'].startswith('hold_it')


def test_records_slow_wait_and_names_the_blocker():
    events = []
    lock = InstrumentedLock('t', slow_seconds=0.05, on_slow=events.append)
    started = threading.Event()

    def holder_fn():
        with lock:
            started.set()
            time.sleep(0.15)

    thread = threading.Thread(target=holder_fn)
    thread.start()
    started.wait(2)
    with lock:
        pass
    thread.join(2)
    waits = [event for event in events if event['kind'] == 'slow_wait']
    assert waits
    assert waits[0]['blocked_by'].startswith('holder_fn')
    assert lock.snapshot()['slow_waits'] >= 1


def test_fast_use_is_not_reported():
    events = []
    lock = InstrumentedLock('t', slow_seconds=1.0, on_slow=events.append)
    for _ in range(100):
        with lock:
            pass
    assert events == []
    assert lock.snapshot()['slow_holds'] == 0


def test_non_blocking_acquire_fails_while_held():
    lock = InstrumentedLock('t')
    assert lock.acquire() is True
    assert lock.acquire(False) is False
    lock.release()
    assert lock.acquire(False) is True
    lock.release()


def test_works_as_condition_lock():
    lock = InstrumentedLock('t')
    cond = threading.Condition(lock)
    flag = []

    def waiter():
        with cond:
            cond.wait_for(lambda: bool(flag), timeout=2)

    thread = threading.Thread(target=waiter)
    thread.start()
    time.sleep(0.05)
    with cond:
        flag.append(1)
        cond.notify_all()
    thread.join(2)
    assert not thread.is_alive()
    assert lock.locked() is False
