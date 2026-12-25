"""1.9.58: image-slot lock observability and /api/system/load exposure.

The image slot lock now records the same wait/hold counters as the account
lock (max_wait_ms/max_hold_ms/slow_waits/slow_holds) plus the current slot
waiter count.  Slow image waits/holds emit ``image_slot_lock_slow``, distinct
from ``account_lock_slow``.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.system as system_api
import services.account_service as account_module
from services.account_service import (
    AccountService,
    _FairReentrantLock,
)
from services.storage.database_storage import DatabaseStorageBackend

TOKEN = "test-auth-key"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


def _wait_until(predicate: Any, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def test_fair_reentrant_lock_reports_wait_hold_and_slow_events() -> None:
    events: list[dict[str, Any]] = []
    lock = _FairReentrantLock(
        "metrics-test",
        slow_seconds=0.02,
        on_slow=events.append,
    )
    entered = threading.Event()

    def holder() -> None:
        with lock:
            entered.set()
            time.sleep(0.08)

    thread = threading.Thread(target=holder, name="metrics-holder", daemon=True)
    thread.start()
    assert entered.wait(1)

    started = time.perf_counter()
    with lock:
        waited = time.perf_counter() - started
    thread.join(timeout=2)

    assert waited >= 0.02
    snapshot = lock.snapshot()
    assert snapshot["slow_threshold_ms"] == 20
    assert snapshot["slow_waits"] >= 1
    assert snapshot["slow_holds"] >= 1
    assert snapshot["max_wait_ms"] >= 20
    assert snapshot["max_hold_ms"] >= 20
    kinds = {event.get("kind") for event in events if isinstance(event, dict)}
    assert {"slow_wait", "slow_hold"} <= kinds
    assert all(
        event.get("lock") == "metrics-test"
        for event in events
        if isinstance(event, dict)
    )

    # Reentrancy and fairness behavior are unchanged by instrumentation.
    with lock:
        with lock:
            assert lock.locked()
    assert not lock.locked()
    assert lock.acquire(blocking=False) is True
    lock.release()


def test_service_image_lock_emits_distinct_slow_event_without_account_lock_event(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(AccountService, "_IMAGE_SLOT_LOCK_SLOW_SECONDS", 0.02)
    captured: list[dict[str, Any]] = []

    class _Recorder:
        def warning(self, payload: Any, *args: Any, **kwargs: Any) -> None:
            if isinstance(payload, dict):
                captured.append(payload)

    monkeypatch.setattr(account_module, "logger", _Recorder())
    service = AccountService(
        DatabaseStorageBackend(f"sqlite:///{(tmp_path / 'metrics.db').as_posix()}"),
    )
    entered = threading.Event()

    def holder() -> None:
        with service._image_slot_condition:
            entered.set()
            time.sleep(0.08)

    thread = threading.Thread(target=holder, name="image-slot-holder", daemon=True)
    thread.start()
    assert entered.wait(1)
    with service._image_slot_condition:
        pass
    thread.join(timeout=2)

    image_events = [
        payload for payload in captured
        if payload.get("event") == "image_slot_lock_slow"
    ]
    assert image_events
    assert {"slow_wait", "slow_hold"} <= {
        payload.get("kind") for payload in image_events
    }
    assert all(payload.get("lock") == "image-slot" for payload in image_events)
    assert not any(
        payload.get("event") == "account_lock_slow" for payload in captured
    )
    diagnostics = service.image_slot_lock_diagnostics()
    assert diagnostics["slow_waits"] >= 1
    assert diagnostics["slow_holds"] >= 1
    assert diagnostics["max_wait_ms"] >= 20
    assert diagnostics["max_hold_ms"] >= 20
    assert diagnostics["waiting"] == 0
    assert service._image_slot_lock.snapshot()["slow_threshold_ms"] == 20


def test_image_slot_diagnostics_reports_current_waiters(
    tmp_path: Path,
) -> None:
    service = AccountService(
        DatabaseStorageBackend(f"sqlite:///{(tmp_path / 'waiting.db').as_posix()}"),
    )
    service.add_account_items(
        [
            {
                "access_token": f"waiting-token-{index}-{'x' * 20}",
                "refresh_token": f"waiting-refresh-{index}",
                "email": f"waiting{index}@example.com",
                "status": "正常",
                "quota": 10,
                "image_quota_unknown": False,
                "type": "free",
                "source_type": "web",
            }
            for index in range(1)
        ],
        return_items=False,
    )
    leased = service._acquire_next_candidate_token()
    assert leased

    result: dict[str, Any] = {}

    def waiter() -> None:
        result["token"] = service._acquire_next_candidate_token(
            deadline_monotonic=time.monotonic() + 5,
        )

    thread = threading.Thread(target=waiter, name="waiting-image", daemon=True)
    thread.start()
    assert _wait_until(lambda: service._image_slot_waiting == 1, timeout=2)

    diagnostics = service.image_slot_lock_diagnostics()
    assert set(diagnostics) == {
        "max_wait_ms",
        "max_hold_ms",
        "slow_waits",
        "slow_holds",
        "waiting",
    }
    assert diagnostics["waiting"] == 1
    assert all(isinstance(value, int) for value in diagnostics.values())
    # Reading diagnostics must not block on the image lock.
    started = time.perf_counter()
    assert service.image_slot_lock_diagnostics()["waiting"] == 1
    assert time.perf_counter() - started < 0.5

    service.release_image_slot(leased)
    thread.join(timeout=3)
    assert "token" in result
    service.release_image_slot(result["token"])
    assert _wait_until(lambda: service._image_slot_waiting == 0, timeout=2)
    assert service.image_slot_lock_diagnostics()["waiting"] == 0
    assert service.image_inflight_total() == 0


def test_system_load_includes_image_slot_lock_metrics() -> None:
    app = FastAPI()
    app.include_router(system_api.create_router("test"))
    with TestClient(app) as client:
        response = client.get("/api/system/load", headers=HEADERS)
    assert response.status_code == 200, response.text
    payload = response.json()

    slot = payload["image_slot_lock"]
    assert set(slot) == {
        "max_wait_ms",
        "max_hold_ms",
        "slow_waits",
        "slow_holds",
        "waiting",
    }
    assert all(isinstance(value, int) and value >= 0 for value in slot.values())
    assert payload["image_inflight_total"] == account_module.account_service.image_inflight_total()
    assert isinstance(payload["image_inflight_total"], int)
    # account_lock keeps its existing shape; the new metrics live separately.
    assert {"max_wait_ms", "max_hold_ms", "slow_waits", "slow_holds", "fifo"} <= set(
        payload["account_lock"]
    )
    assert "image_slot_lock" not in payload["account_lock"]
