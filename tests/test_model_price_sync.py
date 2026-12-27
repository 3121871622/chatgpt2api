"""Offline tests for the model-price / description sync MVP (task-36).

Network access is never used: every test injects a fake fetcher returning a
small fixed JSON fixture.  Billing writes go to a temporary SQLite file.
"""
from __future__ import annotations

import json
import os

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.user_model_admin as admin_api
from services import model_price_sync_service as sync_module
from services.model_price_sync_service import (
    ModelPriceSyncError,
    ModelPriceSyncService,
    convert_usd_to_cents,
    parse_litellm,
    parse_models_dev,
)
from services.user_billing_service import UserBillingService

AUTH = {"Authorization": f"Bearer {os.environ.get('QINGMENG_AUTH_KEY', 'test-auth-key')}"}

LITELLM_FIXTURE = {
    "sample_spec": {
        "input_cost_per_token": 0.0,
        "note": "not a real model",
    },
    "gpt-4o": {
        "litellm_provider": "openai",
        "mode": "chat",
        "input_cost_per_token": 2.5e-06,
        "output_cost_per_token": 1e-05,
        "cache_read_input_token_cost": 1.25e-06,
        "max_input_tokens": 128000,
        "max_output_tokens": 16384,
        "supports_vision": True,
        "supports_function_calling": True,
        "source": "https://developers.openai.com/api/docs/pricing",
    },
    "gpt-4o-mini": {
        "litellm_provider": "openai",
        "mode": "chat",
        "input_cost_per_token": 1.5e-07,
        "output_cost_per_token": 6e-07,
        "max_input_tokens": 128000,
        "max_output_tokens": 16384,
        "source": "https://developers.openai.com/api/docs/pricing",
    },
    "claude-sonnet-4-5": {
        "litellm_provider": "anthropic",
        "mode": "chat",
        "input_cost_per_token": 3e-06,
        "output_cost_per_token": 1.5e-05,
        "max_input_tokens": 200000,
        "max_output_tokens": 64000,
        "source": "https://platform.claude.com/docs/en/about-claude/pricing",
    },
    "gpt-image-2": {
        "litellm_provider": "openai",
        "mode": "image_generation",
        "output_cost_per_image": 0.19,
        "source": "https://developers.openai.com/api/docs/pricing",
    },
    "tiered-model": {
        "litellm_provider": "openai",
        "mode": "chat",
        "input_cost_per_token": 1e-06,
        "input_cost_per_token_above_128k_tokens": 2e-06,
        "source": "https://example.test/tiered",
    },
    "free-model": {
        "litellm_provider": "openai",
        "mode": "chat",
        "input_cost_per_token": 0.0,
        "source": "https://example.test/free",
    },
    "old-model": {
        "litellm_provider": "openai",
        "mode": "chat",
        "input_cost_per_token": 1e-06,
        "deprecation_date": "2000-01-01",
        "source": "https://example.test/old",
    },
    "gemini/gemini-2.5-pro": {
        "litellm_provider": "gemini",
        "mode": "chat",
        "input_cost_per_token": 1.25e-06,
        "max_input_tokens": 1048576,
        "source": "https://ai.google.dev/gemini-api/docs/pricing",
    },
}

LOCAL_MODELS = [
    "gpt-4o",
    "gpt-4o-mini",
    "claude-sonnet-4-5",
    "gpt-image-2",
    "tiered-model",
    "free-model",
    "old-model",
    "gemini-2.5-pro",
    "local-only",
]

MODELS_DEV_FIXTURE = {
    "acme": {
        "id": "acme",
        "name": "Acme AI",
        "doc": "https://acme.example/docs/models",
        "models": {
            "gpt-4o": {
                "id": "gpt-4o",
                "name": "GPT-4o",
                "description": "Acme's GPT-4o: a multimodal chat model for text and images.",
                "limit": {"context": 128000, "output": 16384},
                "modalities": {"input": ["text", "image"], "output": ["text"]},
                "readiness": True,
                "reasoning": False,
                "tool_call": True,
                "last_updated": "2026-12-01",
                "canonical_model_id": "openai/gpt-4o",
            }
        },
    },
    "other-host": {
        "id": "other-host",
        "name": "Other Host",
        "models": {
            "gpt-4o": {
                "id": "gpt-4o",
                "name": "GPT-4o hosted",
                "description": "short",
                "limit": {"context": 64000},
                "modalities": {"input": ["text"], "output": ["text"]},
                "last_updated": "2025-01-01",
                "canonical_model_id": "openai/gpt-4o",
            }
        },
    },
}


