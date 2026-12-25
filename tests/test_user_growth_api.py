"""Admin growth APIs (redemptions / rates / announcements / audit) smoke tests."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.user_growth_admin as admin_api
import api.user_growth as user_growth_api
import services.user_portal_service as portal_module
from services.user_billing_service import UserBillingService
from services.user_portal_service import UserPortalService, require_portal_user
from services.user_redemption_service import UserRedemptionService


def _client(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'growth-api.db').as_posix()}"
    portal = UserPortalService(data_dir=tmp_path, database_url=url, password_iterations=10_000)
    billing = UserBillingService(url)
    monkeypatch.setattr(portal_module, "user_portal_service", portal)
    redemption = UserRedemptionService(billing)
    monkeypatch.setattr(admin_api, "user_billing_service", billing)
    monkeypatch.setattr(
        admin_api, "user_redemption_service", redemption
    )
    monkeypatch.setattr(user_growth_api, "user_redemption_service", redemption)
    monkeypatch.setattr(
        admin_api, "require_admin", lambda _authorization: {"id": "admin", "name": "管理员", "role": "admin"}
    )
    app = FastAPI()
    app.include_router(admin_api.create_router())
    app.include_router(user_growth_api.create_router())
    return TestClient(app), portal


def test_admin_growth_api_roundtrip_and_audit(tmp_path, monkeypatch):
    client, portal = _client(tmp_path, monkeypatch)
    user, _pending = portal.register_user("growth-api@example.test", "secret-123")

    created = client.post(
        "/api/admin/redemptions",
        json={"amount_cents": 100, "count": 2, "name": "API smoke"},
    )
    assert created.status_code == 200, created.text
    cards = created.json()["items"]
    assert len(cards) == 2 and cards[0]["code"].startswith("QM")
    listed = client.get("/api/admin/redemptions")
    assert listed.status_code == 200 and len(listed.json()["items"]) == 2

    announcement = client.post(
        "/api/admin/announcements",
        json={"title": "API 公告", "body": "正文", "tone": "info", "enabled": True, "pinned": False},
    )
    assert announcement.status_code == 200, announcement.text
    announcement_id = announcement.json()["id"]
    assert client.get("/api/admin/announcements").json()["items"][0]["title"] == "API 公告"
    assert client.delete(f"/api/admin/announcements/{announcement_id}").status_code == 200

    rate = client.put(
        f"/api/admin/user-rate-overrides/{user['id']}",
        json={"multiplier": 0.25},
    )
    assert rate.status_code == 200, rate.text
    assert rate.json()["multiplier_bp"] == 2500
    rates = client.get("/api/admin/user-rate-overrides")
    assert rates.status_code == 200 and rates.json()["items"][0]["email"] == "growth-api@example.test"
    assert client.delete(f"/api/admin/user-rate-overrides/{user['id']}").status_code == 200

    logs = client.get("/api/admin/audit-logs")
    assert logs.status_code == 200, logs.text
    actions = {item["action"] for item in logs.json()["items"]}
    assert {"redemption.create", "announcement.create", "user_rate.set"} <= actions


def test_user_growth_api_announcements_and_redemption(tmp_path, monkeypatch):
    client, portal = _client(tmp_path, monkeypatch)
    user, _pending = portal.register_user("growth-user@example.test", "secret-123")
    client.app.dependency_overrides[require_portal_user] = lambda: user

    created_announcement = client.post(
        "/api/admin/announcements",
        json={"title": "用户端公告", "body": "可见正文", "tone": "success", "enabled": True},
    )
    assert created_announcement.status_code == 200
    visible = client.get("/api/user/announcements")
    assert visible.status_code == 200
    assert visible.json()["items"][0]["title"] == "用户端公告"

    created_codes = client.post(
        "/api/admin/redemptions", json={"amount_cents": 250, "count": 1, "name": "用户兑换"}
    )
    assert created_codes.status_code == 200
    code = created_codes.json()["items"][0]["code"]
    redeemed = client.post("/api/user/redemptions/redeem", json={"code": code})
    assert redeemed.status_code == 200, redeemed.text
    assert redeemed.json()["amount_cents"] == 250
    assert redeemed.json()["balance_cents"] == 250
    again = client.post("/api/user/redemptions/redeem", json={"code": code})
    assert again.status_code == 400
