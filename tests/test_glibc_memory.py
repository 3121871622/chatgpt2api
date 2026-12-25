"""Tests for utils.glibc_memory (1.9.76).

The allocator tuning is a best-effort Linux/glibc optimisation: pin the mmap
threshold so multi-megabyte image buffers are returned to the OS instead of
fragmenting per-thread arenas, and periodically call malloc_trim(0).  These
tests pin the cross-platform no-op contract and the trim scheduler lifecycle.
"""

from __future__ import annotations

import threading
import time

from utils import glibc_memory as gm


def test_configure_allocator_is_safe_and_returns_diagnostics() -> None:
    result = gm.configure_allocator()
    assert isinstance(result, dict)
    assert isinstance(result["available"], bool)
    if result["available"]:
        for key in ("mmap_threshold", "trim_threshold", "arena_max"):
            assert isinstance(result[key], bool)
    assert gm.allocator_tuning() == result
    # trim_malloc must never raise and always returns a bool.
    assert isinstance(gm.trim_malloc(), bool)


def test_trim_scheduler_runs_and_stops() -> None:
    stop = threading.Event()
    calls: list[float] = []

    def fake_trim() -> bool:
        calls.append(time.monotonic())
        return True

    thread = gm.start_memory_trim_scheduler(stop, interval_seconds=0.02, trim=fake_trim)
    assert thread is not None
    try:
        deadline = time.monotonic() + 2.0
        while len(calls) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert len(calls) >= 2
    finally:
        stop.set()
        thread.join(timeout=2.0)
    assert not thread.is_alive()


def test_trim_scheduler_can_be_disabled_by_interval_or_env(monkeypatch) -> None:
    stop = threading.Event()
    assert gm.start_memory_trim_scheduler(stop, interval_seconds=0) is None
    monkeypatch.setenv("QINGMENG_MALLOC_TRIM_INTERVAL_SECS", "0")
    assert gm.start_memory_trim_scheduler(stop) is None
    monkeypatch.setenv("QINGMENG_MALLOC_TRIM_INTERVAL_SECS", "not-a-number")
    assert gm.start_memory_trim_scheduler(stop, interval_seconds=-1) is None
