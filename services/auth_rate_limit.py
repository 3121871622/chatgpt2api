"""Thread-safe in-process throttles shared by the portal auth endpoints.

The application runs as a single uvicorn process (the Dockerfile starts it
without ``--workers``), so per-process memory is enough to stop online guessing
and e-mail flooding.  A restart clears the counters; a multi-worker or
multi-instance deployment would need a shared store with the same interface.

Every limiter bounds the number of keys it remembers, so rotating IP addresses
or e-mail addresses cannot grow memory without bound.
"""
from __future__ import annotations

import math
import threading
import time
from collections import deque
from typing import Callable


class RateLimitDecision:
    """Result of one rate-limit operation (immutable by convention)."""

    __slots__ = ("allowed", "retry_after", "remaining")

    def __init__(self, allowed: bool, retry_after: int = 0, remaining: int = 0) -> None:
        self.allowed = bool(allowed)
        self.retry_after = int(retry_after)
        self.remaining = int(remaining)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (
            f"RateLimitDecision(allowed={self.allowed}, "
            f"retry_after={self.retry_after}, remaining={self.remaining})"
        )


class FailureDecision:
    """Result of recording a failed attempt."""

    __slots__ = ("locked", "retry_after", "failures")

    def __init__(self, locked: bool, retry_after: int = 0, failures: int = 0) -> None:
        self.locked = bool(locked)
        self.retry_after = int(retry_after)
        self.failures = int(failures)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (
            f"FailureDecision(locked={self.locked}, "
            f"retry_after={self.retry_after}, failures={self.failures})"
        )


