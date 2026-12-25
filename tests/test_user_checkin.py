"""Daily check-in reward tests (1.9.96)."""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.user_growth as user_growth_api
import api.user_portal as user_portal_api
import services.user_checkin_service as checkin_module
import services.user_portal_service as portal_module
from services.admin_auth_service import admin_auth_service
from services.user_billing_service import UserBillingService
from services.user_portal_service import UserPortalError, UserPortalService


def _setup(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'checkin.db').as_posix()}"
    portal = UserPortalService(data_dir=tmp_path, database_url=url, password_iterations=10_000)
    billing = UserBillingService(url)
    monkeypatch.setattr(portal_module, "user_portal_service", portal)
    monkeypatch.setattr(checkin_module, "user_billing_service", billing)
    monkeypatch.setattr(admin_auth_service, "current_admin_path", lambda: "/ops-console")
    app = FastAPI()
    app.include_router(user_portal_api.create_router())
    app.include_router(user_growth_api.create_router())
    return portal, billing, TestClient(app)


def test_daily_checkin_is_once_per_day_and_credits_wallet(tmp_path, monkeypatch):
    portal, billing, client = _setup(tmp_path, monkeypatch)
    user, _ = portal.register_user("checkin@example.test", "secret-123")
    assert client.post(
        "/api/user/auth/login", json={"email": "checkin@example.test", "password": "secret-123"}
    ).status_code == 200
    csrf = client.get("/api/user/auth/status").json()["csrf_token"]
    headers = {"X-CSRF-Token": csrf}

    assert client.get("/api/user/checkin").json()["enabled"] is False
    assert client.post("/api/user/checkin", headers=headers).status_code == 400

    portal.update_settings(
        {"checkin_enabled": True, "checkin_reward_min_cents": 10, "checkin_reward_max_cents": 10}
    )
    before = client.get("/api/user/checkin")
    assert before.status_code == 200, before.text
    assert before.json() == {
        "enabled": True,
        "checked_in": False,
        "reward_cents": 0,
        "reward_min_cents": 10,
        "reward_max_cents": 10,
        "date": before.json()["date"],
    }

    first = client.post("/api/user/checkin", headers=headers)
    assert first.status_code == 200, first.text
    data = first.json()
    assert data["checked_in"] is True
    assert data["reward_cents"] == 10
    assert data["balance_cents"] == 10
    assert data["already_checked_in"] is False
    assert billing.wallet(user["id"])["balance_cents"] == 10

    second = client.post("/api/user/checkin", headers=headers)
    assert second.status_code == 200, second.text
    assert second.json()["checked_in"] is True
    assert second.json()["reward_cents"] == 10
    assert second.json()["already_checked_in"] is True
    assert billing.wallet(user["id"])["balance_cents"] == 10
    ledger = billing.ledger(user["id"], limit=10)
    assert ledger[0]["kind"] == "checkin"
    assert ledger[0]["amount_cents"] == 10
    assert sum(1 for row in ledger if row["kind"] == "checkin") == 1


def test_checkin_settings_validation(tmp_path, monkeypatch):
    portal, _billing, _client = _setup(tmp_path, monkeypatch)
    with pytest.raises(UserPortalError):
        portal.update_settings({"checkin_reward_min_cents": 100, "checkin_reward_max_cents": 50})
    with pytest.raises(UserPortalError):
        portal.update_settings({"checkin_enabled": True, "checkin_reward_min_cents": 0})
