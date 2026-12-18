"""1.9.81 (0–2 follow-up): dashboard single-flight build and load history trim."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

import api.system as system_api


@pytest.fixture(autouse=True)
def _reset_view_caches():
    system_api._reset_view_caches()
    yield
    system_api._reset_view_caches()


def test_governor_load_snapshot_trims_history(monkeypatch: pytest.MonkeyPatch) -> None:
    full = {"scale": 1.0, "history": [{"at": i} for i in range(240)], "events": ["keep"]}

    class _FakeGovernor:
        def snapshot(self):
            return full

    monkeypatch.setattr(system_api, "governor", lambda: _FakeGovernor())
    trimmed = system_api._governor_load_snapshot()
    assert len(trimmed["history"]) == system_api._LOAD_GOVERNOR_HISTORY_LIMIT
    assert trimmed["history"][0] == {"at": 240 - system_api._LOAD_GOVERNOR_HISTORY_LIMIT}
    assert trimmed["history"][-1] == {"at": 239}
    assert trimmed["history_total"] == 240
    assert trimmed["history_truncated"] is True
    assert trimmed["events"] == ["keep"]
    assert trimmed["scale"] == 1.0


def test_governor_load_snapshot_keeps_short_history(monkeypatch: pytest.MonkeyPatch) -> None:
    short = {"history": [{"at": 1}], "scale": 0.5}

    class _FakeGovernor:
        def snapshot(self):
            return short

    monkeypatch.setattr(system_api, "governor", lambda: _FakeGovernor())
    assert system_api._governor_load_snapshot() == short


def test_dashboard_single_flight_coalesces_concurrent_builds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QINGMENG_DASHBOARD_CACHE_SECS", "10")
    calls = []

    def slow_builder(*, app_version: str):
        calls.append(app_version)
        import time

        time.sleep(0.12)
        return {"version": app_version, "ok": True}

    monkeypatch.setattr(system_api, "build_dashboard_view", slow_builder)
    ttl = system_api._view_cache_seconds("QINGMENG_DASHBOARD_CACHE_SECS", 10.0)

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(
            executor.map(
                lambda _: system_api._build_dashboard_cached("test-version", ttl),
                range(8),
            )
        )

    assert len(calls) == 1
    assert results == [{"version": "test-version", "ok": True}] * 8
