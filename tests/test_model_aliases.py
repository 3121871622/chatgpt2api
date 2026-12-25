from __future__ import annotations

import pytest

from services.protocol.model_aliases import PUBLIC_CHAT_MODEL, public_model_name, upstream_model


def test_public_model_is_gpt6() -> None:
    assert PUBLIC_CHAT_MODEL == "gpt-6"
    assert upstream_model("gpt-6") == "gpt-5.6"
    assert upstream_model("GPT-6") == "gpt-5.6"
    assert upstream_model("gpt-6-latest") == "gpt-5.6"
    assert upstream_model("gpt-5.6") == "gpt-5.6"
    assert upstream_model("auto") == "auto"
    assert upstream_model("") == ""


def test_public_names_map_back() -> None:
    assert public_model_name("gpt-5.6") == "gpt-6"
    assert public_model_name("gpt-6") == "gpt-6"
    assert public_model_name("gpt-image-2") == "gpt-image-2"


def test_catalog_exposes_gpt6() -> None:
    from services.model_catalog_service import ModelCatalogService

    view = ModelCatalogService().view()
    assert "gpt-6" in view.chat_models
    assert "gpt-5.6" not in view.chat_models
    assert view.defaults.chat_model == "gpt-6"


def test_upstream_payload_uses_alias() -> None:
    from services.openai_backend_api import OpenAIBackendAPI

    backend = OpenAIBackendAPI(access_token="dummy")
    payload = backend._conversation_payload(
        [{"role": "user", "content": "hi"}],
        "gpt-6",
        "Asia/Shanghai",
    )
    assert payload["model"] == "gpt-5.6"

def test_auto_resolves_to_image_model_on_image_endpoints() -> None:
    from api.ai import _auto_image_model

    assert _auto_image_model("auto") == "gpt-image-2"
    assert _auto_image_model("AUTO") == "gpt-image-2"
    assert _auto_image_model("gpt-image-2") == "gpt-image-2"
    assert _auto_image_model("") == ""


def test_resolve_base_limit_uses_cpu_cores(monkeypatch) -> None:
    from services import admission

    class _Profile:
        cpu_cores = 32

    monkeypatch.setattr(admission, "build_profile", lambda: _Profile())
    monkeypatch.delenv("QINGMENG_MAX_REQUEST_CONCURRENCY", raising=False)
    assert admission.resolve_base_limit() == 512
