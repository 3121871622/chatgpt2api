"""API key total quota and IP whitelist tests (1.9.97)."""
from __future__ import annotations

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import api.user_portal as user_portal_api
import services.user_portal_service as portal_module
from api.support import (
    require_identity,
    reset_request_client_ip,
    set_request_client_ip,
)
from services.auth_service import client_ip_allowed, normalize_allowed_ips
from services.user_billing_service import BillingError, UserBillingService
from services.user_portal_service import UserPortalService


def test_quota_and_ip_whitelist_user_key_api(tmp_path, monkeypatch):
    portal = UserPortalService(
        data_dir=tmp_path,
        database_url=f"sqlite:///{(tmp_path / 'key-limits.db').as_posix()}",
        password_iterations=10_000,
    )
    monkeypatch.setattr(portal_module, "user_portal_service", portal)
    app = FastAPI()
    app.include_router(user_portal_api.create_router())
    client = TestClient(app)
    response = client.post(
        "/api/user/auth/register",
        json={"email": "limits@example.test", "password": "secret-123"},
    )
    assert response.status_code == 200, response.text
    csrf = client.get("/api/user/auth/status").json()["csrf_token"]
    headers = {"X-CSRF-Token": csrf}

    created = client.post(
        "/api/user/keys",
        headers=headers,
        json={
            "name": "quota-and-ip",
            "quota_cents": 1500,
            "allowed_ips": "10.0.0.1, 192.168.0.0/24",
        },
    )
    assert created.status_code == 200, created.text
    item = created.json()["item"]
    raw_key = created.json()["raw_key"]
    assert item["quota_cents"] == 1500
    assert item["quota_used_cents"] == 0
    assert item["allowed_ips"] == ["10.0.0.1", "192.168.0.0/24"]

    updated = client.patch(
        f"/api/user/keys/{item['id']}",
        headers=headers,
        json={"quota_cents": 2000, "allowed_ips": ["10.0.0.1"]},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["item"]["quota_cents"] == 2000
    assert updated.json()["item"]["allowed_ips"] == ["10.0.0.1"]

    bad = client.patch(
        f"/api/user/keys/{item['id']}",
        headers=headers,
        json={"allowed_ips": ["not-an-ip"]},
    )
    assert bad.status_code == 400

    token = set_request_client_ip("10.0.0.2")
    try:
        with pytest.raises(HTTPException) as denied:
            require_identity("Bearer " + raw_key)
        assert denied.value.status_code == 403
    finally:
        reset_request_client_ip(token)
    token = set_request_client_ip("10.0.0.1")
    try:
        identity = require_identity("Bearer " + raw_key)
        assert identity["allowed_ips"] == ["10.0.0.1"]
        assert identity["quota_cents"] == 2000
    finally:
        reset_request_client_ip(token)

    assert client.delete(f"/api/user/keys/{item['id']}", headers=headers).status_code == 200


def test_allowed_ip_helpers():
    assert normalize_allowed_ips("10.0.0.1, 192.168.0.0/24") == [
        "10.0.0.1",
        "192.168.0.0/24",
    ]
    assert client_ip_allowed("10.0.0.8", ["10.0.0.0/24"]) is True
    assert client_ip_allowed("10.0.1.8", ["10.0.0.0/24"]) is False
    assert client_ip_allowed("10.0.0.8", []) is True
    with pytest.raises(ValueError):
        normalize_allowed_ips(["not-an-ip"])


def test_total_quota_blocks_after_threshold_and_free_calls_do_not_consume_it(tmp_path):
    url = f"sqlite:///{(tmp_path / 'quota.db').as_posix()}"
    portal = UserPortalService(data_dir=tmp_path, database_url=url, password_iterations=10_000)
    billing = UserBillingService(url)
    billing.seed_defaults()
    token_model = next(row["model"] for row in billing.list_prices() if row["unit"] == "token")
    user, _ = portal.register_user("quota@example.test", "secret-123")
    billing.adjust_balance(user["id"], 1000, note="seed")
    identity = {
        "id": "quota-key",
        "name": "quota",
        "role": "user",
        "owner_user_id": user["id"],
        "model_limits": [],
        "quota_cents": 10,
    }
    billing.preflight_call(identity, token_model)
    record = billing.charge_call(
        identity=identity,
        call_id="quota-call-1",
        endpoint="/v1/chat/completions",
        model=token_model,
        status="success",
        result={"usage": {"total_tokens": 1_000_000}},
    )
    assert record is not None and record["amount_cents"] == 10
    assert billing.key_quota_used("quota-key") == 10
    with pytest.raises(BillingError, match="总额度已用完"):
        billing.preflight_call(identity, token_model)

    free_identity = {**identity, "id": "free-quota-key", "quota_cents": 100}
    billing.upsert_price(token_model, unit="token", price_cents=0, enabled=True)
    free_record = billing.charge_call(
        identity=free_identity,
        call_id="quota-free-call",
        endpoint="/v1/chat/completions",
        model=token_model,
        status="success",
        result={"usage": {"total_tokens": 1_000_000}},
    )
    assert free_record is not None and free_record["status"] == "free"
    assert billing.key_quota_used("free-quota-key") == 0


def test_user_model_listing_hides_delisted_but_admin_key_stays_unaffected(tmp_path, monkeypatch):
    import services.protocol.openai_v1_models as models_api
    import services.user_billing_service as billing_module

    url = f"sqlite:///{(tmp_path / 'listing.db').as_posix()}"
    portal = UserPortalService(data_dir=tmp_path, database_url=url, password_iterations=10_000)
    billing = UserBillingService(url)
    billing.seed_defaults()
    user, _ = portal.register_user("listing@example.test", "secret-123")
    billing.upsert_price("auto", unit="token", price_cents=0, enabled=False)
    monkeypatch.setattr(billing_module, "user_billing_service", billing)

    user_identity = {
        "id": "listing-key", "role": "user", "owner_user_id": user["id"], "model_limits": [],
    }
    visible = [item["id"] for item in models_api.list_models(user_identity)["data"]]
    assert "auto" not in visible
    assert "gpt-6" in visible and "gpt-image-2" in visible
    limited = {**user_identity, "model_limits": ["gpt-6"]}
    assert [item["id"] for item in models_api.list_models(limited)["data"]] == ["gpt-6"]

    admin_identity = {"id": "admin", "role": "admin"}
    assert "auto" in [item["id"] for item in models_api.list_models(admin_identity)["data"]]
    # A delisted model blocks owner-bound user calls, but admin and legacy
    # unowned keys keep historical access unchanged.
    with pytest.raises(BillingError, match="模型已下架"):
        billing.preflight_call(user_identity, "auto")
    billing.preflight_call(admin_identity, "auto")
    billing.preflight_call({"id": "legacy-key", "role": "user"}, "auto")