class FakeProfileService:
    """In-memory stand-in for model_profile_service (only the used surface)."""

    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}

    def list_overrides(self):
        return [
            {"model": model, "has_profile": True}
            for model, row in self.rows.items()
            if row.get("has_profile")
        ]

    def get_detail(self, model: str) -> dict:
        row = self.rows.get(model) or {}
        return {
            "model": model,
            "display_name": row.get("display_name", model),
            "description": row.get("description", ""),
            "context_length": row.get("context_length", ""),
            "kind": row.get("kind", "chat"),
            "tags": row.get("tags", []),
            "has_profile": bool(row.get("has_profile")),
            "updated_at": row.get("updated_at", ""),
        }

    def save_profile(self, model: str, payload: dict) -> dict:
        row = dict(self.rows.get(model) or {"has_profile": False})
        for field in ("description", "context_length", "kind"):
            if field in payload:
                row[field] = payload[field]
        row["has_profile"] = True
        row["updated_at"] = "2026-12-27 12:00:00"
        self.rows[model] = row
        return self.get_detail(model)


def _billing(tmp_path) -> UserBillingService:
    return UserBillingService(f"sqlite:///{(tmp_path / 'sync.db').as_posix()}")


def _service(
    tmp_path,
    *,
    local_models=None,
    aliases=None,
    profiles=None,
    payload=None,
    models_dev=None,
    max_bytes=None,
    timeout_seconds=None,
    fetcher=None,
):
    """Build a sync service with an offline fetcher (LiteLLM or models.dev)."""
    calls = {"n": 0}

    def default_fetcher(url: str):
        calls["n"] += 1
        if "models.dev" in url:
            body = json.dumps(models_dev if models_dev is not None else MODELS_DEV_FIXTURE)
        else:
            body = json.dumps(payload if payload is not None else LITELLM_FIXTURE)
        return body.encode("utf-8"), {"last-modified": "Mon, 26 Dec 2026 12:00:00 GMT"}

    service = ModelPriceSyncService(
        billing_service=_billing(tmp_path),
        profile_service=profiles if profiles is not None else FakeProfileService(),
        local_models_provider=lambda: (local_models if local_models is not None else LOCAL_MODELS),
        fetcher=fetcher if fetcher is not None else default_fetcher,
        aliases=aliases or {},
        max_bytes=max_bytes,
        timeout_seconds=timeout_seconds,
    )
    service.calls = calls  # type: ignore[attr-defined]
    return service


@pytest.fixture(autouse=True)
def _clear_sync_env(monkeypatch):
    for name in (
        "MODEL_PRICE_SYNC_USD_CNY",
        "MODEL_PRICE_SYNC_MARKUP_BP",
        "MODEL_PRICE_SYNC_ALIASES",
        "MODEL_PRICE_SYNC_LITELLM_URL",
        "MODEL_PRICE_SYNC_MODELS_DEV_URL",
    ):
        monkeypatch.delenv(name, raising=False)


# ---------------------------------------------------------------------------
# conversion
# ---------------------------------------------------------------------------

def test_convert_usd_to_cents_units_rounding_and_markup():
    # token: USD per 1M -> cents per 1M (fx=7.3, no markup)
    assert convert_usd_to_cents(2.5, "token", 7.3, 10000) == 1825
    assert convert_usd_to_cents(0.15, "token", 7.3, 10000) == 110  # ceil(109.5)
    # image / video_second / video use the same shape
    assert convert_usd_to_cents(0.19, "image", 7.3, 10000) == 139  # ceil(138.7)
    assert convert_usd_to_cents(0.02, "video_second", 7.3, 10000) == 15  # ceil(14.6)
    assert convert_usd_to_cents(1.0, "video", 7.3, 10000) == 730
    # markup: 15000 bp = +50%
    assert convert_usd_to_cents(2.5, "token", 7.3, 15000) == 2738  # ceil(2737.5)
    assert convert_usd_to_cents(0.0, "token", 7.3, 10000) == 0
    with pytest.raises(ModelPriceSyncError):
        convert_usd_to_cents(1.0, "bogus", 7.3)
    with pytest.raises(ModelPriceSyncError):
        convert_usd_to_cents(1.0, "token", 0)


