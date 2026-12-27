"""P1 OpenAI-compatible creative channel adapter tests (2.8.21)."""
from __future__ import annotations

import base64
import io
import json
import urllib.error
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import api.user_workshop as user_workshop_api
import services.creative_adapters.openai_compat as openai_compat
import services.user_billing_service as billing_module
import services.user_portal_service as portal_module
from services.creative_catalog_service import CreativeCatalogError, CreativeCatalogService
from services.creative_invocation_service import creative_invocation_service
from services.model_channel_service import ModelChannelService
from services.user_billing_service import UserBillingService
from services.user_portal_service import UserPortalService, require_portal_user


def _setup(tmp_path, monkeypatch, *, group_code: str = "huihua"):
    url = f"sqlite:///{(tmp_path / 'creative-openai.db').as_posix()}"
    portal = UserPortalService(data_dir=tmp_path, database_url=url, password_iterations=10_000)
    monkeypatch.setattr(portal_module, "user_portal_service", portal)
    billing = UserBillingService(url)
    monkeypatch.setattr(billing_module, "user_billing_service", billing)

    user, pending = portal.register_user("creative-p1@example.test", "secret-123")
    assert not pending
    billing.seed_defaults()
    group = billing.create_group(code=group_code, name="绘画", multiplier_bp=10000)
    billing.select_user_group(user["id"], group["id"])

    channels = ModelChannelService()
    official = channels.ensure_official_channel()
    assert official is not None
    return SimpleNamespace(
        portal=portal, billing=billing, channels=channels, user=user, group=group, official=official
    )


def _catalog(ctx) -> CreativeCatalogService:
    return CreativeCatalogService(billing_service=ctx.billing, channel_service=ctx.channels)


def _add_openai_channel(
    ctx,
    *,
    capabilities: list[str] | None = None,
    models: list[str] | None = None,
    groups: list[str] | None = None,
    base_url: str = "https://api.klong.lat/",
    api_key: str | None = "sk-test-secret",
    priority: int = 100,
    name: str = "恐龙-字节绘画",
):
    models = models or ["seedream-5.5", "seedream-5.5-b", "deepseek-chat"]
    payload: dict[str, object] = {
        "name": name,
        "protocol": "openai",
        "capabilities": capabilities if capabilities is not None else ["text", "image", "image_edit"],
        "base_url": base_url,
        "models": models,
        "groups": groups or ["huihua"],
        "priority": priority,
        "weight": 1,
        "enabled": True,
    }
    if api_key is not None:
        payload["api_key"] = api_key
    channel = ctx.channels.create(payload)
    for model in models:
        if model == "deepseek-chat":
            ctx.billing.upsert_price(model, unit="token", price_cents=10, enabled=True)
        else:
            ctx.billing.upsert_price(model, unit="image", price_cents=8, enabled=True)
    return channel


class _FakeResponse:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, limit: int = -1) -> bytes:
        return self._body if limit is None or limit < 0 else self._body[:limit]


def _client(ctx):
    app = FastAPI()
    app.include_router(user_workshop_api.create_router())
    app.dependency_overrides[require_portal_user] = lambda: ctx.user
    return TestClient(app)


def test_openai_endpoint_url_normalization():
    assert openai_compat.openai_endpoint_url(
        "https://api.klong.lat/", "/images/generations"
    ) == "https://api.klong.lat/v1/images/generations"
    assert openai_compat.openai_endpoint_url(
        "https://api.klong.lat/v1", "/images/generations"
    ) == "https://api.klong.lat/v1/images/generations"
    assert openai_compat.openai_endpoint_url(
        "https://api.klong.lat/v1/", "/chat/completions"
    ) == "https://api.klong.lat/v1/chat/completions"
    assert openai_compat.openai_endpoint_url(
        "https://api.klong.lat/v1/chat/completions", "/chat/completions"
    ) == "https://api.klong.lat/v1/chat/completions"
    assert openai_compat.openai_endpoint_url("", "/images/generations") == ""


