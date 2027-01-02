"""Legacy /api/image-tasks/edits must enforce model supports_mask capability.

The portal route /api/user/workshop/edit guards masked edits in its backend.
This file covers the old API-key entry point, which shares the same multipart
parser but is identity-agnostic (admin / user API keys, no portal dependency).
"""

from __future__ import annotations

import base64
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.image_tasks as image_tasks_api
import services.user_portal_service as portal_module
from services.image_task_view import image_task_row
from services.model_profile_service import model_profile_service
from services.user_portal_service import UserPortalService

_ONE_PIXEL_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9Z0YQAAAAASUVORK5CYII="
)


class _FakeReservation:
    def __init__(self) -> None:
        self.rollback_calls = 0

    def rollback(self) -> None:
        self.rollback_calls += 1


class _FakeImageTaskService:
    """Only the surface create_edit_task touches; records all side-effect gates."""

    def __init__(self) -> None:
        self.reserve_calls = 0
        self.reservations: list[_FakeReservation] = []
        self.submitted: list[dict[str, object]] = []

    def reserve_submission(self) -> _FakeReservation:
        self.reserve_calls += 1
        reservation = _FakeReservation()
        self.reservations.append(reservation)
        return reservation

    def submit_edit(self, identity, **kwargs):
        self.submitted.append({"identity": identity, **kwargs})
        now = "2027-01-01 00:00:00"
        return image_task_row(
            {
                "id": kwargs["client_task_id"],
                "status": "queued",
                "mode": "edit",
                "model": kwargs["model"],
                "size": "",
                "quality": "auto",
                "created_at": now,
                "updated_at": now,
                "n": 1,
            }
        )


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Route harness with a temp portal DB for model-profile capabilities."""
    url = f"sqlite:///{(tmp_path / 'image-task-mask.db').as_posix()}"
    portal = UserPortalService(data_dir=tmp_path, database_url=url, password_iterations=10_000)
    monkeypatch.setattr(portal_module, "user_portal_service", portal)

    identity = {
        "id": "key-1",
        "name": "legacy-key",
        "role": "user",
        "owner_user_id": "user-1",
    }
    monkeypatch.setattr(image_tasks_api, "require_identity", lambda authorization: identity)

    events = {"filter_calls": 0, "logged_call_calls": 0}

    class _RecordingLoggedCall:
        def __init__(self, *args, **kwargs) -> None:
            events["logged_call_calls"] += 1

    async def fake_filter_or_log(call, text) -> None:
        events["filter_calls"] += 1

    async def fake_read_image_sources(sources):
        return [(b"img", "img.png", "image/png") for _ in sources]

    monitor = _FakeImageTaskService()
    monkeypatch.setattr(image_tasks_api, "LoggedCall", _RecordingLoggedCall)
    monkeypatch.setattr(image_tasks_api, "filter_or_log", fake_filter_or_log)
    monkeypatch.setattr(image_tasks_api, "read_image_sources", fake_read_image_sources)
    monkeypatch.setattr(image_tasks_api, "image_task_service", monitor)

    app = FastAPI()
    app.include_router(image_tasks_api.create_router())
    return SimpleNamespace(
        client=TestClient(app),
        service=monitor,
        events=events,
        identity=identity,
        monkeypatch=monkeypatch,
    )


def _post_edit(env, *, model: str = "seedream-5.5", with_mask: bool = True, task_id: str = "task-1"):
    data = {
        "client_task_id": task_id,
        "prompt": "把背景改成海边",
        "model": model,
        "n": "1",
        "quality": "auto",
    }
    files = {"images": ("pixel.png", _ONE_PIXEL_PNG, "image/png")}
    if with_mask:
        files["mask"] = ("mask.png", _ONE_PIXEL_PNG, "image/png")
    return env.client.post(
        "/api/image-tasks/edits",
        data=data,
        files=files,
        headers={"Authorization": "Bearer legacy-test-key"},
    )


def test_image_task_edit_explicit_mask_capability_false_rejects_before_side_effects(env):
    model_profile_service.save_profile(
        "seedream-5.5", {"capabilities": {"supports_mask": False}}
    )

    response = _post_edit(env, with_mask=True)

    assert response.status_code == 400, response.text
    assert response.json()["detail"] == {
        "error": "当前模型不支持蒙版局部重绘，请更换模型",
        "code": "mask_not_supported",
    }
    # Nothing before the upstream/billing/queue gates may run for a rejected mask:
    # no LoggedCall/filter, no reservation, no submit_edit (which starts upstream).
    assert env.events["logged_call_calls"] == 0
    assert env.events["filter_calls"] == 0
    assert env.service.reserve_calls == 0
    assert env.service.reservations == []
    assert env.service.submitted == []


@pytest.mark.parametrize("variant", ["SEEDREAM-5.5", "Seedream-5.5", "  SEEDREAM-5.5  "])
def test_image_task_edit_mask_capability_gate_is_case_insensitive(env, variant):
    model_profile_service.save_profile(
        "seedream-5.5", {"capabilities": {"supports_mask": False}}
    )

    response = _post_edit(env, model=variant, with_mask=True)

    assert response.status_code == 400, response.text
    assert response.json()["detail"]["code"] == "mask_not_supported"
    assert env.service.reserve_calls == 0
    assert env.service.submitted == []


def test_image_task_edit_explicit_mask_capability_false_still_allows_no_mask(env):
    model_profile_service.save_profile(
        "seedream-5.5", {"capabilities": {"supports_mask": False}}
    )

    response = _post_edit(env, with_mask=False)

    assert response.status_code == 200, response.text
    assert env.events["logged_call_calls"] == 1
    assert env.events["filter_calls"] == 1
    assert env.service.reserve_calls == 1
    assert len(env.service.submitted) == 1
    assert env.service.submitted[0]["masks"] is None
    assert env.service.submitted[0]["images"] == [(b"img", "img.png", "image/png")]


def test_image_task_edit_json_mask_uses_the_same_capability_gate(env):
    model_profile_service.save_profile(
        "seedream-5.5", {"capabilities": {"supports_mask": False}}
    )
    data_url = "data:image/png;base64," + base64.b64encode(_ONE_PIXEL_PNG).decode()

    response = env.client.post(
        "/api/image-tasks/edits",
        json={
            "client_task_id": "task-json",
            "prompt": "把背景改成海边",
            "model": "seedream-5.5",
            "images": [data_url],
            "mask": data_url,
        },
        headers={"Authorization": "Bearer legacy-test-key"},
    )

    assert response.status_code == 400, response.text
    assert response.json()["detail"]["code"] == "mask_not_supported"
    assert env.events["logged_call_calls"] == 0
    assert env.service.reserve_calls == 0
    assert env.service.submitted == []


def test_image_task_edit_default_true_capability_continues_with_mask(env):
    # No profile override: model_profile_service returns the default capabilities
    # (supports_mask=True), matching the frontend normalizeModelCapabilities.
    detail = model_profile_service.get_detail("seedream-5.5")
    assert detail["capabilities"]["supports_mask"] is True

    response = _post_edit(env, with_mask=True)

    assert response.status_code == 200, response.text
    assert env.events["logged_call_calls"] == 1
    assert env.events["filter_calls"] == 1
    assert env.service.reserve_calls == 1
    assert len(env.service.submitted) == 1
    assert env.service.submitted[0]["masks"] == [(b"img", "img.png", "image/png")]


def test_image_task_edit_auto_model_uses_gpt_image_2_capability(env):
    model_profile_service.save_profile(
        "gpt-image-2", {"capabilities": {"supports_mask": False}}
    )

    response = _post_edit(env, model="AUTO", with_mask=True)

    assert response.status_code == 400, response.text
    assert response.json()["detail"]["code"] == "mask_not_supported"
    assert env.service.submitted == []


@pytest.mark.parametrize("missing", ["capabilities", "supports_mask"])
def test_image_task_edit_missing_capability_keeps_permissive_default(env, missing):
    missing_capabilities = None if missing == "capabilities" else {"supports_mask": None}
    env.monkeypatch.setattr(
        model_profile_service,
        "get_capabilities_case_insensitive",
        lambda model: missing_capabilities,
    )
    response = _post_edit(env, with_mask=True)

    assert response.status_code == 200, response.text
    assert env.service.reserve_calls == 1
    assert env.service.submitted[0]["masks"] == [(b"img", "img.png", "image/png")]


def test_image_task_edit_mask_gate_is_identity_independent(env):
    # Legacy API-key identities may be admin or user; the model capability lookup
    # is keyed by model only and must apply to both without a portal session.
    model_profile_service.save_profile(
        "seedream-5.5", {"capabilities": {"supports_mask": False}}
    )
    env.monkeypatch.setattr(
        image_tasks_api,
        "require_identity",
        lambda authorization: {"id": "admin-1", "name": "admin-key", "role": "admin"},
    )

    blocked = _post_edit(env, with_mask=True)
    assert blocked.status_code == 400, blocked.text
    assert blocked.json()["detail"]["code"] == "mask_not_supported"
    assert env.service.submitted == []

    allowed = _post_edit(env, with_mask=False)
    assert allowed.status_code == 200, allowed.text
    assert len(env.service.submitted) == 1
    assert env.service.submitted[0]["identity"]["role"] == "admin"


def test_image_task_edit_alias_mask_lookup_runs_once_per_request(env):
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
    assert env.events["logged_call_calls"] == 0
    assert env.events["filter_calls"] == 0
    assert env.service.reserve_calls == 0
    assert env.service.submitted == []
