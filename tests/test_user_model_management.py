"""Model profiles, free promotions, channels and monitor data (1.9.93)."""
from __future__ import annotations

import pytest

import services.user_portal_service as portal_module
import services.model_channel_service as channel_module
from services.model_channel_service import ChannelError, ModelChannelService
from services.model_profile_service import ModelProfileError, ModelProfileService
from services.model_promotion_service import ModelPromotionError, ModelPromotionService
from services.user_billing_service import (
    InsufficientBalanceError,
    UserBillingService,
)
from services.user_portal_service import UserPortalService


def _setup(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'model-mgmt.db').as_posix()}"
    portal = UserPortalService(data_dir=tmp_path, database_url=url, password_iterations=10_000)
    billing = UserBillingService(url)
    monkeypatch.setattr(portal_module, "user_portal_service", portal)
    return portal, billing


def test_model_profile_override_and_reset(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    service = ModelProfileService()
    base = service.get_detail("gpt-6")
    assert base["has_profile"] is False
    assert base["display_name"]
    assert base["model"] == "gpt-6"
    assert "messages" in base["request_parameters"]
    assert "/v1/chat/completions" in base["request_example"]

    saved = service.save_profile("gpt-6", {
        "display_name": "我的 GPT-6",
        "vendor": "自定义厂商",
        "description": "说明",
        "tags": "对话, 旗舰",
        "endpoint_types": ["openai-chat"],
        "context_length": "300K",
        "kind": "chat",
        "request_example": "curl https://example.test/v1/chat/completions",
        "request_example_endpoint": "/v1/chat/completions",
        "request_parameters": "- messages：消息数组（必填）\n- temperature：采样温度",
        "sort_order": -5,
    })
    assert saved["has_profile"] is True
    assert saved["display_name"] == "我的 GPT-6"
    assert saved["tags"] == ["对话", "旗舰"]
    assert saved["request_example"].startswith("curl")
    assert "temperature" in saved["request_parameters"]
    assert service.get_detail("gpt-6")["sort_order"] == -5

    with pytest.raises(ModelProfileError):
        service.save_profile("gpt-6", {"kind": "nonsense"})

    assert service.delete_profile("gpt-6")["deleted"] is True
    after = service.get_detail("gpt-6")
    assert after["has_profile"] is False
    assert after["display_name"] != "我的 GPT-6"


def test_promotion_makes_model_free_and_preflight_allows_zero_wallet(tmp_path, monkeypatch):
    portal, billing = _setup(tmp_path, monkeypatch)
    group = billing.create_group(code="promo-group", name="活动分组", multiplier_bp=20000)
    user, pending = portal.register_user("promo@example.test", "secret-123")
    assert not pending
    token_model = next(row["model"] for row in billing.seed_defaults()["items"] if row["unit"] == "token")
    identity = {
        "id": "key-promo", "name": "promo", "role": "user",
        "owner_user_id": user["id"], "model_limits": [],
    }

    # Zero balance would normally block the call.
    with pytest.raises(InsufficientBalanceError):
        billing.preflight_call(identity, token_model)

    promotions = ModelPromotionService()
    created = promotions.create({
        "name": "元旦免费", "scope_type": "model", "model": token_model,
        "enabled": True, "starts_at": "", "ends_at": "",
    })
    assert created["active"] is True
    item = next(row for row in billing.pricing_for_user(user["id"]) if row["model"] == token_model)
    assert item["free_active"] is True
    assert item["promotion_name"] == "元旦免费"
    assert item["effective_price_cents"] == 0
    assert item["original_effective_price_cents"] == 20

    billing.preflight_call(identity, token_model)
    record = billing.charge_call(
        identity=identity, call_id="promo-free-call", endpoint="/v1/chat/completions",
        model=token_model, status="success", detail={},
        result={"usage": {"total_tokens": 1_000_000}},
    )
    assert record is not None
    assert record["status"] == "free"
    assert record["amount_cents"] == 0
    assert billing.wallet(user["id"])["balance_cents"] == 0
    assert billing.monitor_data(user["id"])["calls_30d"] == 1
    assert billing.billing_records(user["id"])[0]["status"] == "free"
    assert billing.ledger(user["id"]) == []

    # A group-scoped promotion covers every model visible to that group.
    other_model = next(row["model"] for row in billing.pricing_for_user(user["id"]) if row["model"] != token_model)
    group_promo = promotions.create({
        "name": "整组活动", "scope_type": "group", "group_id": group["id"],
        "enabled": True, "starts_at": "", "ends_at": "",
    })
    assert group_promo["active"] is True
    items = billing.pricing_for_user(user["id"])
    assert all(row["free_active"] for row in items)
    with pytest.raises(ModelPromotionError):
        promotions.create({"name": "缺模型", "scope_type": "model", "model": ""})

    assert promotions.update(group_promo["id"], {"enabled": False})["active"] is False
    item = next(row for row in billing.pricing_for_user(user["id"]) if row["model"] == other_model)
    assert item["free_active"] is False
    promotions.delete(group_promo["id"])


def test_disabled_model_blocks_preflight_and_channel_crud(tmp_path, monkeypatch):
    portal, billing = _setup(tmp_path, monkeypatch)
    user, _pending = portal.register_user("channel@example.test", "secret-123")
    token_model = next(row["model"] for row in billing.seed_defaults()["items"] if row["unit"] == "token")
    identity = {
        "id": "key-channel", "name": "channel", "role": "user",
        "owner_user_id": user["id"], "model_limits": [],
    }
    billing.adjust_balance(user["id"], 1000, note="seed")
    token_price = next(row for row in billing.list_prices() if row["model"] == token_model)
    billing.upsert_price(token_model, unit=token_price["unit"], price_cents=10, enabled=False)
    with pytest.raises(Exception, match="模型已下架"):
        billing.preflight_call(identity, token_model)

    channels = ModelChannelService()
    created = channels.create({
        "name": "OpenAI 主渠道", "protocol": "openai", "capabilities": ["text", "image"],
        "base_url": "https://api.example.test/v1", "api_key": "sk-channel-secret",
        "models": [token_model, "gpt-image-2"], "priority": 10, "weight": 5,
        "concurrency_limit": 0, "timeout_seconds": 120, "enabled": True,
    })
    assert created["api_key_configured"] is True
    assert created["groups"] == ["default"]
    assert created["api_key_preview"] != "sk-channel-secret"
    assert "sk-channel-secret" not in str(channels.list_channels())
    assert channels.enabled_model_counts()[token_model] == 1
    updated = channels.update(created["id"], {"weight": 7, "groups": ["default", "vip"]})
    assert updated["weight"] == 7 and updated["api_key_configured"] is True
    assert updated["groups"] == ["default", "vip"]
    assert channels.get_channel(created["id"])["groups"] == ["default", "vip"]
    assert channels.enabled_model_counts("default")[token_model] == 1
    assert channels.enabled_model_counts("vip")[token_model] == 1
    channels.update(created["id"], {"groups": ["vip"]})
    assert channels.enabled_model_counts("vip")[token_model] == 1
    assert channels.enabled_model_counts("default").get(token_model, 0) == 0
    assert channels.update(created["id"], {"api_key": "sk-new-secret"})["api_key_configured"] is True
    with pytest.raises(ChannelError):
        channels.create({"name": "bad", "protocol": "unknown", "capabilities": ["text"]})
    assert channels.delete(created["id"])["deleted"] is True
    assert channels.list_channels() == []


def test_group_price_preview_and_monitor_data(tmp_path, monkeypatch):
    portal, billing = _setup(tmp_path, monkeypatch)
    group = billing.create_group(code="preview-group", name="预览分组", multiplier_bp=15000)
    user, _pending = portal.register_user("monitor@example.test", "secret-123")
    billing.seed_defaults()
    token_model = next(row["model"] for row in billing.list_prices() if row["unit"] == "token")
    billing.adjust_balance(user["id"], 1000, note="seed")
    record = billing.charge_call(
        identity={"id": "k-mon", "name": "mon", "role": "user", "owner_user_id": user["id"]},
        call_id="monitor-call-1", endpoint="/v1/chat/completions", model=token_model,
        status="success", detail={}, result={"usage": {"total_tokens": 1_000_000}},
    )
    assert record is not None
    preview = next(row for row in billing.pricing_for_group(group["id"]) if row["model"] == token_model)
    assert preview["group_multiplier_bp"] == 15000
    assert preview["user_multiplier_bp"] == 0
    billing.select_user_group(user["id"], group["id"])
    assert billing.summary(user["id"])["group"]["id"] == group["id"]
    monitor = billing.monitor_data(user["id"])
    assert monitor["calls_30d"] == 1
    assert monitor["spent_cents_30d"] == record["amount_cents"]
    assert len(monitor["daily"]) == 14
    assert monitor["by_model"][0]["model"] == token_model
    assert monitor["recent"][0]["call_id"] == "monitor-call-1"


def test_official_channel_absorbs_local_models_once(tmp_path, monkeypatch):
    _portal, billing = _setup(tmp_path, monkeypatch)
    billing.seed_defaults()
    channels = ModelChannelService()
    official = channels.ensure_official_channel()
    assert official is not None
    assert official["protocol"] == "official"
    assert "gpt-6" in official["models"] and "gpt-image-2" in official["models"]
    assert "default" in official["groups"]
    assert channels.ensure_official_channel()["id"] == official["id"]
    assert sum(1 for c in channels.list_channels() if c["protocol"] == "official") == 1


def test_channel_fetch_models_uses_upstream_endpoint_and_stored_key(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    calls = []

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, _limit=0):
            return b'{"data":[{"id":"gpt-6"},{"id":"gpt-image-2"}]}'

    def fake_urlopen(request, timeout=0):
        calls.append(request)
        return FakeResponse()

    monkeypatch.setattr(channel_module.urllib.request, "urlopen", fake_urlopen)
    service = ModelChannelService()
    got = service.fetch_models({
        "protocol": "openai", "base_url": "https://api.example.test/v1",
        "api_key": "sk-test",
    })
    assert got["models"] == ["gpt-6", "gpt-image-2"]
    assert calls[-1].full_url == "https://api.example.test/v1/models"
    assert calls[-1].get_header("Authorization") == "Bearer sk-test"

    created = service.create({
        "name": "fetch key", "protocol": "openai", "capabilities": ["text"],
        "base_url": "https://api.example.test/v1", "api_key": "sk-existing",
        "models": [], "enabled": True,
    })
    service.fetch_models({
        "protocol": "openai", "base_url": "https://api.example.test/v1",
        "channel_id": created["id"],
    })
    assert calls[-1].get_header("Authorization") == "Bearer sk-existing"

    service.fetch_models({
        "protocol": "gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "api_key": "g-key",
    })
    assert calls[-1].full_url == "https://generativelanguage.googleapis.com/v1beta/models"
    assert "g-key" in str(calls[-1].header_items())


def test_channel_fetch_models_uses_v1_from_bare_openai_host(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    calls = []

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, _limit=0):
            return b'{"data":[{"id":"gpt-6"},{"id":"gpt-image-2"}]}'

    def fake_urlopen(request, timeout=0):
        calls.append(request)
        return FakeResponse()

    monkeypatch.setattr(channel_module.urllib.request, "urlopen", fake_urlopen)
    got = ModelChannelService().fetch_models({
        "protocol": "openai", "base_url": "https://api.example.test", "api_key": "sk-test",
    })
    assert got["models"] == ["gpt-6", "gpt-image-2"]
    assert got["source"] == "openai"
    assert calls[0].full_url == "https://api.example.test/v1/models"


def test_channel_fetch_models_gemini_v1_root_and_newapi_pricing_fallback(tmp_path, monkeypatch):
    import urllib.error

    _setup(tmp_path, monkeypatch)
    calls = []

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, _limit=0):
            return b'{"success":true,"data":[{"model_name":"gemini-2.5-flash-image"},{"model_name":"gpt-image-2"}]}'

    def fake_urlopen(request, timeout=0):
        calls.append(request)
        if request.full_url.endswith("/api/pricing"):
            return FakeResponse()
        raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, None)

    monkeypatch.setattr(channel_module.urllib.request, "urlopen", fake_urlopen)
    got = ModelChannelService().fetch_models({
        "protocol": "gemini", "base_url": "https://api.klong.test/v1", "api_key": "sk-bad",
    })
    urls = [request.full_url for request in calls]
    assert urls[0] == "https://api.klong.test/v1beta/models"
    assert "https://api.klong.test/api/pricing" in urls
    assert got["models"] == ["gemini-2.5-flash-image", "gpt-image-2"]
    assert got["source"] == "newapi"
    assert "401" in got.get("warning", "")


