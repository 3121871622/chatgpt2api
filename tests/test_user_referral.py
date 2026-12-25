"""Referral / invite reward tests (1.9.100)."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.user_portal as user_portal_api
import api.user_referral as user_referral_api
import services.user_billing_service as billing_module
import services.user_referral_service as referral_module
import services.user_portal_service as portal_module
from services.user_billing_service import UserBillingService
from services.user_portal_service import UserPortalService
from services.user_referral_service import user_referral_service


def test_invite_code_register_rewards_both_sides_once_and_lists_admin(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'referral.db').as_posix()}"
    portal = UserPortalService(data_dir=tmp_path, database_url=url, password_iterations=10_000)
    billing = UserBillingService(url)
    monkeypatch.setattr(portal_module, "user_portal_service", portal)
    monkeypatch.setattr(billing_module, "user_billing_service", billing)
    monkeypatch.setattr(referral_module, "user_billing_service", billing)

    updated = portal.update_settings({
        "invite_enabled": True,
        "invite_reward_inviter_cents": 120,
        "invite_reward_invitee_cents": 80,
    })
    assert updated["invite_enabled"] is True
    assert updated["invite_reward_inviter_cents"] == 120
    assert updated["invite_reward_invitee_cents"] == 80
    assert portal.public_config()["invite_enabled"] is True

    app = FastAPI()
    app.include_router(user_portal_api.create_router())
    app.include_router(user_referral_api.create_router())
    inviter_client = TestClient(app)
    inviter_response = inviter_client.post(
        "/api/user/auth/register",
        json={"email": "inviter@example.test", "password": "secret-123"},
    )
    assert inviter_response.status_code == 200, inviter_response.text
    inviter_id = inviter_response.json()["user"]["id"]

    center = inviter_client.get("/api/user/referral")
    assert center.status_code == 200, center.text
    data = center.json()
    assert data["enabled"] is True
    assert len(data["code"]) == 8
    assert data["invited_count"] == 0

    invitee_client = TestClient(app)
    bad = invitee_client.post(
        "/api/user/auth/register",
        json={"email": "badcode@example.test", "password": "secret-123", "invite_code": "NOPE0000"},
    )
    assert bad.status_code == 400

    invitee_response = invitee_client.post(
        "/api/user/auth/register",
        json={"email": "invitee@example.test", "password": "secret-123", "invite_code": data["code"]},
    )
    assert invitee_response.status_code == 200, invitee_response.text
    invitee_id = invitee_response.json()["user"]["id"]
    assert billing.wallet(inviter_id)["balance_cents"] == 120
    assert billing.wallet(invitee_id)["balance_cents"] == 80

    # Replaying the same invite must not double-credit either wallet.
    user_referral_service.record_registration(inviter_id, invitee_id, invite_code=data["code"])
    assert billing.wallet(inviter_id)["balance_cents"] == 120
    assert billing.wallet(invitee_id)["balance_cents"] == 80

    center = inviter_client.get("/api/user/referral").json()
    assert center["invited_count"] == 1
    assert center["rewarded_count"] == 1
    assert center["total_reward_cents"] == 120
    assert center["items"][0]["status"] == "rewarded"
    assert "***@" in center["items"][0]["invitee_label"]

    admin = user_referral_service.admin_overview()
    assert admin["total"] == 1
    assert admin["stats"]["rewarded"] == 1
    assert admin["items"][0]["inviter"]["email"] == "inviter@example.test"
    assert admin["items"][0]["invitee"]["email"] == "invitee@example.test"
    assert admin["items"][0]["reward_invitee_cents"] == 80
