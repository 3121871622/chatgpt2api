"""OpenAI-compatible /v1/images/edits: model supports_mask capability gate.

Same contract as the portal and legacy image-task edit routes: a request with a
mask is rejected before LoggedCall / filter / quota / upstream when the model
profile explicitly says supports_mask=False.  Missing capability metadata stays
permissive.  These tests drive the real route with a recording LoggedCall and
temp-SQLite model profiles (no network).
"""

from __future__ import annotations

import base64
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.ai as ai_api
import services.user_portal_service as portal_module
from services.model_profile_service import model_profile_service
from services.user_portal_service import UserPortalService

_ONE_PIXEL_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9Z0YQAAAAASUVORK5CYII="
)
_MASKED_MODEL = "gpt-image-2"


@pytest.fixture
def env(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'v1-image-edit-mask.db').as_posix()}"
    portal = UserPortalService(data_dir=tmp_path, database_url=url, password_iterations=10_000)
    monkeypatch.setattr(portal_module, "user_portal_service", portal)

    identity = {
        "id": "key-1",
        "name": "v1-key",
        "role": "user",
        "owner_user_id": "user-1",
    }
    monkeypatch.setattr(ai_api, "require_identity", lambda authorization: identity)

    events = {
        "logged_call": 0,
        "filter": 0,
        "read": 0,
        "quota": 0,
        "run": 0,
        "runs": [],
    }

    class _RecordingLoggedCall:
        def __init__(self, identity, endpoint, model, summary, **kwargs) -> None:
            events["logged_call"] += 1
            self.identity = identity
            self.endpoint = endpoint
            self.model = model
            self.summary = summary
            self.trace_metadata: dict[str, object] = {}
            self.call_id = "call-test"

        def attach_trace_metadata(self, payload) -> None:
            self.trace_metadata = dict(payload)

        async def run(self, handler, payload):
            events["run"] += 1
            events["runs"].append({"handler": handler, "payload": payload})
            return {
                "created": 1,
                "data": [{"b64_json": base64.b64encode(_ONE_PIXEL_PNG).decode()}],
            }

    async def fake_filter_or_log(call, text) -> None:
        events["filter"] += 1

    async def fake_read_image_sources(sources):
        events["read"] += 1
        return [(b"img", "img.png", "image/png") for _ in sources]

    def fake_reserve_image_quota(identity, count, **kwargs):
        events["quota"] += 1
        return "", 0

    monkeypatch.setattr(ai_api, "LoggedCall", _RecordingLoggedCall)
    monkeypatch.setattr(ai_api, "attach_trace_headers", lambda call, request: None)
    monkeypatch.setattr(ai_api, "filter_or_log", fake_filter_or_log)
    monkeypatch.setattr(ai_api, "read_image_sources", fake_read_image_sources)
    monkeypatch.setattr(ai_api, "_reserve_image_quota", fake_reserve_image_quota)

    app = FastAPI()
    app.include_router(ai_api.create_router())
    return SimpleNamespace(
        client=TestClient(app),
        events=events,
        identity=identity,
        monkeypatch=monkeypatch,
    )


def _post_edit(env, *, model: str = _MASKED_MODEL, with_mask: bool = True):
    data = {"model": model, "prompt": "把背景改成海边", "n": "1", "quality": "auto"}
    files = {"images": ("pixel.png", _ONE_PIXEL_PNG, "image/png")}
    if with_mask:
        files["mask"] = ("mask.png", _ONE_PIXEL_PNG, "image/png")
    return env.client.post(
        "/v1/images/edits",
        data=data,
        files=files,
        headers={"Authorization": "Bearer v1-test-key"},
    )


def test_v1_edit_mask_capability_false_rejects_mask_before_side_effects(env):
    model_profile_service.save_profile(
        _MASKED_MODEL, {"capabilities": {"supports_mask": False}}
    )

    response = _post_edit(env, with_mask=True)

    assert response.status_code == 400, response.text
    assert response.json()["detail"] == {
        "error": "当前模型不支持蒙版局部重绘，请更换模型",
        "code": "mask_not_supported",
    }
    assert env.events["logged_call"] == 0
    assert env.events["filter"] == 0
    assert env.events["read"] == 0
    assert env.events["quota"] == 0
    assert env.events["run"] == 0
    assert env.events["runs"] == []


@pytest.mark.parametrize("variant", ["GPT-IMAGE-2", "Gpt-Image-2", "  GPT-IMAGE-2  "])
def test_v1_edit_mask_capability_gate_is_case_insensitive(env, variant):
    model_profile_service.save_profile(
        _MASKED_MODEL, {"capabilities": {"supports_mask": False}}
    )

    response = _post_edit(env, model=variant, with_mask=True)

    assert response.status_code == 400, response.text
    assert response.json()["detail"]["code"] == "mask_not_supported"
    assert env.events["logged_call"] == 0
    assert env.events["run"] == 0
    assert env.events["runs"] == []


def test_v1_edit_mask_capability_false_still_allows_no_mask(env):
    model_profile_service.save_profile(
        _MASKED_MODEL, {"capabilities": {"supports_mask": False}}
    )

    response = _post_edit(env, with_mask=False)

    assert response.status_code == 200, response.text
    assert env.events["logged_call"] == 1
    assert env.events["filter"] == 1
    assert env.events["read"] == 1
    assert env.events["quota"] == 1
    assert env.events["run"] == 1
    payload = env.events["runs"][0]["payload"]
    assert payload["model"] == _MASKED_MODEL
    assert "mask" not in payload
    assert payload["images"] == [(b"img", "img.png", "image/png")]


