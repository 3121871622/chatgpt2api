"""P1 OpenAI-compatible creative channel adapter tests (2.8.21)."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import urllib.error
from email.message import Message
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import api.user_workshop as user_workshop_api
import services.creative_media_localizer as creative_media_localizer
import services.creative_adapters.openai_compat as openai_compat
import services.user_billing_service as billing_module
import services.user_portal_service as portal_module
from services.creative_catalog_service import CreativeCatalogError, CreativeCatalogService
from services.creative_invocation_service import creative_invocation_service
from services.image_storage_service import StoredImage
from services.model_channel_service import ModelChannelService
from services.model_profile_service import model_profile_service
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


@pytest.fixture
def local_media(tmp_path, monkeypatch):
    """Temp-dir fake image store: every localized asset lands under tmp_path."""
    saved: list[dict[str, object]] = []
    root = tmp_path / "images"

    def save(data: bytes, base_url: str | None = None) -> StoredImage:
        rel = f"2026/12/27/{len(saved) + 1:02d}.png"
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        url = f"{(base_url or 'https://free.example.test').rstrip('/')}/images/{rel}"
        saved.append({"rel": rel, "url": url, "data": data, "path": path})
        return StoredImage(rel=rel, url=url, storage="local", size=len(data))

    monkeypatch.setattr(
        creative_media_localizer,
        "image_storage_service",
        SimpleNamespace(save=save),
    )
    audit_file = tmp_path / "creative_media_audit.jsonl"
    monkeypatch.setattr(creative_media_localizer, "_MEDIA_AUDIT_FILE", audit_file)
    return SimpleNamespace(saved=saved, root=root, audit_file=audit_file)


class _MediaResponse:
    """Minimal http.client-like response for the localizer's mocked opener."""

    def __init__(
        self,
        body: bytes,
        *,
        content_type: str = "image/png",
        content_length: int | None = None,
    ) -> None:
        self._body = body
        self.status = 200
        self.headers = Message()
        self.headers["Content-Type"] = content_type
        if content_length is not None:
            self.headers["Content-Length"] = str(content_length)

    def read(self, n: int = -1) -> bytes:
        if n is None or n < 0:
            data, self._body = self._body, b""
            return data
        data, self._body = self._body[:n], self._body[n:]
        return data

    def close(self) -> None:
        pass


def _upstream_image_result(monkeypatch, payload: dict) -> None:
    def fake_urlopen(request, timeout=None):
        return _FakeResponse(json.dumps(payload).encode())

    monkeypatch.setattr(openai_compat.urllib.request, "urlopen", fake_urlopen)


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