def test_channel_fetch_models_newapi_includes_vendor_details(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, _limit=0):
            return (
                b'{"success":true,"data":['
                b'{"model_name":"gemini-4-neon","vendor_id":3},'
                b'{"model_name":"gpt-6","vendor_id":1},'
                b'{"model_name":"mystery-x","vendor_id":99},'
                b'{"model_name":"plain"}],'
                b'"vendors":[{"id":3,"name":"Google","icon":"Gemini.Color"},'
                b'{"id":1,"name":"OpenAI","icon":"OpenAI"}]}'
            )

    monkeypatch.setattr(
        channel_module.urllib.request, "urlopen", lambda *_args, **_kwargs: FakeResponse()
    )
    got = ModelChannelService().fetch_models({
        "protocol": "openai", "base_url": "https://api.klong.test", "mode": "newapi",
    })
    assert got["source"] == "newapi"
    assert got["models"] == ["gemini-4-neon", "gpt-6", "mystery-x", "plain"]
    assert [(item["name"], item["vendor"]) for item in got["model_details"]] == [
        ("gemini-4-neon", "Google"),
        ("gpt-6", "OpenAI"),
        ("mystery-x", "未标注"),
        ("plain", "未标注"),
    ]


def test_channel_fetch_models_infers_vendor_from_model_name(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, _limit=0):
            return (
                b'{"data":[{"id":"gpt-6"},{"id":"claude-sonnet"},'
                b'{"id":"deepseek-chat"},{"id":"qwen-max"},'
                b'{"id":"seedream-5"},{"id":"gemini-4-neon"}]}'
            )

    monkeypatch.setattr(
        channel_module.urllib.request, "urlopen", lambda *_args, **_kwargs: FakeResponse()
    )
    got = ModelChannelService().fetch_models({
        "protocol": "openai", "base_url": "https://api.example.test",
    })
    assert [(item["name"], item["vendor"]) for item in got["model_details"]] == [
        ("gpt-6", "OpenAI"),
        ("claude-sonnet", "Anthropic"),
        ("deepseek-chat", "DeepSeek"),
        ("qwen-max", "阿里巴巴"),
        ("seedream-5", "字节跳动"),
        ("gemini-4-neon", "Google"),
    ]


def test_seed_defaults_includes_channel_bound_models(tmp_path, monkeypatch):
    _, billing = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(
        channel_module.model_channel_service,
        "list_channels",
        lambda: [
            {"models": ["channel-image-x", "channel-chat-x"], "capabilities": ["image", "text"]},
        ],
    )
    billing.seed_defaults()
    rows = {row["model"]: row for row in billing.list_prices()}
    assert "channel-image-x" in rows and rows["channel-image-x"]["unit"] == "image"
    assert "channel-chat-x" in rows and rows["channel-chat-x"]["unit"] == "token"
    assert rows["channel-image-x"]["price_cents"] == 10
