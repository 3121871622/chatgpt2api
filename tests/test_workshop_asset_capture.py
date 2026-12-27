"""Phase2-D: successful creative workshop results auto-save to the cookie owner's assets."""
from __future__ import annotations

import io
from types import SimpleNamespace

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from PIL import Image

import api.user_workshop as user_workshop_api
import services.user_billing_service as billing_module
import services.user_portal_service as portal_module
from services.creative_invocation_service import creative_invocation_service
from services.log_service import LoggedCall as RealLoggedCall
from services.model_channel_service import ModelChannelService
from services.user_asset_service import UserAssetService
from services.user_billing_service import UserBillingService
from services.user_portal_service import UserPortalService, require_portal_user

BASE_URL = "https://workshop.example.test"


def _setup(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'workshop-assets.db').as_posix()}"
    portal = UserPortalService(data_dir=tmp_path, database_url=url, password_iterations=10_000)
    monkeypatch.setattr(portal_module, "user_portal_service", portal)
    billing = UserBillingService(url)
    monkeypatch.setattr(billing_module, "user_billing_service", billing)
    user, pending = portal.register_user("workshop-assets@example.test", "secret-123")
    assert not pending
    billing.seed_defaults()
    channels = ModelChannelService()
    official = channels.ensure_official_channel()
    assert official is not None
    billing.adjust_balance(user["id"], 2000, note="test")

    images_dir = tmp_path / "images"
    images_dir.mkdir()
    assets = UserAssetService(url, images_dir=images_dir)
    monkeypatch.setattr(user_workshop_api, "user_asset_service", assets)
    monkeypatch.setattr(user_workshop_api, "resolve_image_base_url", lambda request: BASE_URL)
    return SimpleNamespace(
        portal=portal, billing=billing, channels=channels, user=user,
        images_dir=images_dir, assets=assets,
    )


def _client(ctx, user=None):
    app = FastAPI()
    app.include_router(user_workshop_api.create_router())
    app.dependency_overrides[require_portal_user] = (lambda: user) if user is not None else (lambda: ctx.user)
    return TestClient(app)


def _write_image(ctx, rel="2026/12/27/result-1.png", color=(200, 30, 30)):
    path = ctx.images_dir / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    Image.new("RGB", (16, 12), color).save(buf, format="PNG")
    data = buf.getvalue()
    path.write_bytes(data)
    return f"/images/{rel}", data


def _result(*urls):
    return {
        "created": 1,
        "data": [{"url": url} for url in urls],
        "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
    }


def _mock_handler(monkeypatch, handler):
    monkeypatch.setattr(
        creative_invocation_service, "handler_for", lambda operation, **kwargs: handler
    )


def test_generate_success_captures_absolute_local_url_for_owner(monkeypatch, tmp_path):
    ctx = _setup(tmp_path, monkeypatch)
    relative_url, _ = _write_image(ctx, "2026/12/27/generate-1.png")
    absolute_url = BASE_URL + relative_url
    seen_payloads = []

    def handler(payload):
        seen_payloads.append(payload)
        return _result(absolute_url)

    _mock_handler(monkeypatch, handler)
    captured_calls = []
    original_logged_call = user_workshop_api.LoggedCall

    class CapturingLoggedCall(original_logged_call):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            captured_calls.append(self)

    monkeypatch.setattr(user_workshop_api, "LoggedCall", CapturingLoggedCall)
    client = _client(ctx)
    response = client.post(
        "/api/user/workshop/generate",
        json={"model": "gpt-image-2", "prompt": "一只在沙发上的猫", "n": 1, "quality": "auto"},
    )
    assert response.status_code == 200, response.text
    # The response is exactly the handler payload shape (internal fields stripped).
    assert response.json() == _result(absolute_url)

    page = ctx.assets.list(ctx.user["id"])
    assert page["total"] == 1
    asset = page["items"][0]
    assert asset["url"] == relative_url
    assert asset["source"] == "workshop"
    assert asset["model"] == "gpt-image-2"
    assert asset["prompt"] == "一只在沙发上的猫"
    assert asset["call_id"] == captured_calls[0].call_id
    assert asset["path"] == "2026/12/27/generate-1.png"
    assert (asset["width"], asset["height"]) == (16, 12)
    # A different user's list cannot see the captured item.
    assert ctx.assets.list("another-user")["total"] == 0


def test_edit_success_captures_relative_local_url_for_owner(monkeypatch, tmp_path):
    ctx = _setup(tmp_path, monkeypatch)
    relative_url, image_data = _write_image(ctx, "2026/12/27/edit-1.png", (20, 100, 200))

    def handler(payload):
        return _result(relative_url)

    _mock_handler(monkeypatch, handler)
    client = _client(ctx)
    response = client.post(
        "/api/user/workshop/edit",
        data={"model": "gpt-image-2", "prompt": "把背景改成海边", "n": "1", "quality": "auto"},
        files={"images": ("source.png", image_data, "image/png")},
    )
    assert response.status_code == 200, response.text
    assert response.json() == _result(relative_url)

    page = ctx.assets.list(ctx.user["id"])
    assert page["total"] == 1
    asset = page["items"][0]
    assert asset["url"] == relative_url
    assert asset["source"] == "workshop"
    assert asset["model"] == "gpt-image-2"
    assert asset["prompt"] == "把背景改成海边"
    assert asset["call_id"]