class SlidingWindowLimiter:
    """At most ``limit`` events per key inside a rolling ``window_seconds``."""

    def __init__(
        self,
        limit: int,
        window_seconds: float,
        *,
        name: str = "",
        max_keys: int = 20_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if limit < 1:
            raise ValueError("limit must be >= 1")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be > 0")
        self.limit = int(limit)
        self.window = float(window_seconds)
        self.name = name
        self._max_keys = max(1, int(max_keys))
        self._clock = clock
        self._lock = threading.Lock()
        self._events: dict[str, deque[float]] = {}

    # -- internals (caller holds self._lock) ---------------------------------
    def _prune_locked(self, key: str, now: float) -> deque[float] | None:
        events = self._events.get(key)
        if events is None:
            return None
        cutoff = now - self.window
        while events and events[0] <= cutoff:
            events.popleft()
        if not events:
            self._events.pop(key, None)
            return None
        return events

    def _evict_locked(self, now: float) -> None:
        if len(self._events) < self._max_keys:
            return
        for key in list(self._events):
            self._prune_locked(key, now)
        # dict preserves insertion order, so the oldest bucket goes first.
        while len(self._events) >= self._max_keys and self._events:
            self._events.pop(next(iter(self._events)), None)

    # -- public API -----------------------------------------------------------
    def check(self, key: str) -> RateLimitDecision:
        """Peek at the current budget without consuming any of it."""
        with self._lock:
            now = self._clock()
            events = self._prune_locked(str(key), now)
            if events is None:
                return RateLimitDecision(True, 0, self.limit)
            if len(events) >= self.limit:
                retry = max(1, math.ceil(events[0] + self.window - now))
                return RateLimitDecision(False, retry, 0)
            return RateLimitDecision(True, 0, self.limit - len(events))

    def hit(self, key: str) -> RateLimitDecision:
        """Consume one unit for ``key``; returns whether the request may pass."""
        with self._lock:
            now = self._clock()
            events = self._prune_locked(str(key), now)
            if events is None:
                self._evict_locked(now)
                events = deque()
                self._events[str(key)] = events
            if len(events) >= self.limit:
                retry = max(1, math.ceil(events[0] + self.window - now))
                return RateLimitDecision(False, retry, 0)
            events.append(now)
            return RateLimitDecision(True, 0, self.limit - len(events))

    def retry_after(self, key: str) -> int:
        """Seconds until the next event would be allowed (0 when allowed now)."""
        with self._lock:
            now = self._clock()
            events = self._prune_locked(str(key), now)
            if events is None or len(events) < self.limit:
                return 0
            return max(1, math.ceil(events[0] + self.window - now))

    def reset(self, key: str) -> None:
        with self._lock:
            self._events.pop(str(key), None)

    def clear(self) -> None:
        with self._lock:
            self._events.clear()


class _FailureEntry:
    __slots__ = ("events", "locked_until")

    def __init__(self) -> None:
        self.events: deque[float] = deque()
        self.locked_until: float = 0.0


class FailureLockout:
    """Lock a key after ``max_failures`` failures inside a rolling window.

    A lock lasts ``lock_seconds``.  Once the lock expires the key starts with a
    clean slate.  ``check`` only reports; ``record_failure`` counts and may
    flip the key into the locked state.  ``reset`` is called after a success.
    """

    def __init__(
        self,
        max_failures: int,
        lock_seconds: float,
        *,
        window_seconds: float | None = None,
        name: str = "",
        max_keys: int = 20_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_failures < 1:
            raise ValueError("max_failures must be >= 1")
        if lock_seconds <= 0:
            raise ValueError("lock_seconds must be > 0")
        self.max_failures = int(max_failures)
        self.lock_seconds = float(lock_seconds)
        self.window = float(window_seconds if window_seconds is not None else lock_seconds)
        self.name = name
        self._max_keys = max(1, int(max_keys))
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: dict[str, _FailureEntry] = {}

    def _prune_locked(self, key: str, entry: _FailureEntry, now: float) -> None:
        cutoff = now - self.window
        while entry.events and entry.events[0] <= cutoff:
            entry.events.popleft()

    def _locked_retry_locked(self, entry: _FailureEntry, now: float) -> int:
        if entry.locked_until <= 0:
            return 0
        if entry.locked_until > now:
            return max(1, math.ceil(entry.locked_until - now))
        return 0

    def _drop_expired_locked(self, key: str, entry: _FailureEntry, now: float) -> bool:
        """Remove a stale entry; returns True when it was removed."""
        if entry.locked_until:
            if entry.locked_until > now:
                return False
            self._entries.pop(key, None)
            return True
        self._prune_locked(key, entry, now)
        if not entry.events:
            self._entries.pop(key, None)
            return True
        return False

    def check(self, key: str) -> int:
        """Seconds remaining on a lock, or 0 when the key is not locked."""
        with self._lock:
            now = self._clock()
            entry = self._entries.get(str(key))
            if entry is None:
                return 0
            retry = self._locked_retry_locked(entry, now)
            if retry:
                return retry
            self._drop_expired_locked(str(key), entry, now)
            return 0

    def record_failure(self, key: str) -> FailureDecision:
        """Count one failure; reaching the limit locks the key."""
        with self._lock:
            now = self._clock()
            key = str(key)
            entry = self._entries.get(key)
            if entry is not None:
                retry = self._locked_retry_locked(entry, now)
                if retry:
                    return FailureDecision(True, retry, 0)
                self._drop_expired_locked(key, entry, now)
                entry = self._entries.get(key)
            if entry is None:
                while len(self._entries) >= self._max_keys:
                    self._entries.pop(next(iter(self._entries)), None)
                entry = _FailureEntry()
                self._entries[key] = entry
            self._prune_locked(key, entry, now)
            entry.events.append(now)
            failures = len(entry.events)
            if failures >= self.max_failures:
                entry.events.clear()
                entry.locked_until = now + self.lock_seconds
                return FailureDecision(True, max(1, math.ceil(self.lock_seconds)), failures)
            return FailureDecision(False, 0, failures)

    def reset(self, key: str) -> None:
        with self._lock:
            self._entries.pop(str(key), None)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


class AuthRateLimiters:
    """Named buckets used by the portal auth routes.

    Limits are intentionally modest: they only gate anonymous entry points, so
    even a shared NAT address should not be locked out during normal use.
    """

    def __init__(self) -> None:
        self.email_code_send_ip = SlidingWindowLimiter(
            10, 600.0, name="email_code_send_ip"
        )
        self.email_code_send_email = SlidingWindowLimiter(
            5, 3600.0, name="email_code_send_email"
        )
        self.register_ip = SlidingWindowLimiter(20, 600.0, name="register_ip")
        self.register_email = SlidingWindowLimiter(5, 3600.0, name="register_email")
        self.login_ip = SlidingWindowLimiter(30, 600.0, name="login_ip")
        self.reset_request_ip = SlidingWindowLimiter(
            10, 600.0, name="reset_request_ip"
        )
        self.reset_request_email = SlidingWindowLimiter(
            5, 3600.0, name="reset_request_email"
        )
        self.reset_confirm_ip = SlidingWindowLimiter(
            20, 600.0, name="reset_confirm_ip"
        )
        self.reset_confirm_email = SlidingWindowLimiter(
            10, 600.0, name="reset_confirm_email"
        )
        self.login_2fa_ip = SlidingWindowLimiter(20, 600.0, name="login_2fa_ip")
        self.passkey_options_ip = SlidingWindowLimiter(
            20, 600.0, name="passkey_options_ip"
        )
        # Failed-attempt trackers.  The e-mail-code one is shared by every
        # purpose (register / password_reset / email_verify) but keyed by
        # "<purpose>:<email>", so a failure in one flow does not lock another.
        self.email_code_failures = FailureLockout(
            5, 600.0, name="email_code_failures"
        )
        self.login_2fa_challenge_failures = FailureLockout(
            5, 300.0, name="login_2fa_challenge_failures"
        )
        self.login_2fa_user_failures = FailureLockout(
            5, 300.0, name="login_2fa_user_failures"
        )
        self._limiters = [
            self.email_code_send_ip,
            self.email_code_send_email,
            self.register_ip,
            self.register_email,
            self.login_ip,
            self.reset_request_ip,
            self.reset_request_email,
            self.reset_confirm_ip,
            self.reset_confirm_email,
            self.login_2fa_ip,
            self.passkey_options_ip,
        ]
        self._lockouts = [
            self.email_code_failures,
            self.login_2fa_challenge_failures,
            self.login_2fa_user_failures,
        ]

    def reset_all(self) -> None:
        """Drop every counter; intended for tests and explicit operator resets."""
        for limiter in self._limiters:
            limiter.clear()
        for lockout in self._lockouts:
            lockout.clear()


auth_rate_limiters = AuthRateLimiters()


def reset_all() -> None:
    """Module-level convenience used by tests."""
    auth_rate_limiters.reset_all()
