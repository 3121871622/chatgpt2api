"""1.9.60: /api/system/load exposes the Go gateway ops summary safely.

The endpoint must always include a ``gateway`` field (dict or null), call
``gateway_client.ops_summary`` off the event loop with the 0.5s gateway budget,
and degrade to null on failure/timeout/missing client support.
"""

from __future__ import annotations

import threading
import time
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.system as system_api

TOKEN = "test-auth-key"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


def _load_client(monkeypatch: pytest.MonkeyPatch, ops_summary: Any) -> TestClient:
    monkeypatch.setattr(
        system_api.gateway_client,
        "ops_summary",
        ops_summary,
        raising=False,
    )
    app = FastAPI()
    app.include_router(system_api.create_router("test"))
    return TestClient(app)


def test_load_includes_gateway_ops_summary(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    summary = {
        "index": {"tracked": 10, "ready": 9, "inflight": 0, "leases": 0},
        "db": {"accounts": 10},
    }

    def fake_ops_summary(*, timeout: float = 0.5) -> dict[str, Any]:
        calls.append({"timeout": timeout})
        return summary

    with _load_client(monkeypatch, fake_ops_summary) as client:
        response = client.get("/api/system/load", headers=HEADERS)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["gateway"] == summary
    assert calls == [{"timeout": 0.5}]
    # Existing observability fields remain untouched.
    assert {"account_lock", "image_slot_lock", "image_inflight_total"} <= set(payload)
    assert set(payload["image_slot_lock"]) == {
        "max_wait_ms",
        "max_hold_ms",
        "slow_waits",
        "slow_holds",
        "waiting",
    }


def test_load_gateway_failure_returns_null(monkeypatch: pytest.MonkeyPatch) -> None:
    def failing_ops_summary(*, timeout: float = 0.5) -> dict[str, Any]:
        raise RuntimeError("gateway unavailable")

    with _load_client(monkeypatch, failing_ops_summary) as client:
        response = client.get("/api/system/load", headers=HEADERS)
    assert response.status_code == 200
    payload = response.json()
    assert "gateway" in payload
    assert payload["gateway"] is None
    assert payload["admission"]["limit"] >= 64


def test_load_gateway_timeout_returns_null_without_blocking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = threading.Event()

    def slow_ops_summary(*, timeout: float = 0.5) -> dict[str, Any]:
        started.set()
        time.sleep(0.4)
        return {"index": {"ready": 1}}

    # Keep the test fast but exercise the real wait_for path.
    monkeypatch.setattr(system_api, "_GATEWAY_OPS_SUMMARY_WAIT_SECONDS", 0.05)
    monkeypatch.setattr(system_api, "_GATEWAY_OPS_SUMMARY_TIMEOUT_SECONDS", 0.05)
    with _load_client(monkeypatch, slow_ops_summary) as client:
        t0 = time.perf_counter()
        response = client.get("/api/system/load", headers=HEADERS)
        elapsed = time.perf_counter() - t0
    assert response.status_code == 200
    assert response.json()["gateway"] is None
    assert started.is_set()
    assert elapsed < 0.5


def test_load_gateway_missing_or_malformed_client_returns_null(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with _load_client(monkeypatch, None) as client:
        missing = client.get("/api/system/load", headers=HEADERS)
    assert missing.status_code == 200
    assert missing.json()["gateway"] is None

    with _load_client(monkeypatch, lambda **kwargs: ["not", "a", "dict"]) as client:
        malformed = client.get("/api/system/load", headers=HEADERS)
    assert malformed.status_code == 200
    assert malformed.json()["gateway"] is None
