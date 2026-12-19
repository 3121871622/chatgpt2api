#!/usr/bin/env python3
"""Benchmark the admin console read paths without third-party dependencies.

Run inside the production container/host (or anywhere that can reach the API)::

    QINGMENG_ADMIN_TOKEN=... python3 scripts/bench_read_paths.py --base-url http://127.0.0.1:3100

The numbers are wall-clock round trips from the caller's network position, so
run from the same location when comparing before/after.  The helper reports the
median, p95 and compressed wire size; it never prints response bodies.
"""

from __future__ import annotations

import argparse
import gzip
import math
import os
import statistics
import time
import urllib.error
import urllib.request


ENDPOINTS = (
    "/api/logs?limit=200",
    "/api/logs?limit=50",
    "/api/system/changelog?limit=10",
    "/api/system/changelog?limit=50",
    "/api/dashboard",
    "/api/monitor/realtime?compact=true",
    "/api/system/load",
    "/api/accounts?page=1&page_size=50",
)


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, math.ceil(len(ordered) * fraction) - 1))
    return ordered[index]


def _measure(base_url: str, path: str, token: str, timeout: float) -> tuple[float, int, int]:
    request = urllib.request.Request(
        base_url.rstrip("/") + path,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept-Encoding": "gzip",
        },
    )
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            encoded = response.headers.get("Content-Encoding", "")
            status = response.status
    except urllib.error.HTTPError as exc:
        exc.read()
        raise RuntimeError(f"{path}: HTTP {exc.code}") from exc
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    body = gzip.decompress(raw) if encoded == "gzip" else raw
    return elapsed_ms, len(raw), status


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:3100")
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--endpoint", action="append", default=[])
    args = parser.parse_args()
    token = os.environ.get("QINGMENG_ADMIN_TOKEN", "").strip()
    if not token:
        parser.error("set QINGMENG_ADMIN_TOKEN")
    endpoints = tuple(args.endpoint) or ENDPOINTS
    runs = max(1, int(args.runs))

    print(f"base_url={args.base_url} runs={runs}")
    print(f"{'endpoint':42} {'median':>8} {'p95':>8} {'wire':>9}")
    for path in endpoints:
        timings: list[float] = []
        sizes: list[int] = []
        for _ in range(runs):
            elapsed, wire, _status = _measure(args.base_url, path, token, args.timeout)
            timings.append(elapsed)
            sizes.append(wire)
        print(
            f"{path:42} {statistics.median(timings):7.1f}ms "
            f"{_percentile(timings, 0.95):7.1f}ms {int(statistics.median(sizes)):9d}B"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
