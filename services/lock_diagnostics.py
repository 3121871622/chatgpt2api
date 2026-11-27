# Timing-aware lock: finds out who holds the account lock for seconds.
#
# Drop-in replacement for threading.Lock (also valid for threading.Condition).
# It records, per acquire/release, how long the caller waited and how long the
# lock was held, and which function held it. Slow events are kept in a small
# ring buffer and reported through an optional callback.
#
# ``fair=True`` switches to FIFO hand-off.  A plain ``threading.Lock`` is
# unfair: with a steady stream of short holders a single reader can starve for
# tens of seconds (measured 2026-11-28: account lock max_wait 87s, 20k slow
# waits, image requests dying with 503 task_interrupted while every individual
# hold stayed under 1.6s).  FIFO bounds a waiter to the holders queued ahead of
# it instead of letting new arrivals barge in front.
from __future__ import annotations

import sys
import threading
import time
from collections import deque
from typing import Callable


def _caller_label() -> str:
    frame = sys._getframe(1)
    while frame is not None and frame.f_globals.get('__name__') == __name__:
        frame = frame.f_back
    if frame is None:
        return 'unknown'
    return f'{frame.f_code.co_name}:{frame.f_lineno}'


class InstrumentedLock:
    def __init__(
        self,
        name: str = 'lock',
        *,
        slow_seconds: float = 1.0,
        on_slow: Callable[[dict], None] | None = None,
        fair: bool = False,
    ) -> None:
        self._lock = threading.Lock()
        self.name = name
        self._slow_seconds = float(slow_seconds)
        self._on_slow = on_slow
        self._fair = bool(fair)
        # FIFO hand-off state (fair mode only).  ``_meta`` guards the queue and
        # the owner flag; ``_waiters`` holds one Event per blocked thread and is
        # ordered by arrival time.
        self._meta = threading.Lock()
        self._waiters: deque[threading.Event] = deque()
        self._owned = False
        self._holder = ''
        self._held_since = 0.0
        self._max_wait = 0.0
        self._max_hold = 0.0
        self._slow_waits = 0
        self._slow_holds = 0
        self._events: deque[dict] = deque(maxlen=20)

    # ------------------------------------------------------------- acquiring

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        if self._fair:
            return self._acquire_fair(blocking=blocking, timeout=timeout)
        started = time.monotonic()
        blocker = ''
        if not self._lock.acquire(False):
            if not blocking:
                return False
            blocker = self._holder
            if not self._lock.acquire(True, timeout):
                return False
        self._record_acquired(started, blocker)
        return True

    def _acquire_fair(self, *, blocking: bool, timeout: float) -> bool:
        started = time.monotonic()
        blocker = ''
        with self._meta:
            if not self._owned and not self._waiters:
                self._owned = True
                self._mark_owner()
                waiter = None
            else:
                if not blocking:
                    return False
                waiter = threading.Event()
                self._waiters.append(waiter)
                blocker = self._holder
        if waiter is not None:
            deadline = (
                None if timeout is None or timeout < 0 else started + timeout
            )
            while True:
                with self._meta:
                    if self._waiters and self._waiters[0] is waiter and not self._owned:
                        self._waiters.popleft()
                        self._owned = True
                        self._mark_owner()
                        break
                remaining = None
                if deadline is not None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        handed_off = False
                        with self._meta:
                            try:
                                self._waiters.remove(waiter)
                            except ValueError:
                                # A concurrent release already popped us and
                                # handed the lock over: keep it instead of
                                # leaking ownership.
                                handed_off = True
                            else:
                                # Removal may have exposed a new head that the
                                # last release did not signal.
                                if self._waiters and not self._owned:
                                    self._waiters[0].set()
                        if handed_off:
                            break
                        return False
                waiter.wait(remaining)
                waiter.clear()
        self._record_acquired(started, blocker)
        return True

    def _mark_owner(self) -> None:
        # Diagnostics only: the fair path keeps ownership in ``_owned`` and
        # ``_holder`` mirrors it for the load endpoint.
        self._holder = _caller_label()

    def _record_acquired(self, started: float, blocker: str) -> None:
        label = self._holder if self._fair else _caller_label()
        now = time.monotonic()
        waited = now - started
        if not self._fair:
            self._holder = label
        self._held_since = now
        if waited > self._max_wait:
            self._max_wait = waited
        if waited >= self._slow_seconds:
            self._slow_waits += 1
            self._emit('slow_wait', label, waited, blocker)

    # ------------------------------------------------------------- releasing

    def release(self) -> None:
        held = time.monotonic() - self._held_since
        holder = self._holder
        slow = held >= self._slow_seconds
        if held > self._max_hold:
            self._max_hold = held
        if slow:
            self._slow_holds += 1
        self._holder = ''
        if self._fair:
            with self._meta:
                if not self._owned:
                    raise RuntimeError(f'{self.name} lock released when not owned')
                self._owned = False
                if self._waiters:
                    self._waiters[0].set()
        else:
            self._lock.release()
        if slow:
            self._emit('slow_hold', holder, held, '')

    def locked(self) -> bool:
        if self._fair:
            with self._meta:
                return self._owned
        return self._lock.locked()

    def __enter__(self) -> 'InstrumentedLock':
        self.acquire()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.release()

    # ------------------------------------------------------------ diagnostics

    def _emit(self, kind: str, label: str, seconds: float, blocker: str) -> None:
        event = {
            'kind': kind,
            'lock': self.name,
            'caller': label,
            'blocked_by': blocker,
            'seconds': round(seconds, 3),
            'at': round(time.time(), 3),
        }
        self._events.append(event)
        if self._on_slow is not None:
            try:
                self._on_slow(event)
            except Exception:
                pass

    def snapshot(self) -> dict:
        holder = self._holder
        held_for = (
            round((time.monotonic() - self._held_since) * 1000)
            if holder
            else 0
        )
        return {
            'name': self.name,
            'slow_threshold_ms': round(self._slow_seconds * 1000),
            'max_wait_ms': round(self._max_wait * 1000),
            'max_hold_ms': round(self._max_hold * 1000),
            'slow_waits': self._slow_waits,
            'slow_holds': self._slow_holds,
            'current_holder': holder,
            'current_held_ms': held_for,
            'fifo': self._fair,
            'recent_slow': list(self._events),
        }
