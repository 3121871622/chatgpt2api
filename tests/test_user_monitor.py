"""User monitor projection tests (1.9.98)."""
from __future__ import annotations

import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.user_monitor as user_monitor_api
import services.user_portal_service as portal_module


def _history(success: int, text_review: int) -> list[dict]:
    return [
        {
            "hour": f"2026-01-01 {index:02d}",
            "label": f"{index:02d}:00",
            "calls": 10,
            "success": success,
            "failed": 0,
            "limited": 0,
            "text_review": text_review,
        }
        for index in range(24)
    ]


def test_user_monitor_includes_text_review_and_never_exposes_counts(monkeypatch):
    payload = {
        "generated_at": "2026-01-01T00:00:00+08:00",
        "generated_at_label": "01-01 00:00:00",
        "window": "1h",
        "window_label": "近 1 小时",
        "overall": {
            "calls": 10, "success": 7, "failed": 1, "limited": 0, "text_review": 2,
        },
        "models": [
            {
                "model": "gpt-6", "calls": 10, "success": 7, "failed": 1,
                "limited": 0, "text_review": 2, "history": _history(7, 2),
            },
            {
                "model": "gpt-image-2", "calls": 4, "success": 4, "failed": 0,
                "limited": 0, "text_review": 0, "history": _history(4, 0),
            },
        ],
    }
    monkeypatch.setattr(user_monitor_api.public_status_service, "snapshot", lambda window: payload)
    monkeypatch.setattr(portal_module, "require_portal_user", lambda request: {"id": "u1"})
    app = FastAPI()
    app.include_router(user_monitor_api.create_router())
    client = TestClient(app)

    response = client.get("/api/user/monitor?window=1h")
    assert response.status_code == 200, response.text
    data = response.json()
    overall = data["public"]["overall"]
    assert overall["success_rate"] == 90.0  # (7 success + 2 text prompts) / 10 calls
    assert overall["text_review_pct"] == 20.0
    assert set(overall) == {"success_rate", "text_review_pct", "state", "status_label"}
    assert len(data["public"]["history"]) == 24
    assert data["public"]["models"][0]["model"] == "gpt-6"
    assert data["public"]["models"][0]["success_rate"] == 90.0
    assert len(data["public"]["models"][0]["history"]) == 24
    assert "summary" not in data and "personal" not in data

    public_json = json.dumps(data["public"])
    for forbidden in ('"calls"', '"success"', '"failed"', '"limited"', '"text_review"'):
        assert forbidden not in public_json