def test_catalog_lists_openai_models_for_huihua_not_default(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    channel = _add_openai_channel(ctx)
    catalog = _catalog(ctx)

    huihua_generate = catalog.list_catalog(ctx.user["id"], "image.generate")
    names = {item["model"] for item in huihua_generate["items"]}
    assert {"seedream-5.5", "seedream-5.5-b"} <= names
    seedream = next(item for item in huihua_generate["items"] if item["model"] == "seedream-5.5")
    assert seedream["callable"] is True and seedream["unavailable_reason"] is None
    assert set(seedream["operations"]) == {"image.generate", "image.edit"}
    assert seedream["unit"] == "image" and seedream["kind"] == "image"

    chat_names = {item["model"] for item in catalog.list_catalog(ctx.user["id"], "chat.complete")["items"]}
    assert "deepseek-chat" in chat_names
    decision = catalog.resolve_for_invoke(ctx.user["id"], "image.generate", "seedream-5.5")
    assert decision["protocol"] == "openai"
    assert decision["channel_id"] == channel["id"]
    assert decision["channel_name"] == "恐龙-字节绘画"

    default_user, _pending = ctx.portal.register_user("creative-default@example.test", "secret-123")
    assert "seedream-5.5" not in {
        item["model"] for item in catalog.list_catalog(default_user["id"], "image.generate")["items"]
    }
    assert "deepseek-chat" not in {
        item["model"] for item in catalog.list_catalog(default_user["id"], "chat.complete")["items"]
    }
    assert "gpt-image-2" in {
        item["model"] for item in catalog.list_catalog(default_user["id"], "image.generate")["items"]
    }


def test_openai_channel_capabilities_gate_edit_and_chat(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    channel = _add_openai_channel(ctx, capabilities=["image", "text"])
    catalog = _catalog(ctx)

    generated = catalog.list_catalog(ctx.user["id"], "image.generate")
    seedream = next(item for item in generated["items"] if item["model"] == "seedream-5.5")
    assert seedream["operations"] == ["image.generate"]
    assert "seedream-5.5" not in {
        item["model"] for item in catalog.list_catalog(ctx.user["id"], "image.edit")["items"]
    }
    with pytest.raises(CreativeCatalogError) as info:
        catalog.resolve_for_invoke(ctx.user["id"], "image.edit", "seedream-5.5")
    assert info.value.status_code == 422
    assert info.value.detail["code"] == "operation_not_supported"

    chat_names = {item["model"] for item in catalog.list_catalog(ctx.user["id"], "chat.complete")["items"]}
    assert "deepseek-chat" in chat_names

    # Adding image_edit makes the edit operation callable.
    ctx.channels.update(channel["id"], {"capabilities": ["image", "text", "image_edit"]})
    edited_names = {item["model"] for item in catalog.list_catalog(ctx.user["id"], "image.edit")["items"]}
    assert "seedream-5.5" in edited_names


def test_official_route_wins_over_openai_channel(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    # Deliberately give the OpenAI channel a *better* numeric priority than
    # the official channel (which is 10) to prove official-first is explicit.
    _add_openai_channel(ctx, models=["gpt-image-2"], priority=1)
    catalog = _catalog(ctx)
    decision = catalog.resolve_for_invoke(ctx.user["id"], "image.generate", "gpt-image-2")
    assert decision["protocol"] == "official"
    assert decision["channel_id"] == ctx.official["id"]


def test_missing_key_or_base_url_channels_are_not_callable(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    catalog = _catalog(ctx)
    _add_openai_channel(
        ctx, models=["seedream-no-key"], api_key=None, name="缺 key 渠道"
    )
    _add_openai_channel(
        ctx, models=["seedream-no-base"], base_url="", api_key="sk-local", name="缺地址渠道"
    )
    names = {item["model"] for item in catalog.list_catalog(ctx.user["id"], "image.generate")["items"]}
    assert "seedream-no-key" not in names
    assert "seedream-no-base" not in names
    for model in ("seedream-no-key", "seedream-no-base"):
        with pytest.raises(CreativeCatalogError) as info:
            catalog.resolve_for_invoke(ctx.user["id"], "image.generate", model)
        assert info.value.status_code == 409
        assert info.value.detail["code"] == "model_not_available"


def test_openai_image_generate_success_uses_channel_and_no_secret_leak(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    channel = _add_openai_channel(ctx)
    ctx.billing.adjust_balance(ctx.user["id"], 1000, note="test")
    client = _client(ctx)
    captured: list[object] = []

    def fake_urlopen(request, timeout=None):
        captured.append(request)
        return _FakeResponse(json.dumps({
            "created": 123,
            "data": [{"url": "https://cdn.example.test/seedream.png", "revised_prompt": "a cat"}],
            "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
        }).encode())

    monkeypatch.setattr(openai_compat.urllib.request, "urlopen", fake_urlopen)
    response = client.post(
        "/api/user/workshop/generate",
        json={"model": "seedream-5.5", "prompt": "一只在沙发上的猫", "n": 1, "size": "1024x1024", "quality": "auto"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"][0]["url"] == "https://cdn.example.test/seedream.png"
    assert "sk-test-secret" not in response.text
    request = captured[0]
    assert request.full_url == "https://api.klong.lat/v1/images/generations"
    assert request.get_header("Authorization") == "Bearer sk-test-secret"
    body = json.loads(request.data.decode())
    assert body["model"] == "seedream-5.5"
    assert body["prompt"] == "一只在沙发上的猫"
    assert body["size"] == "1024x1024"
    assert "base_url" not in body and "_call_id" not in body and "_trace_image_perf" not in body
    records = ctx.billing.billing_records(ctx.user["id"])
    assert len(records) == 1
    assert records[0]["model"] == "seedream-5.5"
    assert records[0]["unit"] == "image" and records[0]["amount_cents"] == 8
    assert ctx.billing.wallet(ctx.user["id"])["balance_cents"] == 992


_ONE_PIXEL_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9Z0YQAAAAASUVORK5CYII="
)


def test_openai_image_edit_multipart_and_b64_response(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    channel = _add_openai_channel(ctx)
    ctx.billing.adjust_balance(ctx.user["id"], 1000, note="test")
    client = _client(ctx)
    captured: list[object] = []
    b64 = base64.b64encode(_ONE_PIXEL_PNG).decode()

    def fake_urlopen(request, timeout=None):
        captured.append(request)
        return _FakeResponse(json.dumps({"data": [{"b64_json": b64}], "created": 1}).encode())

    monkeypatch.setattr(openai_compat.urllib.request, "urlopen", fake_urlopen)
    response = client.post(
        "/api/user/workshop/edit",
        data={"model": "seedream-5.5", "prompt": "把背景改成海边", "n": "1", "quality": "auto"},
        files={
            "images": ("pixel.png", _ONE_PIXEL_PNG, "image/png"),
            "mask": ("mask.png", _ONE_PIXEL_PNG, "image/png"),
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["data"][0]["url"].startswith("data:image/png;base64,")
    assert body["data"][0]["b64_json"] == b64
    assert "sk-test-secret" not in response.text

    request = captured[0]
    assert request.full_url == "https://api.klong.lat/v1/images/edits"
    assert request.get_header("Authorization") == "Bearer sk-test-secret"
    content_type = request.get_header("Content-type") or request.get_header("Content-Type")
    assert content_type.startswith("multipart/form-data; boundary=")
    raw = request.data
    assert b'name="model"' in raw and b"seedream-5.5" in raw
    assert b'name="prompt"' in raw
    assert b'name="image"; filename="pixel.png"' in raw
    assert b'name="mask"; filename="mask.png"' in raw
    assert content_type.split("boundary=", 1)[1].encode() in raw


def test_openai_chat_success_uses_channel(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    channel = _add_openai_channel(ctx)
    ctx.billing.adjust_balance(ctx.user["id"], 1000, note="test")
    client = _client(ctx)
    captured: list[object] = []

    def fake_urlopen(request, timeout=None):
        captured.append(request)
        return _FakeResponse(json.dumps({
            "choices": [{"message": {"role": "assistant", "content": '{"reply":"好的","prompt":"a cat"}'}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110},
        }).encode())

    monkeypatch.setattr(openai_compat.urllib.request, "urlopen", fake_urlopen)
    response = client.post(
        "/api/user/workshop/assistant",
        json={"model": "deepseek-chat", "message": "帮我画一只猫"},
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"reply": "好的", "prompt": "a cat", "model": "deepseek-chat"}
    request = captured[0]
    assert request.full_url == "https://api.klong.lat/v1/chat/completions"
    body = json.loads(request.data.decode())
    assert body["model"] == "deepseek-chat" and body["stream"] is False
    assert body["messages"][-1]["content"] == "帮我画一只猫"
    assert "base_url" not in body


def _make_handler(ctx, model: str = "seedream-5.5", operation: str = "image.generate"):
    decision = _catalog(ctx).resolve_for_invoke(ctx.user["id"], operation, model)
    return creative_invocation_service.handler_for(
        operation, protocol=decision["protocol"], channel_id=decision["channel_id"]
    )


def test_openai_upstream_errors_are_structured(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    _add_openai_channel(ctx)
    handler = _make_handler(ctx)

    def raise_http(code: int):
        def fake_urlopen(request, timeout=None):
            raise urllib.error.HTTPError(
                request.full_url, code, f"status {code}", {}, io.BytesIO(b'{"error":"upstream"}')
            )
        return fake_urlopen

    monkeypatch.setattr(openai_compat.urllib.request, "urlopen", raise_http(429))
    with pytest.raises(HTTPException) as info:
        handler({"model": "seedream-5.5", "prompt": "cat"})
    assert info.value.status_code == 503
    assert info.value.detail["code"] == "upstream_rate_limited"
    assert info.value.detail["upstream_status"] == 429
    assert "sk-test-secret" not in str(info.value.detail)

    monkeypatch.setattr(openai_compat.urllib.request, "urlopen", raise_http(401))
    with pytest.raises(HTTPException) as info:
        handler({"model": "seedream-5.5", "prompt": "cat"})
    assert info.value.status_code == 502
    assert info.value.detail["code"] == "upstream_auth_error"

    def timeout_urlopen(request, timeout=None):
        raise TimeoutError("timed out")

    monkeypatch.setattr(openai_compat.urllib.request, "urlopen", timeout_urlopen)
    with pytest.raises(HTTPException) as info:
        handler({"model": "seedream-5.5", "prompt": "cat"})
    assert info.value.status_code == 504
    assert info.value.detail["code"] == "upstream_timeout"

    def bad_json_urlopen(request, timeout=None):
        return _FakeResponse(b"<html>not json</html>")

    monkeypatch.setattr(openai_compat.urllib.request, "urlopen", bad_json_urlopen)
    with pytest.raises(HTTPException) as info:
        handler({"model": "seedream-5.5", "prompt": "cat"})
    assert info.value.status_code == 502
    assert info.value.detail["code"] == "upstream_error"


def test_openai_upstream_429_through_api_is_not_200_and_not_charged(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    _add_openai_channel(ctx)
    ctx.billing.adjust_balance(ctx.user["id"], 1000, note="test")
    client = _client(ctx)

    def fake_urlopen(request, timeout=None):
        raise urllib.error.HTTPError(
            request.full_url, 429, "Too Many Requests", {}, io.BytesIO(b"{}")
        )

    monkeypatch.setattr(openai_compat.urllib.request, "urlopen", fake_urlopen)
    response = client.post(
        "/api/user/workshop/generate",
        json={"model": "seedream-5.5", "prompt": "一只猫"},
    )
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "upstream_rate_limited"
    assert "sk-test-secret" not in response.text
    assert ctx.billing.billing_records(ctx.user["id"]) == []
    assert ctx.billing.wallet(ctx.user["id"])["balance_cents"] == 1000