# ---------------------------------------------------------------------------
# parsing / preview (no DB writes)
# ---------------------------------------------------------------------------

def test_parse_litellm_skips_sample_spec_and_derives_units():
    entries = parse_litellm(LITELLM_FIXTURE)
    by_id = {entry["source_model_id"]: entry for entry in entries}
    assert "sample_spec" not in by_id
    assert by_id["gpt-4o"]["unit"] == "token"
    assert abs(by_id["gpt-4o"]["usd"] - 2.5) < 1e-9
    assert by_id["gpt-image-2"]["unit"] == "image"
    assert by_id["gpt-image-2"]["usd"] == 0.19
    assert by_id["tiered-model"]["tiered"] is True
    assert by_id["free-model"]["free"] is True
    assert by_id["old-model"]["deprecated"] is True
    assert by_id["gpt-4o"]["source_url"].startswith("https://")


def test_preview_litellm_is_read_only_and_reports_candidates(tmp_path):
    service = _service(tmp_path)
    before = service._billing().list_prices()

    preview = service.preview("litellm", fx_rate=7.3, markup_bp=10000)
    assert service._billing().list_prices() == before  # preview never writes

    assert preview["source"] == "litellm"
    assert preview["fx_rate"] == 7.3 and preview["markup_bp"] == 10000
    assert preview["fx_rate_source"] == "request"
    assert preview["source_updated_at"] == "Mon, 26 Dec 2026 12:00:00 GMT"
    assert len(preview["source_sha256"]) == 64
    assert preview["run_id"]
    assert preview["unmatched_local"] == ["local-only"]

    items = {item["model"]: item for item in preview["items"]}
    assert set(items) == {
        "gpt-4o", "gpt-4o-mini", "claude-sonnet-4-5", "gpt-image-2",
        "tiered-model", "free-model", "old-model", "gemini-2.5-pro",
    }
    assert items["gpt-4o"]["suggested"]["unit"] == "token"
    assert items["gpt-4o"]["suggested"]["price_cents"] == 1825
    assert items["gpt-4o"]["match_type"] == "exact"
    assert items["gpt-4o"]["confidence"] == "high"
    assert items["gpt-4o"]["manual_locked"] is False
    assert items["gpt-4o"]["manual_price_conflict"] is False
    assert items["gpt-image-2"]["suggested"]["unit"] == "image"
    assert items["gpt-image-2"]["suggested"]["price_cents"] == 139
    assert items["gemini-2.5-pro"]["match_type"] == "normalized"
    assert items["gemini-2.5-pro"]["confidence"] == "medium"
    assert items["tiered-model"]["flags"]["tiered"] is True
    assert items["tiered-model"]["confidence"] == "low"
    assert items["tiered-model"]["warnings"]
    assert items["free-model"]["flags"]["free"] is True
    assert items["old-model"]["flags"]["deprecated"] is True
    assert "输出价" in " ".join(items["gpt-4o"]["warnings"])

    summary = preview["summary"]
    assert summary["matched"] == 8
    assert summary["unmatched_local"] == 1
    assert summary["tiered"] == 1
    assert summary["free"] == 1
    assert summary["deprecated"] == 1
    assert summary["manual_locked"] == 0

    # Second preview without refresh hits the in-process cache (one fetch).
    service.preview("litellm", fx_rate=7.3, markup_bp=10000)
    assert service.calls["n"] == 1
    service.preview("litellm", refresh=True, fx_rate=7.3, markup_bp=10000)
    assert service.calls["n"] == 2


