"""Streaming cache must not hold an RLock across generator yields.

Measured 2026-12-02 16:57: an SSE text request failed with
``RuntimeError: cannot release un-acquired lock`` because the stream-cache
generator yielded while inside ``with self._lock`` and the response loop resumed
it on a different threadpool thread, so ``RLock.__exit__`` ran from a thread that
did not own the lock.  These tests pin the thread-hop behaviour.
"""
from __future__ import annotations

import threading

from services.protocol import chat_completion_cache as cache_module
from services.protocol.chat_completion_cache import ChatCompletionCache


def _enable_cache(monkeypatch) -> None:
    settings = {
        "enabled": True,
        "stream_cache": True,
        "ttl_seconds": 60,
        "max_entries": 8,
        "dedupe_inflight": True,
        "normalize_messages": False,
        "drop_assistant_history": False,
        "drop_adjacent_duplicates": False,
    }
    monkeypatch.setattr(cache_module.config, "get_chat_completion_cache_settings", lambda: settings)


def _chunks(count: int = 3):
    return [{"index": index, "text": f"chunk-{index}"} for index in range(count)]


def test_cached_stream_survives_thread_hop(monkeypatch):
    _enable_cache(monkeypatch)
    cache = ChatCompletionCache()

    # Prime the cache through the owner path.
    primed = list(cache.get_or_compute_stream("k", lambda: iter(_chunks())))
    assert len(primed) == 3

    generator = cache.get_or_compute_stream("k", lambda: iter(_chunks()))
    first = next(generator)  # started on the main thread

    rest: list[dict] = []
    errors: list[BaseException] = []

    def resume() -> None:
        try:
            rest.extend(generator)  # resumed on a worker thread
        except BaseException as exc:  # noqa: BLE001 - asserted below
            errors.append(exc)

    thread = threading.Thread(target=resume)
    thread.start()
    thread.join(timeout=10)

    assert errors == []
    assert first == primed[0]
    assert rest == primed[1:]


def test_cached_stream_does_not_block_other_callers(monkeypatch):
    _enable_cache(monkeypatch)
    cache = ChatCompletionCache()
    list(cache.get_or_compute_stream("k", lambda: iter(_chunks())))

    started = threading.Event()
    finished = threading.Event()

    def writer() -> None:
        for item in cache.get_or_compute_stream("k", lambda: iter(_chunks(5))):
            started.set()
            del item
            # A lock held across the yield would make this sleep block the
            # reader below; it must not.
            threading.Event().wait(0.05)
        finished.set()

    def reader() -> None:
        started.wait(5)
        list(cache.get_or_compute_stream("k", lambda: iter(_chunks())))

    writer_thread = threading.Thread(target=writer)
    reader_thread = threading.Thread(target=reader)
    writer_thread.start()
    reader_thread.start()
    writer_thread.join(timeout=10)
    reader_thread.join(timeout=10)

    assert finished.is_set()
    assert not reader_thread.is_alive()
