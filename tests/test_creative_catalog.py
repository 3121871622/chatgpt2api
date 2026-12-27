"""P0 creative catalog + official adapter eligibility tests (2.8.20)."""
from __future__ import annotations

import base64
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.user_creative as user_creative_api
import api.user_workshop as user_workshop_api
import services.user_billing_service as billing_module
import services.user_portal_service as portal_module
from services.creative_catalog_service import (
    CreativeCatalogError,
    CreativeCatalogService,
)
from services.creative_invocation_service import creative_invocation_service
from services.model_channel_service import ModelChannelService
from services.user_billing_service import UserBillingService
from services.user_portal_service import UserPortalService, require_portal_user


def _setup(
    tmp_path,
    monkeypatch,
    *,
    group_code: str | None = None,
    allowed_models: list[str] | None = None,
):
    """Fresh portal DB with catalog prices, an optional group and the official channel."""
    url = f"sqlite:///{(tmp_path / 'creative-catalog.db').as_posix()}"
    portal = UserPortalService(data_dir=tmp_path, database_url=url, password_iterations=10_000)
    monkeypatch.setattr(portal_module, "user_portal_service", portal)
    billing = UserBillingService(url)
    monkeypatch.setattr(billing_module, "user_billing_service", billing)

    user, pending = portal.register_user("creative@example.test", "secret-123")
    assert not pending
    billing.seed_defaults()
    group = None
    if group_code:
        group = billing.create_group(
            code=group_code,
            name=group_code,
            multiplier_bp=10000,
            allowed_models=allowed_models or [],
        )
        billing.select_user_group(user["id"], group["id"])

    channels = ModelChannelService()
    official = channels.ensure_official_channel()
    assert official is not None
    return SimpleNamespace(
        portal=portal, billing=billing, channels=channels, user=user, group=group, official=official
    )


def _catalog(ctx) -> CreativeCatalogService:
    return CreativeCatalogService(
        billing_service=ctx.billing, channel_service=ctx.channels
    )


def _add_seedream_channel(ctx, *, groups: list[str] | None = None):
    channel = ctx.channels.create({
        "name": "seedream test",
        "protocol": "seedream",
        "capabilities": ["image", "image_edit"],
        "base_url": "https://example.test/seedream",
        "api_key": "sk-seedream-test",
        "models": ["seedream-5.5"],
        "groups": groups or ["default"],
        "enabled": True,
    })
    ctx.billing.upsert_price("seedream-5.5", unit="image", price_cents=8, enabled=True)
    return channel