def test_v1_edit_default_capability_allows_mask(env):
    # No profile override: get_detail returns the default supports_mask=True,
    # matching the frontend normalizeModelCapabilities default.
    assert model_profile_service.get_detail(_MASKED_MODEL)["capabilities"]["supports_mask"] is True

    response = _post_edit(env, with_mask=True)

    assert response.status_code == 200, response.text
    assert env.events["run"] == 1
    payload = env.events["runs"][0]["payload"]
    assert payload["mask"] == [(b"img", "img.png", "image/png")]


def test_v1_edit_plan_prefixed_codex_model_uses_base_capability(env):
    model_profile_service.save_profile(
        "codex-gpt-image-2", {"capabilities": {"supports_mask": False}}
    )

    response = _post_edit(env, model="PLUS-CODEX-GPT-IMAGE-2", with_mask=True)

    assert response.status_code == 400, response.text
    assert response.json()["detail"]["code"] == "mask_not_supported"
    assert env.events["logged_call"] == 0
    assert env.events["run"] == 0


@pytest.mark.parametrize("missing", ["capabilities", "supports_mask"])
def test_v1_edit_missing_capability_keeps_permissive_default(env, missing):
    missing_capabilities = None if missing == "capabilities" else {"supports_mask": None}
    env.monkeypatch.setattr(
        model_profile_service,
        "get_capabilities_case_insensitive",
        lambda model: missing_capabilities,
    )
    response = _post_edit(env, with_mask=True)

    assert response.status_code == 200, response.text
    assert env.events["run"] == 1
    assert env.events["runs"][0]["payload"]["mask"] == [(b"img", "img.png", "image/png")]


def test_v1_edit_json_mask_uses_the_same_capability_gate(env):
    model_profile_service.save_profile(
        _MASKED_MODEL, {"capabilities": {"supports_mask": False}}
    )
    data_url = "data:image/png;base64," + base64.b64encode(_ONE_PIXEL_PNG).decode()
    response = env.client.post(
        "/v1/images/edits",
        json={
            "model": _MASKED_MODEL,
            "prompt": "把背景改成海边",
            "images": [data_url],
            "mask": data_url,
        },
        headers={"Authorization": "Bearer v1-test-key"},
    )

    assert response.status_code == 400, response.text
    assert response.json()["detail"]["code"] == "mask_not_supported"
    assert env.events["logged_call"] == 0
    assert env.events["run"] == 0


def test_capability_lookup_is_case_insensitive_for_mixed_case_canonical_key(env):
    assert (
        model_profile_service.get_capabilities_case_insensitive("Gpt-Image-Mixed")[
            "supports_mask"
        ]
        is True
    )
    model_profile_service.save_profile(
        "Gpt-Image-Mixed", {"capabilities": {"supports_mask": False}}
    )
    for spelling in ("gpt-image-mixed", "GPT-IMAGE-MIXED", "  Gpt-Image-Mixed  "):
        assert (
            model_profile_service.get_capabilities_case_insensitive(spelling)[
                "supports_mask"
            ]
            is False
        )


def test_capability_lookup_any_case_variant_false_wins(env):
    model_profile_service.save_profile(
        "Dup-Image-Model", {"capabilities": {"supports_mask": False}}
    )
    model_profile_service.save_profile(
        "dup-image-model", {"capabilities": {"supports_mask": True}}
    )

    assert (
        model_profile_service.get_capabilities_case_insensitive("DUP-IMAGE-MODEL")[
            "supports_mask"
        ]
        is False
    )


@pytest.mark.parametrize("role", ["user", "admin"])
@pytest.mark.parametrize("model", [_MASKED_MODEL, "auto"])
def test_v1_edit_mask_gate_applies_to_auto_and_all_key_roles(env, role, model):
    model_profile_service.save_profile(
        _MASKED_MODEL, {"capabilities": {"supports_mask": False}}
    )
    env.monkeypatch.setattr(
        ai_api,
        "require_identity",
        lambda authorization: {
            "id": "key-1",
            "name": "v1-key",
            "role": role,
            **({"owner_user_id": "user-1"} if role == "user" else {}),
        },
    )

    blocked = _post_edit(env, model=model, with_mask=True)
    assert blocked.status_code == 400, blocked.text
    assert blocked.json()["detail"]["code"] == "mask_not_supported"
    assert env.events["run"] == 0


def test_v1_edit_alias_mask_lookup_runs_once_per_request(env):
    # QA257 P2-4: raw + plan-prefixed base candidates resolve in one lookup
    # instead of one get_capabilities_case_insensitive call per candidate.
    model_profile_service.save_profile(
        "codex-gpt-image-2", {"capabilities": {"supports_mask": False}}
    )
    calls: list[str] = []
    real_single = model_profile_service.get_capabilities_case_insensitive

    def spy_single(model):
        calls.append(str(model))
        return real_single(model)

    env.monkeypatch.setattr(
        model_profile_service, "get_capabilities_case_insensitive", spy_single
    )
    response = _post_edit(env, model="PLUS-CODEX-GPT-IMAGE-2", with_mask=True)

    assert response.status_code == 400, response.text
    assert response.json()["detail"]["code"] == "mask_not_supported"
    assert calls == ["PLUS-CODEX-GPT-IMAGE-2"]
    assert env.events["logged_call"] == 0
    assert env.events["filter"] == 0
    assert env.events["read"] == 0
    assert env.events["quota"] == 0
    assert env.events["run"] == 0