def test_openai_image_generate_success_uses_channel_and_no_secret_leak(
    tmp_path, monkeypatch, local_media
):
    ctx = _setup(tmp_path, monkeypatch)
    channel = _add_openai_channel(ctx)
    ctx.billing.adjust_balance(ctx.user["id"], 1000, note="test")
    client = _client(ctx)
    captured: list[object] = []
    upstream_url = "https://cdn.example.test/seedream.png?se=2026&sig=TOP-SECRET-SIG"

    def fake_urlopen(request, timeout=None):
        captured.append(request)
        return _FakeResponse(json.dumps({
            "created": 123,
            "data": [{"url": upstream_url, "revised_prompt": "a cat"}],
            "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
        }).encode())

    monkeypatch.setattr(openai_compat.urllib.request, "urlopen", fake_urlopen)
    fetched: list[tuple[str, float, int]] = []

    def fake_fetch(url, *, timeout=60.0, max_bytes=0):
        fetched.append((str(url), timeout, max_bytes))
        return _ONE_PIXEL_PNG, "image/png"

    monkeypatch.setattr(creative_media_localizer, "fetch_remote_image", fake_fetch)
    response = client.post(
        "/api/user/workshop/generate",
        json={"model": "seedream-5.5", "prompt": "一只在沙发上的猫", "n": 1, "size": "1024x1024", "quality": "auto"},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    local_url = result["data"][0]["url"]
    assert "/images/" in local_url and local_url.startswith("http")
    assert local_url != upstream_url
    assert (result["data"][0]["width"], result["data"][0]["height"]) == (1, 1)
    assert "cdn.example.test" not in response.text
    assert "TOP-SECRET-SIG" not in response.text
    assert "_creative_media_audit" not in result
    assert "sk-test-secret" not in response.text
    assert fetched and fetched[0][0] == upstream_url
    assert fetched[0][2] == creative_media_localizer.MAX_MEDIA_BYTES
    assert local_media.saved and local_media.saved[0]["data"] == _ONE_PIXEL_PNG
    audit = json.loads(local_media.audit_file.read_text(encoding="utf-8").splitlines()[0])
    assert audit["upstream_host"] == "cdn.example.test"
    assert audit["upstream_url_sha256"] == hashlib.sha256(upstream_url.encode()).hexdigest()
    assert audit["call_id"]
    assert "TOP-SECRET-SIG" not in local_media.audit_file.read_text(encoding="utf-8")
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


def test_openai_image_edit_multipart_and_b64_response(tmp_path, monkeypatch, local_media):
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
    assert "/images/" in body["data"][0]["url"]
    assert not body["data"][0]["url"].startswith("data:")
    assert body["data"][0]["b64_json"] == b64
    assert "_creative_media_audit" not in body
    assert "sk-test-secret" not in response.text
    assert local_media.saved and local_media.saved[0]["data"] == _ONE_PIXEL_PNG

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


def test_catalog_resolve_for_invoke_returns_model_capabilities(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    _add_openai_channel(ctx)
    catalog = _catalog(ctx)

    decision = catalog.resolve_for_invoke(ctx.user["id"], "image.generate", "seedream-5.5")
    assert decision["capabilities"]["supports_mask"] is True

    model_profile_service.save_profile(
        "seedream-5.5", {"capabilities": {"supports_mask": False}}
    )
    decision = catalog.resolve_for_invoke(ctx.user["id"], "image.edit", "seedream-5.5")
    assert decision["capabilities"]["supports_mask"] is False


def test_openai_image_edit_mask_capability_rejects_without_upstream_or_billing(
    tmp_path, monkeypatch, local_media
):
    ctx = _setup(tmp_path, monkeypatch)
    _add_openai_channel(ctx)
    ctx.billing.adjust_balance(ctx.user["id"], 1000, note="mask capability test")
    client = _client(ctx)
    captured: list[object] = []
    b64 = base64.b64encode(_ONE_PIXEL_PNG).decode()

    def fake_urlopen(request, timeout=None):
        captured.append(request)
        return _FakeResponse(json.dumps({"data": [{"b64_json": b64}], "created": 1}).encode())

    monkeypatch.setattr(openai_compat.urllib.request, "urlopen", fake_urlopen)
    model_profile_service.save_profile(
        "seedream-5.5", {"capabilities": {"supports_mask": False}}
    )
    before_records = ctx.billing.billing_records(ctx.user["id"])
    before_balance = ctx.billing.wallet(ctx.user["id"])["balance_cents"]

    blocked = client.post(
        "/api/user/workshop/edit",
        data={"model": "seedream-5.5", "prompt": "把背景改成海边", "n": "1", "quality": "auto"},
        files={
            "images": ("pixel.png", _ONE_PIXEL_PNG, "image/png"),
            "mask": ("mask.png", _ONE_PIXEL_PNG, "image/png"),
        },
    )
    assert blocked.status_code == 400, blocked.text
    assert blocked.json()["detail"] == {
        "error": "当前模型不支持蒙版局部重绘，请更换模型",
        "code": "mask_not_supported",
    }
    assert captured == []
    assert local_media.saved == []
    assert ctx.billing.billing_records(ctx.user["id"]) == before_records
    assert ctx.billing.wallet(ctx.user["id"])["balance_cents"] == before_balance

    # Same model, no mask: the normal edit path still works and is billed once.
    allowed = client.post(
        "/api/user/workshop/edit",
        data={"model": "seedream-5.5", "prompt": "把背景改成海边", "n": "1", "quality": "auto"},
        files={"images": ("pixel.png", _ONE_PIXEL_PNG, "image/png")},
    )
    assert allowed.status_code == 200, allowed.text
    assert len(captured) == 1
    assert len(ctx.billing.billing_records(ctx.user["id"])) == len(before_records) + 1
    assert ctx.billing.wallet(ctx.user["id"])["balance_cents"] < before_balance


def test_openai_image_edit_mask_capability_missing_keeps_permissive_default(
    tmp_path, monkeypatch, local_media
):
    ctx = _setup(tmp_path, monkeypatch)
    _add_openai_channel(ctx)
    ctx.billing.adjust_balance(ctx.user["id"], 1000, note="mask missing capability test")
    client = _client(ctx)
    captured: list[object] = []
    b64 = base64.b64encode(_ONE_PIXEL_PNG).decode()

    def fake_urlopen(request, timeout=None):
        captured.append(request)
        return _FakeResponse(json.dumps({"data": [{"b64_json": b64}], "created": 1}).encode())

    monkeypatch.setattr(openai_compat.urllib.request, "urlopen", fake_urlopen)
    real_get_detail = model_profile_service.get_detail

    def get_detail_without_capabilities(model):
        detail = real_get_detail(model)
        detail.pop("capabilities", None)
        return detail

    monkeypatch.setattr(
        model_profile_service, "get_detail", get_detail_without_capabilities
    )
    # QA257: the catalog now resolves effective capabilities through the batch
    # map.  Return no metadata from there too so the portal gate exercises its
    # shared-helper fallback; missing capabilities must still stay permissive.
    monkeypatch.setattr(
        model_profile_service, "get_capabilities_map", lambda models: {}
    )
    response = client.post(
        "/api/user/workshop/edit",
        data={"model": "seedream-5.5", "prompt": "把背景改成海边", "n": "1", "quality": "auto"},
        files={
            "images": ("pixel.png", _ONE_PIXEL_PNG, "image/png"),
            "mask": ("mask.png", _ONE_PIXEL_PNG, "image/png"),
        },
    )
    assert response.status_code == 200, response.text
    assert len(captured) == 1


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


def test_openai_describe_image_uses_multimodal_chat_and_rejects_external_url(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    _add_openai_channel(ctx)
    ctx.billing.adjust_balance(ctx.user["id"], 1000, note="describe test")
    client = _client(ctx)
    captured: list[object] = []
    monkeypatch.setattr(user_workshop_api.image_storage_service, "get_bytes", lambda rel: _ONE_PIXEL_PNG)

    def fake_urlopen(request, timeout=None):
        captured.append(request)
        return _FakeResponse(json.dumps({
            "choices": [{"message": {"role": "assistant", "content": '{"reply":"已观察图片","prompt":"一只猫坐在窗边"}'}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110},
        }).encode())

    monkeypatch.setattr(openai_compat.urllib.request, "urlopen", fake_urlopen)
    response = client.post(
        "/api/user/workshop/describe",
        json={"model": "deepseek-chat", "image_url": "/images/2026/12/30/ref.png"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["prompt"] == "一只猫坐在窗边"
    body = json.loads(captured[0].data.decode())
    content = body["messages"][-1]["content"]
    assert isinstance(content, list)
    assert any(part.get("type") == "image_url" and part["image_url"]["url"].startswith("data:image/png;base64,") for part in content)

    bad = client.post(
        "/api/user/workshop/describe",
        json={"model": "deepseek-chat", "image_url": "https://evil.example.test/x.png"},
    )
    assert bad.status_code == 400
    assert "/images/" in bad.json()["detail"]["error"]


def test_describe_plain_text_model_response_returns_prompt_not_502(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    _add_openai_channel(ctx)
    ctx.billing.adjust_balance(ctx.user["id"], 1000, note="describe plain-text test")
    client = _client(ctx)
    monkeypatch.setattr(user_workshop_api.image_storage_service, "get_bytes", lambda rel: _ONE_PIXEL_PNG)

    def fake_urlopen(request, timeout=None):
        return _FakeResponse(json.dumps({
            "choices": [{"message": {"role": "assistant", "content": "一只橘猫躺在窗台上，阳光很好"}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110},
        }).encode())

    monkeypatch.setattr(openai_compat.urllib.request, "urlopen", fake_urlopen)
    response = client.post(
        "/api/user/workshop/describe",
        json={"model": "deepseek-chat", "image_url": "/images/2026/12/30/ref.png"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["prompt"] == "一只橘猫躺在窗台上，阳光很好"
    assert "JSON" in response.json()["reply"]


def test_describe_rejects_oversized_image_before_reading(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    _add_openai_channel(ctx)
    client = _client(ctx)
    monkeypatch.setattr(user_workshop_api.image_storage_service, "get_byte_size", lambda rel: 21 * 1024 * 1024)

    def should_not_read(rel):
        raise AssertionError("describe should not read a known oversized image")

    monkeypatch.setattr(user_workshop_api.image_storage_service, "get_bytes", should_not_read)
    response = client.post(
        "/api/user/workshop/describe",
        json={"model": "deepseek-chat", "image_url": "/images/2026/12/30/huge.png"},
    )
    assert response.status_code == 413
    assert "20MB" in response.json()["detail"]["error"]


def test_describe_rate_limit_does_not_apply_to_assistant(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    _add_openai_channel(ctx)
    ctx.billing.adjust_balance(ctx.user["id"], 1000, note="describe rate limit test")
    client = _client(ctx)
    monkeypatch.setenv("QINGMENG_WORKSHOP_DESCRIBE_RATE_LIMIT", "1")
    monkeypatch.setattr(user_workshop_api, "_describe_rate_calls", {})
    monkeypatch.setattr(user_workshop_api.image_storage_service, "get_byte_size", lambda rel: len(_ONE_PIXEL_PNG))
    monkeypatch.setattr(user_workshop_api.image_storage_service, "get_bytes", lambda rel: _ONE_PIXEL_PNG)

    def fake_urlopen(request, timeout=None):
        return _FakeResponse(json.dumps({
            "choices": [{"message": {"role": "assistant", "content": '{"reply":"已观察图片","prompt":"一只猫"}'}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110},
        }).encode())

    monkeypatch.setattr(openai_compat.urllib.request, "urlopen", fake_urlopen)
    first = client.post(
        "/api/user/workshop/describe",
        json={"model": "deepseek-chat", "image_url": "/images/2026/12/30/ref.png"},
    )
    assert first.status_code == 200, first.text
    assistant = client.post("/api/user/workshop/assistant", json={"model": "deepseek-chat", "message": "一只猫"})
    assert assistant.status_code == 200, assistant.text
    limited = client.post(
        "/api/user/workshop/describe",
        json={"model": "deepseek-chat", "image_url": "/images/2026/12/30/ref.png"},
    )
    assert limited.status_code == 429
    assert limited.json()["detail"]["code"] == "describe_rate_limited"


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


# --- third-party image localization (2.8.28) ------------------------------


def _localize_ctx(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    _add_openai_channel(ctx)
    ctx.billing.adjust_balance(ctx.user["id"], 1000, note="test")
    return ctx, _client(ctx)


def _assert_not_charged(ctx) -> None:
    assert ctx.billing.billing_records(ctx.user["id"]) == []
    assert ctx.billing.wallet(ctx.user["id"])["balance_cents"] == 1000


def test_openai_image_localization_blocks_ssrf_and_does_not_charge(
    tmp_path, monkeypatch, local_media
):
    ctx, client = _localize_ctx(tmp_path, monkeypatch)
    _upstream_image_result(
        monkeypatch, {"data": [{"url": "http://169.254.169.254/latest/meta-data"}]}
    )
    response = client.post(
        "/api/user/workshop/generate",
        json={"model": "seedream-5.5", "prompt": "一只猫"},
    )
    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "upstream_media_fetch_failed"
    assert "169.254.169.254" not in response.text
    assert local_media.saved == []
    _assert_not_charged(ctx)


def test_openai_image_localization_timeout_is_structured_and_not_charged(
    tmp_path, monkeypatch, local_media
):
    ctx, client = _localize_ctx(tmp_path, monkeypatch)
    _upstream_image_result(
        monkeypatch, {"data": [{"url": "https://93.184.216.34/slow.png"}]}
    )

    def timeout_open(request, *, timeout):
        raise TimeoutError("timed out")

    monkeypatch.setattr(creative_media_localizer, "_open_url", timeout_open)
    response = client.post(
        "/api/user/workshop/generate",
        json={"model": "seedream-5.5", "prompt": "一只猫"},
    )
    assert response.status_code == 504
    assert response.json()["detail"]["code"] == "upstream_media_timeout"
    assert local_media.saved == []
    _assert_not_charged(ctx)


def test_openai_image_localization_unreachable_is_structured_and_not_charged(
    tmp_path, monkeypatch, local_media
):
    ctx, client = _localize_ctx(tmp_path, monkeypatch)
    _upstream_image_result(
        monkeypatch, {"data": [{"url": "https://93.184.216.34/gone.png"}]}
    )

    def unreachable(request, *, timeout):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(creative_media_localizer, "_open_url", unreachable)
    response = client.post(
        "/api/user/workshop/generate",
        json={"model": "seedream-5.5", "prompt": "一只猫"},
    )
    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "upstream_media_fetch_failed"
    assert local_media.saved == []
    _assert_not_charged(ctx)


def test_openai_image_localization_bad_mime_is_structured_and_not_charged(
    tmp_path, monkeypatch, local_media
):
    ctx, client = _localize_ctx(tmp_path, monkeypatch)
    bad_uri = "data:image/png;base64," + base64.b64encode(b"<html>not an image</html>").decode()
    _upstream_image_result(monkeypatch, {"data": [{"url": bad_uri}]})
    response = client.post(
        "/api/user/workshop/generate",
        json={"model": "seedream-5.5", "prompt": "一只猫"},
    )
    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "upstream_media_unsupported_type"
    assert "data:image" not in response.text
    assert local_media.saved == []
    _assert_not_charged(ctx)


def test_openai_image_localization_too_large_is_structured_and_not_charged(
    tmp_path, monkeypatch, local_media
):
    ctx, client = _localize_ctx(tmp_path, monkeypatch)
    monkeypatch.setattr(creative_media_localizer, "MAX_MEDIA_BYTES", 20)
    b64 = base64.b64encode(_ONE_PIXEL_PNG).decode()
    _upstream_image_result(monkeypatch, {"data": [{"b64_json": b64}]})
    response = client.post(
        "/api/user/workshop/generate",
        json={"model": "seedream-5.5", "prompt": "一只猫"},
    )
    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "upstream_media_too_large"
    assert local_media.saved == []
    _assert_not_charged(ctx)


def test_openai_image_localization_multiple_images_return_local_urls_once(
    tmp_path, monkeypatch, local_media
):
    ctx, client = _localize_ctx(tmp_path, monkeypatch)
    urls = ["https://93.184.216.34/a.png", "https://93.184.216.34/b.png"]
    _upstream_image_result(monkeypatch, {"data": [{"url": url} for url in urls]})
    fetched: list[str] = []

    def fake_open(request, *, timeout):
        fetched.append(request.full_url)
        return _MediaResponse(
            _ONE_PIXEL_PNG,
            content_type="image/png",
            content_length=len(_ONE_PIXEL_PNG),
        )

    monkeypatch.setattr(creative_media_localizer, "_open_url", fake_open)
    response = client.post(
        "/api/user/workshop/generate",
        json={"model": "seedream-5.5", "prompt": "两只猫", "n": 2},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["data"]) == 2
    assert all("/images/" in item["url"] for item in body["data"])
    assert len({item["url"] for item in body["data"]}) == 2
    assert "93.184.216.34" not in response.text
    assert "_creative_media_audit" not in body
    assert fetched == urls
    assert len(local_media.saved) == 2
    records = ctx.billing.billing_records(ctx.user["id"])
    assert len(records) == 1
    assert records[0]["amount_cents"] == 16
    assert ctx.billing.wallet(ctx.user["id"])["balance_cents"] == 984


def test_openai_image_localization_one_bad_image_returns_error_and_saves_nothing(
    tmp_path, monkeypatch, local_media
):
    ctx, client = _localize_ctx(tmp_path, monkeypatch)
    urls = ["https://93.184.216.34/a.png", "https://93.184.216.34/b.png"]
    _upstream_image_result(monkeypatch, {"data": [{"url": url} for url in urls]})
    calls: list[str] = []

    def fake_open(request, *, timeout):
        calls.append(request.full_url)
        if len(calls) == 1:
            return _MediaResponse(_ONE_PIXEL_PNG, content_length=len(_ONE_PIXEL_PNG))
        raise urllib.error.URLError("boom")

    monkeypatch.setattr(creative_media_localizer, "_open_url", fake_open)
    response = client.post(
        "/api/user/workshop/generate",
        json={"model": "seedream-5.5", "prompt": "两只猫", "n": 2},
    )
    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "upstream_media_fetch_failed"
    assert calls == urls
    assert local_media.saved == []
    _assert_not_charged(ctx)