def test_repeated_urls_are_not_duplicated(monkeypatch, tmp_path):
    ctx = _setup(tmp_path, monkeypatch)
    relative_url, _ = _write_image(ctx, "2026/12/27/repeat-1.png")

    def handler(payload):
        # Same URL twice in one payload plus the same URL again in a later call.
        return _result(relative_url, relative_url)

    _mock_handler(monkeypatch, handler)
    client = _client(ctx)
    for _ in range(2):
        response = client.post(
            "/api/user/workshop/generate",
            json={"model": "gpt-image-2", "prompt": "重复结果测试", "n": 1, "quality": "auto"},
        )
        assert response.status_code == 200, response.text
    assert ctx.assets.list(ctx.user["id"])["total"] == 1


def test_external_url_with_local_looking_path_is_not_captured(monkeypatch, tmp_path):
    ctx = _setup(tmp_path, monkeypatch)
    _write_image(ctx, "2026/12/27/local-1.png")
    calls = []

    def record_capture(*args, **kwargs):
        calls.append((args, kwargs))
        return {"created": 0, "duplicates": 0, "failed": 0, "items": [], "errors": []}

    monkeypatch.setattr(ctx.assets, "capture_generated_result", record_capture)

    def handler(payload):
        return _result("https://evil.example/images/2026/12/27/local-1.png")

    _mock_handler(monkeypatch, handler)
    response = _client(ctx).post(
        "/api/user/workshop/generate",
        json={"model": "gpt-image-2", "prompt": "外链不应保存", "n": 1, "quality": "auto"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"][0]["url"] == "https://evil.example/images/2026/12/27/local-1.png"
    assert calls == []
    assert ctx.assets.list(ctx.user["id"])["total"] == 0


def test_capture_exception_is_best_effort_and_logged(monkeypatch, tmp_path):
    ctx = _setup(tmp_path, monkeypatch)
    relative_url, _ = _write_image(ctx, "2026/12/27/boom-1.png")
    _mock_handler(monkeypatch, lambda payload: _result(relative_url))
    warnings = []

    def boom(*args, **kwargs):
        raise RuntimeError("asset storage exploded")

    monkeypatch.setattr(user_workshop_api, "user_asset_service", SimpleNamespace(capture_generated_result=boom))
    monkeypatch.setattr(
        user_workshop_api, "logger", SimpleNamespace(warning=lambda payload: warnings.append(payload))
    )
    response = _client(ctx).post(
        "/api/user/workshop/generate",
        json={"model": "gpt-image-2", "prompt": "资产失败不影响生成", "n": 1, "quality": "auto"},
    )
    assert response.status_code == 200, response.text
    assert response.json() == _result(relative_url)
    assert len(warnings) == 1
    assert warnings[0]["event"] == "user_asset_capture_failed"
    assert warnings[0]["error_type"] == "RuntimeError"
    assert warnings[0]["call_id"]
    assert ctx.assets.list(ctx.user["id"])["total"] == 0


def test_generation_failure_does_not_capture(monkeypatch, tmp_path):
    ctx = _setup(tmp_path, monkeypatch)
    relative_url, _ = _write_image(ctx, "2026/12/27/failed-1.png")

    def handler(payload):
        raise HTTPException(status_code=502, detail={"error": "upstream down", "code": "upstream_error"})

    _mock_handler(monkeypatch, handler)
    response = _client(ctx).post(
        "/api/user/workshop/generate",
        json={"model": "gpt-image-2", "prompt": "生成失败测试", "n": 1, "quality": "auto"},
    )
    assert response.status_code == 502
    assert ctx.assets.list(ctx.user["id"])["total"] == 0


def test_no_owner_identity_skips_capture_without_breaking_response(monkeypatch, tmp_path):
    ctx = _setup(tmp_path, monkeypatch)
    relative_url, _ = _write_image(ctx, "2026/12/27/no-owner-1.png")
    _mock_handler(monkeypatch, lambda payload: _result(relative_url))
    original_build_identity = creative_invocation_service.build_identity

    def no_owner_identity(user_id, *, name, operation=""):
        identity = original_build_identity(user_id, name=name, operation=operation)
        identity["owner_user_id"] = ""
        return identity

    monkeypatch.setattr(creative_invocation_service, "build_identity", no_owner_identity)
    response = _client(ctx).post(
        "/api/user/workshop/generate",
        json={"model": "gpt-image-2", "prompt": "无 owner 跳过资产", "n": 1, "quality": "auto"},
    )
    assert response.status_code == 200, response.text
    assert response.json() == _result(relative_url)
    assert ctx.assets.list(ctx.user["id"])["total"] == 0
