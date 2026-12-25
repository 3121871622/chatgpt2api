"""1.9.61: short-TTL caches for dashboard and realtime-monitor payloads.

Both endpoints are admin-only, parameter-free views built from in-memory
snapshots.  The cache must:
- serve a second request within the TTL from memory (builder runs once),
- rebuild after the TTL expires,
- be disabled when the env TTL is 0, and
- keep the response schema unchanged.
"""

from __future__ import annotations

import time
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.system as system_api

TOKEN = "test-auth-key"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture(autouse=True)
def _reset_caches() -> Any:
    system_api._reset_view_caches()
    yield
    system_api._reset_view_caches()


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(system_api.create_router("test"))
    return TestClient(app)


def test_dashboard_is_cached_within_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QINGMENG_DASHBOARD_CACHE_SECS", "10")
    calls: list[dict[str, Any]] = []
    real_builder = system_api.build_dashboard_view

    def counting_builder(*, app_version: str) -> dict[str, Any]:
        calls.append({"app_version": app_version})
        return real_builder(app_version=app_version)

    monkeypatch.setattr(system_api, "build_dashboard_view", counting_builder)
    with _client() as client:
        first = client.get("/api/dashboard", headers=HEADERS)
        second = client.get("/api/dashboard", headers=HEADERS)
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert len(calls) == 1
    assert first.json() == second.json()
    assert "1h" in first.json()["meta"]["available_ranges"]


def test_dashboard_cache_expires(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QINGMENG_DASHBOARD_CACHE_SECS", "0.05")
    calls: list[int] = []
    real_builder = system_api.build_dashboard_view

    def counting_builder(*, app_version: str) -> dict[str, Any]:
        calls.append(1)
        return real_builder(app_version=app_version)

    monkeypatch.setattr(system_api, "build_dashboard_view", counting_builder)
    with _client() as client:
        assert client.get("/api/dashboard", headers=HEADERS).status_code == 200
        assert client.get("/api/dashboard", headers=HEADERS).status_code == 200
        time.sleep(0.08)
        assert client.get("/api/dashboard", headers=HEADERS).status_code == 200
    assert len(calls) == 2


def test_dashboard_cache_can_be_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QINGMENG_DASHBOARD_CACHE_SECS", "0")
    calls: list[int] = []
    real_builder = system_api.build_dashboard_view

    def counting_builder(*, app_version: str) -> dict[str, Any]:
        calls.append(1)
        return real_builder(app_version=app_version)

    monkeypatch.setattr(system_api, "build_dashboard_view", counting_builder)
    with _client() as client:
        assert client.get("/api/dashboard", headers=HEADERS).status_code == 200
        assert client.get("/api/dashboard", headers=HEADERS).status_code == 200
    assert len(calls) == 2


def test_monitor_realtime_is_cached_within_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QINGMENG_MONITOR_CACHE_SECS", "5")
    calls: list[int] = []
    real_builder = system_api._build_realtime_monitor_payload

    def counting_builder() -> dict[str, Any]:
        calls.append(1)
        return real_builder()

    monkeypatch.setattr(system_api, "_build_realtime_monitor_payload", counting_builder)
    with _client() as client:
        first = client.get("/api/monitor/realtime", headers=HEADERS)
        second = client.get("/api/monitor/realtime", headers=HEADERS)
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert len(calls) == 1
    assert first.json() == second.json()
    assert "summary" in first.json()


def test_monitor_realtime_cache_expires(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QINGMENG_MONITOR_CACHE_SECS", "0.05")
    calls: list[int] = []
    real_builder = system_api._build_realtime_monitor_payload

    def counting_builder() -> dict[str, Any]:
        calls.append(1)
        return real_builder()

    monkeypatch.setattr(system_api, "_build_realtime_monitor_payload", counting_builder)
    with _client() as client:
        assert client.get("/api/monitor/realtime", headers=HEADERS).status_code == 200
        assert client.get("/api/monitor/realtime", headers=HEADERS).status_code == 200
        time.sleep(0.08)
        assert client.get("/api/monitor/realtime", headers=HEADERS).status_code == 200
    assert len(calls) == 2


def test_view_cache_ttl_env_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("QINGMENG_DASHBOARD_CACHE_SECS", raising=False)
    assert system_api._view_cache_seconds("QINGMENG_DASHBOARD_CACHE_SECS", 10.0) == 10.0
    monkeypatch.setenv("QINGMENG_DASHBOARD_CACHE_SECS", "abc")
    assert system_api._view_cache_seconds("QINGMENG_DASHBOARD_CACHE_SECS", 10.0) == 10.0
    monkeypatch.setenv("QINGMENG_DASHBOARD_CACHE_SECS", "0")
    assert system_api._view_cache_seconds("QINGMENG_DASHBOARD_CACHE_SECS", 10.0) == 0.0
    monkeypatch.setenv("QINGMENG_DASHBOARD_CACHE_SECS", "3.5")
    assert system_api._view_cache_seconds("QINGMENG_DASHBOARD_CACHE_SECS", 10.0) == 3.5
