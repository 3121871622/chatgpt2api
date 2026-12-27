"""G12: structured model capability metadata (defaults, admin API, pricing/catalog)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.support as support_api
import api.user_billing as billing_api
import api.user_model_admin as admin_api
import services.user_billing_service as billing_module
import services.user_portal_service as portal_module
from services.creative_catalog_service import CreativeCatalogService
from services.model_channel_service import ModelChannelService
from services.model_profile_service import (
    ModelProfileError,
    ModelProfileService,
    default_model_capabilities,
    normalize_model_capabilities,
)
from services.user_billing_service import UserBillingService
from services.user_portal_service import UserPortalService


def _setup(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'model-capabilities.db').as_posix()}"
    portal = UserPortalService(data_dir=tmp_path, database_url=url, password_iterations=10_000)
    monkeypatch.setattr(portal_module, "user_portal_service", portal)
    billing = UserBillingService(url)
    monkeypatch.setattr(billing_module, "user_billing_service", billing)
    user, pending = portal.register_user("capabilities@example.test", "secret-123")
    assert not pending
    billing.seed_defaults()
    channels = ModelChannelService()
    official = channels.ensure_official_channel()
    assert official is not None
    profile = ModelProfileService()
    return SimpleNamespace(
        portal=portal, billing=billing, channels=channels, profile=profile, user=user
    )


def test_default_capabilities_for_image_and_non_image_models(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    expected = {
        "size_options": [
            {"value": "", "label": "自动"},
            {"value": "1024x1024", "label": "1024 × 1024"},
            {"value": "1024x1536", "label": "1024 × 1536"},
            {"value": "1536x1024", "label": "1536 × 1024"},
        ],
        "max_n": 4,
        "supports_mask": True,
        "supports_stream": False,
        "output_formats": ["png"],
    }
    assert default_model_capabilities() == expected
    for model in ("gpt-image-2", "gpt-6", "some-unknown-model"):
        detail = ctx.profile.get_detail(model)
        assert detail["capabilities"] == expected
    # A returned default is a fresh object; mutating it must not poison the next read.
    detail = ctx.profile.get_detail("gpt-image-2")
    detail["capabilities"]["size_options"].append({"value": "x", "label": "x"})
    assert len(ctx.profile.get_detail("gpt-image-2")["capabilities"]["size_options"]) == 4


def test_save_readback_partial_update_and_delete_reset(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    service = ctx.profile

    saved = service.save_profile("gpt-image-2", {
        "capabilities": {
            "size_options": [
                {"value": "", "label": "自动"},
                {"value": "512x512", "label": "512 × 512"},
            ],
            "max_n": 2,
            "supports_mask": False,
            "supports_stream": True,
            "output_formats": ["png", "webp"],
        }
    })
    assert saved["capabilities"] == {
        "size_options": [
            {"value": "", "label": "自动"},
            {"value": "512x512", "label": "512 × 512"},
        ],
        "max_n": 2,
        "supports_mask": False,
        "supports_stream": True,
        "output_formats": ["png", "webp"],
    }
    assert service.get_detail("gpt-image-2")["capabilities"] == saved["capabilities"]

    # Partial capability update keeps all unspecified capability fields.
    partial = service.save_profile("gpt-image-2", {"capabilities": {"max_n": 3, "supports_mask": True}})
    assert partial["capabilities"]["max_n"] == 3
    assert partial["capabilities"]["supports_mask"] is True
    assert partial["capabilities"]["supports_stream"] is True
    assert partial["capabilities"]["size_options"] == [
        {"value": "", "label": "自动"},
        {"value": "512x512", "label": "512 × 512"},
    ]
    assert partial["capabilities"]["output_formats"] == ["png", "webp"]

    # A normal profile edit that omits capabilities leaves the override untouched.
    renamed = service.save_profile("gpt-image-2", {"display_name": "改名后的图片模型"})
    assert renamed["display_name"] == "改名后的图片模型"
    assert renamed["capabilities"]["max_n"] == 3

    listed = service.list_overrides()
    item = next(row for row in listed if row["model"] == "gpt-image-2")
    assert item["capabilities"]["max_n"] == 3
    assert item["capabilities"]["output_formats"] == ["png", "webp"]

    assert service.delete_profile("gpt-image-2")["deleted"] is True
    assert service.get_detail("gpt-image-2")["capabilities"] == default_model_capabilities()
    assert all(row["model"] != "gpt-image-2" for row in service.list_overrides())


@pytest.mark.parametrize(
    "capabilities",
    [
        "not-a-dict",
        [],
        {"unknown": 1},
        {"max_n": 0},
        {"max_n": 9},
        {"max_n": True},
        {"max_n": "not-a-number"},
        {"supports_mask": "yes"},
        {"supports_stream": 1},
        {"size_options": "not-a-list"},
        {"size_options": [{"value": "x", "label": "x"}] * 13},
        {"size_options": [{"value": "x"}]},
        {"size_options": [{"value": "x", "label": "x", "extra": 1}]},
        {"size_options": [{"value": "x" * 61, "label": "x"}]},
        {"size_options": [{"value": "x", "label": "x" * 61}]},
        {"size_options": [{"value": 1, "label": "x"}]},
        {"output_formats": "png"},
        {"output_formats": ["png"] * 9},
        {"output_formats": ["x" * 33]},
        {"output_formats": [1]},
    ],
)
def test_capability_validation_rejects_bad_payloads(tmp_path, monkeypatch, capabilities):
    ctx = _setup(tmp_path, monkeypatch)
    with pytest.raises(ModelProfileError):
        ctx.profile.save_profile("gpt-image-2", {"capabilities": capabilities})
    # A rejected payload must not partially persist.
    assert ctx.profile.get_detail("gpt-image-2")["capabilities"] == default_model_capabilities()


def test_normalize_capabilities_allows_empty_size_value_and_limits(tmp_path, monkeypatch):
    # The contract explicitly allows value="" ("自动").
    result = normalize_model_capabilities({
        "size_options": [
            {"value": "", "label": "自动"},
            {"value": "1536x1024", "label": "1536 × 1024"},
        ],
        "max_n": "8",
        "output_formats": ["png", "jpeg", "webp"],
    })
    assert result["size_options"][0] == {"value": "", "label": "自动"}
    assert result["max_n"] == 8
    assert result["output_formats"] == ["png", "jpeg", "webp"]
    assert result["supports_mask"] is True and result["supports_stream"] is False


def _admin_client(ctx, monkeypatch):
    monkeypatch.setattr(
        support_api,
        "require_admin",
        lambda _authorization: {"id": "admin", "name": "管理员", "role": "admin"},
    )
    app = FastAPI()
    app.include_router(admin_api.create_router())
    return TestClient(app)


def test_admin_model_profile_api_reads_saves_and_returns_capabilities(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    client = _admin_client(ctx, monkeypatch)

    initial = client.get("/api/admin/model-profiles/gpt-image-2")
    assert initial.status_code == 200, initial.text
    assert initial.json()["capabilities"] == default_model_capabilities()

    saved = client.put(
        "/api/admin/model-profiles/gpt-image-2",
        json={"capabilities": {"max_n": 2, "supports_mask": False, "output_formats": ["png", "webp"]}},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["capabilities"]["max_n"] == 2
    assert saved.json()["capabilities"]["supports_mask"] is False
    # Unspecified fields are kept from defaults / existing state.
    assert saved.json()["capabilities"]["supports_stream"] is False
    assert saved.json()["capabilities"]["size_options"] == default_model_capabilities()["size_options"]

    readback = client.get("/api/admin/model-profiles/gpt-image-2")
    assert readback.status_code == 200
    assert readback.json()["capabilities"] == saved.json()["capabilities"]

    part = client.put(
        "/api/admin/model-profiles/gpt-image-2",
        json={"capabilities": {"max_n": 5}},
    )
    assert part.status_code == 200, part.text
    assert part.json()["capabilities"]["max_n"] == 5
    assert part.json()["capabilities"]["output_formats"] == ["png", "webp"]

    listed = client.get("/api/admin/model-profiles")
    assert listed.status_code == 200
    row = next(item for item in listed.json()["items"] if item["model"] == "gpt-image-2")
    assert row["capabilities"]["max_n"] == 5

    invalid = client.put(
        "/api/admin/model-profiles/gpt-image-2",
        json={"capabilities": {"max_n": 99}},
    )
    assert invalid.status_code == 400
    assert "max_n" in invalid.json()["detail"]["error"]


def _pricing_client(ctx, monkeypatch):
    app = FastAPI()
    app.include_router(billing_api.create_router())
    monkeypatch.setattr(portal_module, "require_portal_user", lambda request: ctx.user)
    monkeypatch.setattr(billing_api, "user_billing_service", ctx.billing)
    monkeypatch.setattr(billing_api, "model_channel_service", ctx.channels)
    monkeypatch.setattr(billing_api, "model_profile_service", ctx.profile)
    monkeypatch.setattr(billing_api, "model_vendor_service", SimpleNamespace(vendor_meta=lambda: {}))
    monkeypatch.setattr(
        billing_api, "public_status_service", SimpleNamespace(snapshot=lambda _window: {"models": []})
    )
    return TestClient(app)


def test_user_pricing_items_include_capabilities_and_reflect_override(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    client = _pricing_client(ctx, monkeypatch)
    response = client.get("/api/user/pricing")
    assert response.status_code == 200, response.text
    row = next(item for item in response.json()["items"] if item["model"] == "gpt-image-2")
    assert row["capabilities"] == default_model_capabilities()

    ctx.profile.save_profile("gpt-image-2", {"capabilities": {"max_n": 3, "supports_mask": False}})
    response = client.get("/api/user/pricing")
    assert response.status_code == 200, response.text
    row = next(item for item in response.json()["items"] if item["model"] == "gpt-image-2")
    assert row["capabilities"]["max_n"] == 3
    assert row["capabilities"]["supports_mask"] is False
    assert row["capabilities"]["supports_stream"] is False


def test_creative_catalog_items_include_capabilities_and_reflect_override(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    catalog = CreativeCatalogService(
        billing_service=ctx.billing, channel_service=ctx.channels, profile_service=ctx.profile
    )
    result = catalog.list_catalog(ctx.user["id"], "image.generate")
    row = next(item for item in result["items"] if item["model"] == "gpt-image-2")
    assert row["capabilities"] == default_model_capabilities()
    before_revision = result["revision"]

    ctx.profile.save_profile("gpt-image-2", {"capabilities": {"max_n": 6, "output_formats": ["png", "webp"]}})
    result = catalog.list_catalog(ctx.user["id"], "image.generate")
    assert result["revision"] != before_revision
    row = next(item for item in result["items"] if item["model"] == "gpt-image-2")
    assert row["capabilities"]["max_n"] == 6
    assert row["capabilities"]["output_formats"] == ["png", "webp"]

    chat = catalog.list_catalog(ctx.user["id"], "chat.complete")
    chat_row = next(item for item in chat["items"] if item["model"] == "gpt-6")
    assert chat_row["capabilities"] == default_model_capabilities()
