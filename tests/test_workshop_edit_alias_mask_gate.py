"""QA256: the portal mask gate must follow plan-prefixed codex aliases."""
from __future__ import annotations

import base64
import json

import services.creative_adapters.openai_compat as openai_compat
from services.model_profile_service import model_profile_service
from tests.test_creative_openai_compat import (
    _ONE_PIXEL_PNG,
    _FakeResponse,
    _add_openai_channel,
    _client,
    _setup,
)


def test_portal_plan_prefixed_alias_mask_gate(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    _add_openai_channel(ctx, models=["plus-codex-gpt-image-2"])
    ctx.billing.adjust_balance(ctx.user["id"], 1000, note="alias gate test")
    model_profile_service.save_profile(
        "codex-gpt-image-2", {"capabilities": {"supports_mask": False}}
    )
    client = _client(ctx)
    captured: list[object] = []
    b64 = base64.b64encode(_ONE_PIXEL_PNG).decode()

    def fake_urlopen(request, timeout=None):
        captured.append(request)
        return _FakeResponse(json.dumps({"data": [{"b64_json": b64}], "created": 1}).encode())

    monkeypatch.setattr(openai_compat.urllib.request, "urlopen", fake_urlopen)
    before_records = ctx.billing.billing_records(ctx.user["id"])
    before_balance = ctx.billing.wallet(ctx.user["id"])["balance_cents"]
    response = client.post(
        "/api/user/workshop/edit",
        data={
            "model": "plus-codex-gpt-image-2",
            "prompt": "把背景改成海边",
            "n": "1",
            "quality": "auto",
        },
        files={
            "images": ("pixel.png", _ONE_PIXEL_PNG, "image/png"),
            "mask": ("mask.png", _ONE_PIXEL_PNG, "image/png"),
        },
    )
    assert response.status_code == 400, response.text
    assert response.json()["detail"]["code"] == "mask_not_supported"
    assert captured == []
    assert ctx.billing.billing_records(ctx.user["id"]) == before_records
    assert ctx.billing.wallet(ctx.user["id"])["balance_cents"] == before_balance

    # The alias with no mask still follows the normal edit path.
    allowed = client.post(
        "/api/user/workshop/edit",
        data={
            "model": "plus-codex-gpt-image-2",
            "prompt": "把背景改成海边",
            "n": "1",
            "quality": "auto",
        },
        files={"images": ("pixel.png", _ONE_PIXEL_PNG, "image/png")},
    )
    assert allowed.status_code == 200, allowed.text
    assert len(captured) == 1