def test_preview_manual_price_lock_and_alias(tmp_path):
    service = _service(tmp_path, aliases={"gpt-4o": "claude-sonnet-4-5"})
    billing = service._billing()
    billing.upsert_price("gpt-4o", unit="token", price_cents=999)
    preview = service.preview("litellm", fx_rate=7.3)
    items = {item["model"]: item for item in preview["items"]}
    assert items["gpt-4o"]["manual_locked"] is True
    assert items["gpt-4o"]["manual_price_conflict"] is True
    assert items["gpt-4o"]["match_type"] == "alias"
    assert items["gpt-4o"]["source_model_id"] == "claude-sonnet-4-5"
    # The alias target is still matched for its own local name too.
    assert "claude-sonnet-4-5" in items
    # Anything not matching stays unmatched.
    assert preview["summary"]["manual_locked"] == 1
    assert preview["summary"]["manual_conflicts"] == 1


def test_preview_bad_source_data_and_limits(tmp_path):
    service = _service(tmp_path, payload={"only": {"mode": "chat"}})
    # No price fields -> parse gives no candidates.
    with pytest.raises(ModelPriceSyncError, match="没有可用"):
        service.preview("litellm")

    with pytest.raises(ModelPriceSyncError, match="不支持的数据源"):
        service.preview("unknown")

    with pytest.raises(ModelPriceSyncError, match="fx_rate"):
        _service(tmp_path).preview("litellm", fx_rate=-1)

    with pytest.raises(ModelPriceSyncError, match="markup_bp"):
        _service(tmp_path).preview("litellm", markup_bp=-1)


def test_preview_reports_fetch_timeout_oversize_and_bad_json(tmp_path):
    def timeout_fetcher(url):
        raise TimeoutError("simulated timeout")

    service = _service(tmp_path, fetcher=timeout_fetcher)
    with pytest.raises(ModelPriceSyncError, match="超时"):
        service.preview("litellm")

    def huge_fetcher(url):
        return b"{" + b" " * 200 + b"}", {}

    service = _service(tmp_path, fetcher=huge_fetcher, max_bytes=100)
    with pytest.raises(ModelPriceSyncError, match="过大"):
        service.preview("litellm")

    service = _service(tmp_path, fetcher=lambda url: (b"not-json", {}))
    with pytest.raises(ModelPriceSyncError, match="JSON"):
        service.preview("litellm")

    service = _service(tmp_path, fetcher=lambda url: (b"[]", {}))
    with pytest.raises(ModelPriceSyncError, match="格式异常"):
        service.preview("litellm")

    service = _service(tmp_path, fetcher=lambda url: (b"not-bytes", {}))
    with pytest.raises(ModelPriceSyncError):
        service.preview("litellm")


# ---------------------------------------------------------------------------
# apply: confirm, manual protection, idempotency
# ---------------------------------------------------------------------------

def test_apply_requires_confirm_and_selection(tmp_path):
    service = _service(tmp_path)
    preview = service.preview("litellm", fx_rate=7.3)
    with pytest.raises(ModelPriceSyncError, match="confirm"):
        service.apply(preview["run_id"], ["gpt-4o-mini"], confirm=False)
    with pytest.raises(ModelPriceSyncError, match="models"):
        service.apply(preview["run_id"], None, confirm=True)
    with pytest.raises(ModelPriceSyncError, match="models"):
        service.apply(preview["run_id"], [], confirm=True)
    with pytest.raises(ModelPriceSyncError, match="不在本次预览"):
        service.apply(preview["run_id"], ["nope"], confirm=True)
    with pytest.raises(ModelPriceSyncError, match="预览不存在"):
        service.apply("no-such-run", ["gpt-4o-mini"], confirm=True)
    assert service._billing().list_prices() == []


def test_apply_rechecks_manual_lock_at_apply_time(tmp_path):
    service = _service(tmp_path)
    preview = service.preview("litellm", fx_rate=7.3)
    # Someone sets a price after the preview was generated.
    service._billing().upsert_price("gpt-4o-mini", unit="token", price_cents=777)
    result = service.apply(preview["run_id"], ["gpt-4o-mini"], confirm=True)
    assert result["skipped"] == [{"model": "gpt-4o-mini", "reason": "manual_price_locked"}]
    rows = {row["model"]: row for row in service._billing().list_prices()}
    assert rows["gpt-4o-mini"]["price_cents"] == 777


