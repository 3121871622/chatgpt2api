"""glibc allocator tuning for long-running image workloads.

Why this exists
---------------
The API process handles many multi-megabyte buffers (2-30MB originals, delivery
copies, Pillow canvases) across a large thread pool.  glibc's dynamic
``M_MMAP_THRESHOLD`` grows towards 32MB after large blocks are freed, so later
image buffers are carved out of per-thread arena heaps instead of being
``mmap``-ed and returned to the OS on free.  With ~130 threads the arenas
fragment and retain tens of MB each; measured 2026-12-17 00:00: uvicorn RSS
grew 449MB -> 2.06GB in ~2h (158 uploads, threads steady at 136), with 2.0GB
anonymous private-dirty pages and 1,128 mappings (many 50-120MB arena chunks).

A 4MB x 8-thread alloc/free probe in the same container retained 76MB RSS by
default and only 11MB after pinning the thresholds (``mallopt``), which is the
behaviour this module enables process-wide.  Large image buffers then use
``mmap``/``munmap``; a periodic ``malloc_trim(0)`` returns remaining free arena
pages to the OS.

The module is a no-op on non-glibc platforms and never raises into the app.
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
from typing import Any

# glibc <malloc.h> constants
_M_TRIM_THRESHOLD = -1
_M_MMAP_THRESHOLD = -3
_M_ARENA_MAX = -8

DEFAULT_MMAP_THRESHOLD_BYTES = 128 * 1024
DEFAULT_TRIM_THRESHOLD_BYTES = 128 * 1024
DEFAULT_ARENA_MAX = 4
DEFAULT_TRIM_INTERVAL_SECS = 60.0

_LIBC: Any = None
_LIBC_LOADED = False
_MALLOPT_LOG: dict[str, Any] = {}


def _libc() -> Any:
    global _LIBC, _LIBC_LOADED
    if _LIBC_LOADED:
        return _LIBC
    _LIBC_LOADED = True
    if not sys.platform.startswith("linux"):
        _LIBC = None
        return None
    try:
        candidate = ctypes.CDLL("libc.so.6")
        candidate.mallopt  # noqa: B018 - probe symbol
        candidate.malloc_trim  # noqa: B018 - probe symbol
        _LIBC = candidate
    except Exception:
        _LIBC = None
    return _LIBC


def configure_allocator(
    *,
    mmap_threshold_bytes: int = DEFAULT_MMAP_THRESHOLD_BYTES,
    trim_threshold_bytes: int = DEFAULT_TRIM_THRESHOLD_BYTES,
    arena_max: int = DEFAULT_ARENA_MAX,
) -> dict[str, Any]:
    """Pin glibc malloc thresholds; idempotent and safe on any platform."""
    libc = _libc()
    result: dict[str, Any] = {"available": libc is not None}
    if libc is None:
        _MALLOPT_LOG.clear()
        _MALLOPT_LOG.update(result)
        return dict(result)
    for name, param, value in (
        ("mmap_threshold", _M_MMAP_THRESHOLD, int(mmap_threshold_bytes)),
        ("trim_threshold", _M_TRIM_THRESHOLD, int(trim_threshold_bytes)),
        ("arena_max", _M_ARENA_MAX, int(arena_max)),
    ):
        try:
            result[name] = bool(libc.mallopt(int(param), int(value)))
        except Exception:
            result[name] = False
    _MALLOPT_LOG.clear()
    _MALLOPT_LOG.update(result)
    return dict(result)


def allocator_tuning() -> dict[str, Any]:
    """Last ``configure_allocator`` result (for diagnostics/ops)."""
    return dict(_MALLOPT_LOG)


def trim_malloc() -> bool:
    """Ask glibc to return free arena pages to the OS (best-effort)."""
    libc = _libc()
    if libc is None:
        return False
    try:
        return bool(libc.malloc_trim(0))
    except Exception:
        return False


def _trim_interval_seconds() -> float:
    raw = os.getenv("QINGMENG_MALLOC_TRIM_INTERVAL_SECS", "").strip()
    if not raw:
        return DEFAULT_TRIM_INTERVAL_SECS
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_TRIM_INTERVAL_SECS
    return value if value > 0 else 0.0


def start_memory_trim_scheduler(
    stop_event: threading.Event,
    *,
    interval_seconds: float | None = None,
    trim=trim_malloc,
) -> threading.Thread | None:
    """Start the periodic malloc_trim daemon; returns None when disabled."""
    interval = _trim_interval_seconds() if interval_seconds is None else float(interval_seconds)
    if interval <= 0:
        return None

    def _loop() -> None:
        while not stop_event.wait(interval):
            trim()

    thread = threading.Thread(target=_loop, name="malloc-trimmer", daemon=True)
    thread.start()
    return thread