def test_official_catalog_maps_models_to_operations(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    catalog = _catalog(ctx)
    uid = ctx.user["id"]

    generated = catalog.list_catalog(uid, "image.generate")
    generated_by_model = {item["model"]: item for item in generated["items"]}
    assert "gpt-image-2" in generated_by_model
    assert "gpt-6" not in generated_by_model
    image_item = generated_by_model["gpt-image-2"]
    for key in (
        "model", "display_name", "vendor", "kind", "unit", "effective_price_cents",
        "price_cents", "free_active", "promotion_name", "operations", "callable",
        "unavailable_reason",
    ):
        assert key in image_item, key
    assert image_item["callable"] is True
    assert image_item["unavailable_reason"] is None
    assert set(image_item["operations"]) == {"image.generate", "image.edit"}
    assert image_item["unit"] == "image"
    assert image_item["kind"] == "image"
    assert image_item["price_cents"] >= 0
    assert generated["empty_reason"] is None

    edited = catalog.list_catalog(uid, "image.edit")
    assert "gpt-image-2" in {item["model"] for item in edited["items"]}

    chat = catalog.list_catalog(uid, "chat.complete")
    chat_models = {item["model"] for item in chat["items"]}
    assert {"gpt-6", "auto"} <= chat_models
    assert "gpt-image-2" not in chat_models
    gpt6 = next(item for item in chat["items"] if item["model"] == "gpt-6")
    assert gpt6["operations"] == ["chat.complete"]
    assert gpt6["kind"] == "chat"
    assert gpt6["unit"] == "token"

    decision = catalog.resolve_for_invoke(uid, "image.generate", "gpt-image-2")
    assert decision["protocol"] == "official"
    assert "image.edit" in decision["operations"]


def test_seedream_channel_without_adapter_is_not_returned_or_callable(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch, group_code="huihua")
    _add_seedream_channel(ctx, groups=["huihua"])
    catalog = _catalog(ctx)

    generated = catalog.list_catalog(ctx.user["id"], "image.generate")
    assert "seedream-5.5" not in {item["model"] for item in generated["items"]}
    # The price + channel exist, but protocol=seedream has no registered adapter.
    with pytest.raises(CreativeCatalogError) as info:
        catalog.resolve_for_invoke(ctx.user["id"], "image.generate", "seedream-5.5")
    assert info.value.status_code == 422
    assert info.value.detail["code"] == "operation_not_supported"


def test_operation_mismatch_and_missing_image_edit_capability(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    catalog = _catalog(ctx)
    uid = ctx.user["id"]

    with pytest.raises(CreativeCatalogError) as info:
        catalog.resolve_for_invoke(uid, "image.generate", "gpt-6")
    assert info.value.status_code == 422
    assert info.value.detail["code"] == "operation_not_supported"

    with pytest.raises(CreativeCatalogError) as info:
        catalog.resolve_for_invoke(uid, "chat.complete", "gpt-image-2")
    assert info.value.detail["code"] == "operation_not_supported"

    # Without image_edit on the official channel the edit operation disappears...
    ctx.channels.update(ctx.official["id"], {"capabilities": ["text", "image"]})
    assert "gpt-image-2" not in {
        item["model"] for item in catalog.list_catalog(uid, "image.edit")["items"]
    }
    assert "gpt-image-2" in {
        item["model"] for item in catalog.list_catalog(uid, "image.generate")["items"]
    }

    # ...and ensure_official_channel idempotently restores it without rebuilding the channel.
    repaired = ctx.channels.ensure_official_channel()
    assert repaired["id"] == ctx.official["id"]
    assert "image_edit" in repaired["capabilities"]
    assert "gpt-image-2" in {
        item["model"] for item in catalog.list_catalog(uid, "image.edit")["items"]
    }
    assert sum(1 for c in ctx.channels.list_channels() if c["protocol"] == "official") == 1


def test_catalog_respects_group_allowed_models(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch, group_code="limited", allowed_models=["gpt-image-2"])
    catalog = _catalog(ctx)
    uid = ctx.user["id"]

    generated_models = {item["model"] for item in catalog.list_catalog(uid, "image.generate")["items"]}
    assert generated_models == {"gpt-image-2"}
    assert catalog.list_catalog(uid, "chat.complete")["items"] == []
    with pytest.raises(CreativeCatalogError) as info:
        catalog.resolve_for_invoke(uid, "chat.complete", "gpt-6")
    assert info.value.status_code == 403
    assert info.value.detail["code"] == "model_not_in_group"


def test_catalog_unknown_operation_and_missing_pricing(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    catalog = _catalog(ctx)
    with pytest.raises(CreativeCatalogError) as info:
        catalog.list_catalog(ctx.user["id"], "not.an.operation")
    assert info.value.status_code == 400
    assert info.value.detail["code"] == "operation_not_supported"

    with pytest.raises(CreativeCatalogError) as info:
        catalog.resolve_for_invoke(ctx.user["id"], "image.generate", "not-a-real-model")
    assert info.value.status_code == 404
    assert info.value.detail["code"] == "model_not_found"


def test_price_unit_mismatch_is_not_offered(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    catalog = _catalog(ctx)
    # A misconfigured token-priced image model must not be sent to the image handler.
    ctx.billing.upsert_price("gpt-image-2", unit="token", price_cents=10, enabled=True)
    assert "gpt-image-2" not in {
        item["model"] for item in catalog.list_catalog(ctx.user["id"], "image.generate")["items"]
    }
    with pytest.raises(CreativeCatalogError) as info:
        catalog.resolve_for_invoke(ctx.user["id"], "image.generate", "gpt-image-2")
    assert info.value.status_code == 422
    assert info.value.detail["code"] == "operation_not_supported"


def test_catalog_cookie_api_contract(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    app = FastAPI()
    app.include_router(user_creative_api.create_router())
    app.dependency_overrides[require_portal_user] = lambda: ctx.user
    client = TestClient(app)

    response = client.get("/api/user/creative/catalog", params={"operation": "image.generate"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["operation"] == "image.generate"
    assert body["group_code"] == "default"
    assert body["revision"].startswith("catalog:")
    assert "gpt-image-2" in {item["model"] for item in body["items"]}

    bad = client.get("/api/user/creative/catalog", params={"operation": "nope"})
    assert bad.status_code == 400
    assert bad.json()["detail"]["code"] == "operation_not_supported"

    # A fresh app has no dependency override; the cookie dependency must reject.
    fresh = FastAPI()
    fresh.include_router(user_creative_api.create_router())
    assert TestClient(fresh).get(
        "/api/user/creative/catalog", params={"operation": "image.generate"}
    ).status_code == 401


_ONE_PIXEL_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9Z0YQAAAAASUVORK5CYII="
)


def _workshop_client(ctx):
    app = FastAPI()
    app.include_router(user_workshop_api.create_router())
    app.dependency_overrides[require_portal_user] = lambda: ctx.user
    return TestClient(app)


def test_workshop_cookie_endpoints_use_catalog_and_official_mock(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    ctx.billing.adjust_balance(ctx.user["id"], 1000, note="test")
    client = _workshop_client(ctx)
    seen: list[tuple[str, str]] = []

    def fake_image_handler(payload):
        seen.append(("image", str(payload.get("model"))))
        return {
            "created": 1,
            "data": [{"url": "https://example.test/result.png"}],
            "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
        }

    def fake_chat_handler(payload):
        seen.append(("chat", str(payload.get("model"))))
        return {
            "choices": [{"message": {"role": "assistant", "content": '{"reply":"好的","prompt":"a cat"}'}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        }

    def fake_dispatch(operation, *, protocol="official", channel_id=None):
        assert protocol == "official"
        assert channel_id == ctx.official["id"]
        if operation == "chat.complete":
            return fake_chat_handler
        return fake_image_handler

    monkeypatch.setattr(creative_invocation_service, "handler_for", fake_dispatch)

    generated = client.post(
        "/api/user/workshop/generate",
        json={"model": "gpt-image-2", "prompt": "一只在沙发上的猫", "n": 1, "quality": "auto"},
    )
    assert generated.status_code == 200, generated.text
    assert generated.json()["data"][0]["url"] == "https://example.test/result.png"
    assert ("image", "gpt-image-2") in seen

    edited = client.post(
        "/api/user/workshop/edit",
        data={"model": "gpt-image-2", "prompt": "把背景改成海边", "n": "1", "quality": "auto"},
        files={"images": ("pixel.png", _ONE_PIXEL_PNG, "image/png")},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["data"][0]["url"] == "https://example.test/result.png"

    assistant = client.post(
        "/api/user/workshop/assistant",
        json={"model": "gpt-6", "message": "帮我画一只猫"},
    )
    assert assistant.status_code == 200, assistant.text
    assert assistant.json()["reply"] == "好的"
    assert assistant.json()["prompt"] == "a cat"

    # The old hard-coded images endpoint is not used, but the wallet is still charged
    # through LoggedCall's owner-bound path; spend is observable in the billing records.
    assert len(ctx.billing.billing_records(ctx.user["id"])) >= 1
    assert ctx.billing.wallet(ctx.user["id"])["balance_cents"] < 1000


def test_workshop_mismatched_operation_is_not_the_old_400_blackhole(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    ctx.billing.adjust_balance(ctx.user["id"], 1000, note="test")
    client = _workshop_client(ctx)

    mismatch = client.post(
        "/api/user/workshop/generate",
        json={"model": "gpt-6", "prompt": "一只猫"},
    )
    assert mismatch.status_code == 422
    assert mismatch.json()["detail"]["code"] == "operation_not_supported"
    assert "unsupported image model" not in mismatch.text
    assert ctx.billing.billing_records(ctx.user["id"]) == []

    # A channel-only image model is visible to its group but has no adapter yet: reject
    # with the operation-level code before any upstream call or charge.
    ctx.billing.select_user_group(ctx.user["id"], ctx.billing.create_group(code="huihua", name="huihua")["id"])
    _add_seedream_channel(ctx, groups=["huihua"])
    seedream = client.post(
        "/api/user/workshop/generate",
        json={"model": "seedream-5.5", "prompt": "一只猫"},
    )
    assert seedream.status_code == 422
    assert seedream.json()["detail"]["code"] == "operation_not_supported"
    assert "unsupported image model" not in seedream.text