def test_apply_skips_manual_price_then_applies_and_is_idempotent(tmp_path):
    service = _service(tmp_path)
    billing = service._billing()
    billing.upsert_price("gpt-4o", unit="token", price_cents=999)

    preview = service.preview("litellm", fx_rate=7.3)
    run_id = preview["run_id"]

    # Existing price is manual-locked: default apply must not overwrite it.
    skipped = service.apply(run_id, ["gpt-4o"], confirm=True)
    assert skipped["skipped"] == [{"model": "gpt-4o", "reason": "manual_price_locked"}]
    assert skipped["applied_count"] == 0
    assert {row["model"]: row for row in billing.list_prices()}["gpt-4o"]["price_cents"] == 999

    result = service.apply(run_id, ["gpt-4o-mini"], confirm=True)
    assert result["applied_count"] == 1
    after = {row["model"]: row for row in billing.list_prices()}
    assert after["gpt-4o-mini"]["unit"] == "token"
    assert after["gpt-4o-mini"]["price_cents"] == 110
    assert "LiteLLM" in after["gpt-4o-mini"]["note"]

    # Re-applying the same run is a no-op and reports already_applied.
    again = service.apply(run_id, ["gpt-4o-mini"], confirm=True)
    assert again["applied_count"] == 0
    assert again["already_applied"] == ["gpt-4o-mini"]
    assert {row["model"]: row for row in billing.list_prices()}["gpt-4o-mini"]["price_cents"] == 110

    # Explicit override_manual replaces the old manual price.
    override = service.apply(run_id, ["gpt-4o"], confirm=True, override_manual=True)
    assert override["applied_count"] == 1
    assert {row["model"]: row for row in billing.list_prices()}["gpt-4o"]["price_cents"] == 1825

    # A fresh preview now sees the synced rows as manual-locked (MVP design).
    fresh = service.preview("litellm", refresh=True, fx_rate=7.3)
    fresh_items = {item["model"]: item for item in fresh["items"]}
    assert fresh_items["gpt-4o"]["manual_locked"] is True
    assert fresh_items["gpt-4o-mini"]["manual_locked"] is True
    skipped_again = service.apply(fresh["run_id"], ["gpt-4o-mini"], confirm=True)
    assert skipped_again["skipped"][0]["reason"] == "manual_price_locked"


# ---------------------------------------------------------------------------
# models.dev (description / context) preview + apply
# ---------------------------------------------------------------------------

def test_models_dev_preview_and_profile_apply(tmp_path):
    profiles = FakeProfileService()
    service = _service(tmp_path, profiles=profiles, local_models=["gpt-4o", "gpt-4o-mini"])

    preview = service.preview("models.dev")
    assert preview["source"] == "models.dev"
    assert preview["unmatched_local"] == ["gpt-4o-mini"]
    assert len(preview["items"]) == 1
    item = preview["items"][0]
    assert item["model"] == "gpt-4o"
    assert item["source_model_id"] == "gpt-4o"
    assert item["suggested"]["description"].startswith("Acme's GPT-4o")
    assert item["suggested"]["context_length"] == "128000"
    assert item["suggested"]["kind"] == "chat"
    assert item["manual_locked"] is False
    assert item["source_provider"] == "Acme AI"
    assert item["source_updated_at"] == "2026-12-01"

    # No write until apply with confirm + explicit models.
    assert profiles.rows == {}
    with pytest.raises(ModelPriceSyncError, match="confirm"):
        service.apply(preview["run_id"], ["gpt-4o"], confirm=False)
    assert profiles.rows == {}

    applied = service.apply(preview["run_id"], ["gpt-4o"], confirm=True)
    assert applied["applied_count"] == 1
    assert profiles.rows["gpt-4o"]["description"].startswith("Acme's GPT-4o")
    assert profiles.rows["gpt-4o"]["context_length"] == "128000"

    # A new preview sees the profile as manual-locked; without override it skips.
    preview2 = service.preview("models.dev", refresh=True)
    assert preview2["items"][0]["manual_locked"] is True
    skipped = service.apply(preview2["run_id"], ["gpt-4o"], confirm=True)
    assert skipped["skipped"] == [{"model": "gpt-4o", "reason": "manual_profile_locked"}]

    # Make a manual edit then force an override.
    profiles.rows["gpt-4o"]["description"] = "manual description"
    preview3 = service.preview("models.dev", refresh=True)
    assert preview3["items"][0]["manual_profile_conflict"] is True
    forced = service.apply(
        preview3["run_id"], ["gpt-4o"], confirm=True, override_manual=True
    )
    assert forced["applied_count"] == 1
    assert profiles.rows["gpt-4o"]["description"].startswith("Acme's GPT-4o")


