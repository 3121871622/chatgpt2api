from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import public_status as public_status_api
from services.call_record_service import CallRecordService
from services.public_status_service import PublicStatusService
from services.storage.call_record_repository import CallRecordRepository
from utils.timezone import beijing_now


def _append(service: CallRecordService, *, when, model: str, status: str, status_code: int, error_code: str = "") -> None:
    detail = {
        "endpoint": "/v1/chat/completions",
        "model": model,
        "status": status,
        "status_code": status_code,
        "error_code": error_code,
        "duration_ms": 1234,
        "summary": "private summary that must not leave the server",
        "account_email": "private@example.com",
        "public_error": "raw upstream message that must not leave the server",
    }
    service.append_item({
        "id": f"call-{uuid4().hex}",
        "time": when.strftime("%Y-%m-%d %H:%M:%S"),
        "type": "call",
        "summary": "private summary that must not leave the server",
        "detail": detail,
    })


def _service(tmp_path):
    repository = CallRecordRepository(f"sqlite:///{(tmp_path / 'calls.db').as_posix()}")
    calls = CallRecordService(repository)
    return repository, calls, PublicStatusService(repository, cache_seconds=0)


def test_public_status_aggregates_models_and_keeps_sensitive_fields_private(tmp_path):
    repository, calls, service = _service(tmp_path)
    now = beijing_now().replace(microsecond=0)
    _append(calls, when=now - timedelta(minutes=5), model="gpt-6", status="success", status_code=200)
    _append(calls, when=now - timedelta(minutes=4), model="gpt-6", status="success", status_code=200)
    _append(calls, when=now - timedelta(minutes=3), model="gpt-6", status="failed", status_code=403, error_code="upstream_unavailable")
    _append(calls, when=now - timedelta(minutes=2), model="gpt-6", status="text_review", status_code=400, error_code="upstream_text_reply")
    _append(calls, when=now - timedelta(minutes=1), model="gpt-image-2.6", status="success", status_code=200)
    # Outside the 1h window: only counted by the 24h window and the history bar.
    _append(calls, when=now - timedelta(hours=3), model="gpt-image-2.6", status="failed", status_code=500, error_code="upstream_error")

    payload = service.snapshot("1h")
    assert payload["schema_version"] == 1
    assert payload["window"] == "1h"
    assert payload["overall"]["calls"] == 5
    assert payload["overall"]["success"] == 3
    assert payload["overall"]["failed"] == 1
    assert payload["overall"]["limited"] == 0
    assert payload["overall"]["text_review"] == 1
    assert payload["overall"]["health_pct"] == 75.0
    assert payload["overall"]["state"] == "outage"

    by_model = {item["model"]: item for item in payload["models"]}
    assert set(by_model) == {"gpt-6", "gpt-image-2.6"}
    gpt6 = by_model["gpt-6"]
    assert gpt6["calls"] == 4
    assert gpt6["success"] == 2
    assert gpt6["failed"] == 1
    assert gpt6["text_review"] == 1
    assert len(gpt6["history"]) == 24
    assert gpt6["recent_errors"][0]["error_code"] == "upstream_unavailable"
    assert gpt6["recent_errors"][0]["error_label"] == "上游服务暂不可用"
    assert gpt6["recent_errors"][0]["status_code"] == 403
    assert "account_email" not in gpt6["recent_errors"][0]
    assert "public_error" not in gpt6["recent_errors"][0]

    # Errors for the 24h window feed the per-model error list even when the
    # selected 1h window has none for that model.
    image = by_model["gpt-image-2.6"]
    assert len(image["recent_errors"]) == 1
    assert image["recent_errors"][0]["error_code"] == "upstream_error"
    # 最近调用 is also a 24h list, so it includes the older failure above.
    assert len(payload["recent_calls"]) == 6
    assert all("summary" not in item and "account_email" not in item for item in payload["recent_calls"])
    assert all(set(item).issubset({
        "time", "model", "kind_label", "outcome", "outcome_label",
        "status_code", "error_code", "error_label", "duration_ms",
    }) for item in payload["recent_calls"])


def test_public_status_window_and_history_and_input_validation(tmp_path):
    repository, calls, service = _service(tmp_path)
    now = beijing_now().replace(microsecond=0)
    _append(calls, when=now - timedelta(minutes=10), model="gpt-6", status="success", status_code=200)
    _append(calls, when=now - timedelta(hours=2), model="gpt-6", status="success", status_code=200)

    fifteen = service.snapshot("15m")
    day = service.snapshot("24h")
    assert fifteen["overall"]["calls"] == 1
    assert day["overall"]["calls"] == 2
    assert sum(block["calls"] for block in day["models"][0]["history"]) == 2
    with pytest.raises(ValueError):
        service.snapshot("7d")


def test_public_status_router_is_anonymous_and_validates_window(monkeypatch):
    payload = {
        "schema_version": 1,
        "generated_at": "2026-01-01T00:00:00+08:00",
        "generated_at_label": "01-01 00:00:00",
        "window": "1h",
        "window_label": "近 1 小时",
        "timezone": "Asia/Shanghai",
        "overall": {
            "calls": 0, "success": 0, "failed": 0, "limited": 0, "text_review": 0,
            "health_pct": None, "state": "no_data", "status_label": "暂无判定数据",
        },
        "models": [],
        "recent_calls": [],
    }
    seen: list[str] = []

    def fake_snapshot(window: str):
        seen.append(window)
        return payload

    monkeypatch.setattr(public_status_api.public_status_service, "snapshot", fake_snapshot)
    monkeypatch.setattr(public_status_api, "_rate_limiter", public_status_api._FixedWindowLimiter(1000, 1000))
    app = FastAPI()
    app.include_router(public_status_api.create_router())
    client = TestClient(app)

    response = client.get("/api/public/status?window=1h")
    assert response.status_code == 200
    assert response.json()["overall"]["state"] == "no_data"
    assert response.headers["Cache-Control"].startswith("public, max-age=")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert seen == ["1h"]

    assert client.get("/api/public/status?window=7d").status_code == 400
    assert "Content-Security-Policy" in public_status_api.STATUS_PAGE_HEADERS
    assert "connect-src 'self'" in public_status_api.STATUS_PAGE_HEADERS["Content-Security-Policy"]


def test_fixed_window_limiter_blocks_after_quota():
    limiter = public_status_api._FixedWindowLimiter(2, 3, window_seconds=60)
    assert limiter.allow("a")[0] is True
    assert limiter.allow("a")[0] is True
    blocked, retry_after = limiter.allow("a")
    assert blocked is False
    assert retry_after >= 1
    assert limiter.allow("b")[0] is True
    assert limiter.allow("c")[0] is False


def test_unknown_error_code_is_sanitized(tmp_path):
    repository, calls, service = _service(tmp_path)
    now = beijing_now().replace(microsecond=0)
    _append(calls, when=now, model="gpt-6", status="failed", status_code=503, error_code='<img src=x onerror=alert(1)>')
    payload = service.snapshot("1h")
    incident = payload["models"][0]["recent_errors"][0]
    assert incident["error_code"] == "unknown"
    assert incident["error_label"] == "上游服务异常"
    assert "<img" not in str(payload)
