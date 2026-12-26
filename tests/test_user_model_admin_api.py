"""Admin API smoke for model profiles, promotions and channels (1.9.93)."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.support as support_api
import api.user_model_admin as admin_api
import services.user_portal_service as portal_module
import services.model_channel_service as channel_module
from services.user_portal_service import UserPortalService


def _client(tmp_path, monkeypatch):
    service = UserPortalService(
        data_dir=tmp_path,
        database_url=f"sqlite:///{(tmp_path / 'model-api.db').as_posix()}",
        password_iterations=10_000,
    )
    monkeypatch.setattr(portal_module, "user_portal_service", service)
    monkeypatch.setattr(
        support_api,
        "require_admin",
        lambda _authorization: {"id": "admin", "name": "管理员", "role": "admin"},
    )
    app = FastAPI()
    app.include_router(admin_api.create_router())
    return TestClient(app)


def test_model_profile_promotion_and_channel_admin_api(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)

    profile = client.get("/api/admin/model-profiles/gpt-6")
    assert profile.status_code == 200, profile.text
    assert profile.json()["has_profile"] is False
    saved = client.put(
        "/api/admin/model-profiles/gpt-6",
        json={
            "display_name": "活动 GPT-6", "vendor": "OpenAI",
            "tags": ["对话", "测试"], "endpoint_types": ["openai-chat"],
            "request_example": "curl https://free.317ak.cc/v1/chat/completions",
            "request_example_endpoint": "/v1/chat/completions",
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["display_name"] == "活动 GPT-6"
    assert client.delete("/api/admin/model-profiles/gpt-6").status_code == 200

    promotion = client.post(
        "/api/admin/promotions",
        json={
            "name": "模型限免", "scope_type": "model", "model": "gpt-6",
            "enabled": True, "starts_at": "", "ends_at": "",
        },
    )
    assert promotion.status_code == 200, promotion.text
    assert promotion.json()["active"] is True
    listed = client.get("/api/admin/promotions")
    assert listed.status_code == 200 and listed.json()["items"][0]["name"] == "模型限免"
    assert client.delete(f"/api/admin/promotions/{promotion.json()['id']}").status_code == 200

    channel = client.post(
        "/api/admin/channels",
        json={
            "name": "主绘图渠道", "protocol": "openai",
            "capabilities": ["image", "text"], "base_url": "https://api.example.test/v1",
            "api_key": "sk-secret", "models": ["gpt-image-2"], "priority": 10,
            "weight": 5, "concurrency_limit": 0, "timeout_seconds": 120, "enabled": True,
        },
    )
    assert channel.status_code == 200, channel.text
    data = channel.json()
    assert data["api_key_configured"] is True and "sk-secret" not in str(data)
    assert data["groups"] == ["default"]
    updated = client.put(f"/api/admin/channels/{data['id']}", json={"groups": ["default", "vip"]})
    assert updated.status_code == 200, updated.text
    assert updated.json()["groups"] == ["default", "vip"]
    listed = client.get("/api/admin/channels")
    assert listed.status_code == 200 and listed.json()["items"][0]["models"] == ["gpt-image-2"]
    assert client.delete(f"/api/admin/channels/{data['id']}").status_code == 200


def test_fetch_channel_models_endpoint(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, _limit=0):
            return b'{"data":[{"id":"gpt-6"},{"id":"image-1"}]}'

    monkeypatch.setattr(channel_module.urllib.request, "urlopen", lambda *_args, **_kwargs: FakeResponse())
    response = client.post(
        "/api/admin/channels/fetch-models",
        json={"protocol": "openai", "base_url": "https://api.example.test/v1", "api_key": "sk-x"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["models"] == ["gpt-6", "image-1"]
    assert response.json()["count"] == 2