def test_parse_models_dev_flattens_and_ignores_malformed():
    rows = parse_models_dev(MODELS_DEV_FIXTURE)
    assert len(rows) == 2
    assert {row["provider_id"] for row in rows} == {"acme", "other-host"}
    assert all(row["context_length"] for row in rows)
    bad = parse_models_dev({"p": {"models": {"x": "broken"}}, "q": []})
    assert bad == []
    with pytest.raises(ModelPriceSyncError):
        parse_models_dev([])


# ---------------------------------------------------------------------------
# admin API (offline, temporary billing DB / fake fetcher)
# ---------------------------------------------------------------------------

@pytest.fixture()
def api_client(tmp_path, monkeypatch):
    profiles = FakeProfileService()
    service = _service(tmp_path, profiles=profiles)
    monkeypatch.setattr(sync_module, "model_price_sync_service", service)
    app = FastAPI()
    app.include_router(admin_api.create_router())
    return TestClient(app), service, profiles


def test_admin_sync_api_preview_apply_and_auth(api_client):
    client, service, profiles = api_client
    # unauthorised requests are rejected by require_admin
    assert client.get("/api/admin/model-price-sync/settings").status_code == 401
    assert client.post("/api/admin/model-price-sync/preview", json={}).status_code == 401

    settings = client.get("/api/admin/model-price-sync/settings", headers=AUTH)
    assert settings.status_code == 200, settings.text
    body = settings.json()
    assert body["fx_rate"] == pytest.approx(7.3)
    assert body["markup_bp"] == 10000
    assert "litellm" in body["sources"] and "models.dev" in body["sources"]

    response = client.post(
        "/api/admin/model-price-sync/preview",
        json={"source": "litellm", "fx_rate": 7.3, "markup_bp": 10000},
        headers=AUTH,
    )
    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview["summary"]["matched"] == 8
    run_id = preview["run_id"]
    assert preview["items"][0]["model"] == "claude-sonnet-4-5"

    # GET form works too (same parameters, cached source).
    got = client.get(
        "/api/admin/model-price-sync/preview",
        params={"source": "litellm", "fx_rate": 7.3, "markup_bp": 10000},
        headers=AUTH,
    )
    assert got.status_code == 200, got.text
    assert got.json()["summary"]["matched"] == 8

    bad_run = client.post(
        "/api/admin/model-price-sync/apply",
        json={"run_id": run_id, "models": ["gpt-4o-mini"], "confirm": False},
        headers=AUTH,
    )
    assert bad_run.status_code == 400
    assert "confirm" in bad_run.json()["detail"]["error"]

    applied = client.post(
        "/api/admin/model-price-sync/apply",
        json={"run_id": run_id, "models": ["gpt-4o-mini"], "confirm": True},
        headers=AUTH,
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["applied_count"] == 1
    rows = {row["model"]: row for row in service._billing().list_prices()}
    assert rows["gpt-4o-mini"]["price_cents"] == 110

    bad_source = client.post(
        "/api/admin/model-price-sync/preview",
        json={"source": "nope"},
        headers=AUTH,
    )
    assert bad_source.status_code == 400
    assert "error" in bad_source.json()["detail"]

    missing = client.post(
        "/api/admin/model-price-sync/apply",
        json={"run_id": run_id, "confirm": True},
        headers=AUTH,
    )
    assert missing.status_code == 400
    assert "models" in missing.json()["detail"]["error"]


def test_admin_sync_api_models_dev_preview(api_client):
    client, _, _ = api_client
    response = client.post(
        "/api/admin/model-price-sync/preview",
        json={"source": "models.dev"},
        headers=AUTH,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["source"] == "models.dev"
    assert body["items"][0]["suggested"]["description"].startswith("Acme's GPT-4o")
