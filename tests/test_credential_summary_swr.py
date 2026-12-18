"""1.9.80: stale-while-revalidate credential-summary refresh and LRU sizing.

A pool of 8406 accounts needs one fresh credential projection per minute.
Scanning it synchronously on the first request of a bucket cost ~270-310ms;
after the 5s TTL the cached snapshot is now returned immediately while one
background thread refreshes it.  Store-version changes still rescan
synchronously (covered by test_credential_summary_cache.py).
"""

from __future__ import annotations

import threading
import time

import pytest

import api.accounts as accounts_api
from services import account_credentials


class _FakeSummaryAccounts:
    def __init__(self) -> None:
        self.records = [
            {"access_token": "at-1", "refresh_token": "rt-1"},
            {"access_token": "at-2", "refresh_token": "rt-2"},
        ]
        self.version = 1
        self.iter_calls = 0

    def store_version(self) -> int:
        return self.version

    def account_count(self) -> int:
        return len(self.records)

    def iter_account_records(self):
        self.iter_calls += 1
        return iter(self.records)


def _wait_for_refresh(timeout: float = 2.0) -> None:
    deadline = time.monotonic() + timeout
    while accounts_api._CREDENTIAL_SUMMARY_REFRESH_ACTIVE and time.monotonic() < deadline:
        time.sleep(0.005)


@pytest.fixture(autouse=True)
def _clear_summary_state() -> None:
    _wait_for_refresh()
    accounts_api._invalidate_credential_summary_cache()
    yield
    _wait_for_refresh()
    accounts_api._invalidate_credential_summary_cache()


def test_summary_serves_stale_and_coalesces_background_refresh(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeSummaryAccounts()
    monkeypatch.setattr(accounts_api, "account_service", fake)
    original_scan = accounts_api._scan_credential_summary

    # Seed the cache synchronously once.
    assert accounts_api._credential_summary()["total"] == 2
    assert fake.iter_calls == 1

    scans: list[int] = []
    started = threading.Event()

    def slow_scan():
        scans.append(1)
        started.set()
        time.sleep(0.12)
        return original_scan()

    monkeypatch.setattr(accounts_api, "_scan_credential_summary", slow_scan)
    monkeypatch.setattr(accounts_api, "_CREDENTIAL_SUMMARY_CACHE_TTL_SECONDS", 0.0)

    results: list[int] = []

    def call_summary() -> None:
        results.append(accounts_api._credential_summary()["total"])

    threads = [threading.Thread(target=call_summary) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=2.0)

    assert results == [2] * 8
    assert started.wait(1.0)
    _wait_for_refresh()
    time.sleep(0.05)
    assert len(scans) == 1

    monkeypatch.setattr(accounts_api, "_scan_credential_summary", original_scan)
    monkeypatch.setattr(accounts_api, "_CREDENTIAL_SUMMARY_CACHE_TTL_SECONDS", 60.0)
    assert accounts_api._credential_summary()["total"] == 2
    assert fake.iter_calls == 2
    assert len(scans) == 1


def test_decode_and_projection_caches_sized_for_8k_pool_minute_rotation() -> None:
    decode = account_credentials._decode_access_token_payload_cached.cache_info()
    projection = account_credentials.project_upstream_credential_availability_cached.cache_info()
    assert decode.maxsize is not None and decode.maxsize >= 32768
    assert projection.maxsize is not None and projection.maxsize >= 32768
