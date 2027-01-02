"""QA257 P2-1/P2-4: effective alias capabilities + one capability lookup per request.

The creative catalog and the mask gates share one candidate set: the raw model
spelling, the plan-prefixed codex base model, ``auto`` -> ``gpt-image-2`` and
case-insensitive override rows; any explicit ``supports_mask=False`` wins.  A
masked request must resolve those candidates at most once and reject before
any upstream call, LoggedCall or wallet charge.
"""
from __future__ import annotations

import base64
import json
from contextlib import contextmanager
from typing import Iterator

import pytest
from sqlalchemy import event

import services.creative_adapters.openai_compat as openai_compat
from api.image_tasks import _model_supports_mask
from services.creative_catalog_service import CreativeCatalogService
from services.creative_invocation_service import creative_invocation_service
from services.model_profile_service import default_model_capabilities, model_profile_service
from tests.test_creative_openai_compat import (
    _ONE_PIXEL_PNG,
    _FakeResponse,
    _add_openai_channel,
    _catalog,
    _client,
    _setup,
    local_media,  # noqa: F401 - pytest fixture used by the billed-edit paths
)

_ALIASES = (
    "plus-codex-gpt-image-2",
    "team-codex-gpt-image-2",
    "pro-codex-gpt-image-2",
)


class _LegacyProfileService:
    """Pre-QA257 profile surface: exact-name get_detail only, no batch resolver."""

    def __init__(self) -> None:
        self.detail_calls: list[str] = []

    def get_detail(self, model: object) -> dict:
        self.detail_calls.append(str(model))
        # Real data, exact-name lookup only: aliases do not inherit base rows.
        return model_profile_service.get_detail(model)


class _EmptyMapProfileService(_LegacyProfileService):
    """Stub exposing get_capabilities_map that resolves no model."""

    def get_capabilities_map(self, models):
        return {}


@contextmanager
def _capability_selects(portal) -> Iterator[dict[str, object]]:
    """Classify SELECTs against the model capability override table.

    ``full_scan`` is a SELECT without WHERE (the old full-table read),
    ``candidate`` a targeted ``lower(trim(model)) IN (...)`` lookup with its
    bind parameters, and ``pk`` an exact primary-key lookup from get_detail.
    """
    counts: dict[str, object] = {
        "total": 0,
        "full_scan": 0,
        "candidate": 0,
        "pk": 0,
        "candidate_params": [],
    }
    engine = portal.Session.kw["bind"]

    def before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        if "portal_model_capabilities" not in statement:
            return
        normalized = " ".join(statement.split())
        if not normalized.upper().startswith("SELECT"):
            return
        counts["total"] = int(counts["total"]) + 1
        upper = normalized.upper()
        if " WHERE " not in upper:
            counts["full_scan"] = int(counts["full_scan"]) + 1
        elif "LOWER(" in upper and " IN (" in upper:
            counts["candidate"] = int(counts["candidate"]) + 1
            if isinstance(parameters, dict):
                values = tuple(sorted(parameters.values()))
            else:
                values = tuple(parameters or ())
            counts["candidate_params"].append(values)
        else:
            counts["pk"] = int(counts["pk"]) + 1

    event.listen(engine, "before_cursor_execute", before_cursor_execute)
    try:
        yield counts
    finally:
        event.remove(engine, "before_cursor_execute", before_cursor_execute)


def _catalog_items(catalog, ctx, operation: str = "image.edit") -> dict[str, dict]:
    result = catalog.list_catalog(ctx.user["id"], operation)
    return {item["model"]: item for item in result["items"]}


def _post_portal_edit(ctx, *, model: str, with_mask: bool):
    """Drive the real portal edit route; multipart bytes are read only after the gate."""
    files = {"images": ("pixel.png", _ONE_PIXEL_PNG, "image/png")}
    if with_mask:
        files["mask"] = ("mask.png", _ONE_PIXEL_PNG, "image/png")
    return _client(ctx).post(
        "/api/user/workshop/edit",
        data={"model": model, "prompt": "把背景改成海边", "n": "1", "quality": "auto"},
        files=files,
    )


def _capturing_upstream(monkeypatch) -> list[object]:
    captured: list[object] = []
    b64 = base64.b64encode(_ONE_PIXEL_PNG).decode()

    def fake_urlopen(request, timeout=None):
        captured.append(request)
        return _FakeResponse(json.dumps({"data": [{"b64_json": b64}], "created": 1}).encode())

    monkeypatch.setattr(openai_compat.urllib.request, "urlopen", fake_urlopen)
    return captured


def test_base_false_makes_plan_aliases_report_no_mask_in_catalog_and_resolve(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    _add_openai_channel(ctx, models=["codex-gpt-image-2", *_ALIASES])
    catalog = _catalog(ctx)
    uid = ctx.user["id"]

    # No override: base and every alias keep the permissive default (base true).
    items = _catalog_items(catalog, ctx)
    for model in ("codex-gpt-image-2", *_ALIASES):
        assert model in items, model
        assert items[model]["capabilities"] == default_model_capabilities()
        assert "image.edit" in items[model]["operations"]
        decision = catalog.resolve_for_invoke(uid, "image.edit", model)
        assert decision["capabilities"] == default_model_capabilities()
        assert decision["capabilities_effective"] is True

    model_profile_service.save_profile(
        "codex-gpt-image-2", {"capabilities": {"supports_mask": False}}
    )
    expected = default_model_capabilities()
    expected["supports_mask"] = False

    # Base false: the plan-prefixed aliases hide mask support just like the base,
    # while their other capability fields and edit eligibility stay unchanged.
    items = _catalog_items(catalog, ctx)
    for model in ("codex-gpt-image-2", *_ALIASES):
        assert model in items, model
        assert items[model]["capabilities"] == expected
        assert "image.edit" in items[model]["operations"]
        decision = catalog.resolve_for_invoke(uid, "image.edit", model)
        assert decision["capabilities"] == expected
        assert decision["capabilities_effective"] is True


def test_base_override_under_mixed_case_spelling_applies_to_lowercase_alias(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    _add_openai_channel(ctx, models=["plus-codex-gpt-image-2"])
    model_profile_service.save_profile(
        "Codex-GPT-Image-2",
        {
            "capabilities": {
                "supports_mask": False,
                "max_n": 6,
                "output_formats": ["png", "webp"],
            }
        },
    )

    # Exact-name admin detail lookup is untouched: only the catalog/resolve view
    # and the mask gate resolve aliases to the base override.
    assert (
        model_profile_service.get_detail("plus-codex-gpt-image-2")["capabilities"]
        == default_model_capabilities()
    )
    catalog = _catalog(ctx)
    decision = catalog.resolve_for_invoke(
        ctx.user["id"], "image.edit", "plus-codex-gpt-image-2"
    )
    capabilities = decision["capabilities"]
    assert capabilities["supports_mask"] is False
    assert capabilities["max_n"] == 6
    assert capabilities["output_formats"] == ["png", "webp"]
    assert capabilities["supports_stream"] is False
    item = _catalog_items(catalog, ctx)["plus-codex-gpt-image-2"]
    assert item["capabilities"] == capabilities


def test_base_explicit_true_and_auto_alias_follow_base_capabilities(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    _add_openai_channel(ctx, models=["plus-codex-gpt-image-2", "auto", "gpt-image-2"])
    model_profile_service.save_profile("auto", {"kind": "image"})
    catalog = _catalog(ctx)
    uid = ctx.user["id"]

    model_profile_service.save_profile(
        "codex-gpt-image-2", {"capabilities": {"supports_mask": True, "max_n": 2}}
    )
    model_profile_service.save_profile(
        "gpt-image-2", {"capabilities": {"supports_mask": False}}
    )

    items = _catalog_items(catalog, ctx)
    # Explicit base true stays true while the base's other override fields flow
    # through to the alias.
    plus = items["plus-codex-gpt-image-2"]
    assert plus["capabilities"]["supports_mask"] is True
    assert plus["capabilities"]["max_n"] == 2
    plus_decision = catalog.resolve_for_invoke(uid, "image.edit", "plus-codex-gpt-image-2")
    assert plus_decision["capabilities"] == plus["capabilities"]
    assert plus_decision["capabilities_effective"] is True

    # auto maps to gpt-image-2 for image operations (kind=image configured here).
    auto = items["auto"]
    assert auto["capabilities"]["supports_mask"] is False
    auto_decision = catalog.resolve_for_invoke(uid, "image.edit", "auto")
    assert auto_decision["capabilities"]["supports_mask"] is False
    assert auto_decision["capabilities_effective"] is True
    assert model_profile_service.get_capabilities_case_insensitive("AUTO")["supports_mask"] is False


@pytest.mark.parametrize(
    "alias",
    ["PLUS-CODEX-GPT-IMAGE-2", "Plus-Codex-Gpt-Image-2", "TEAM-CODEX-GPT-IMAGE-2"],
)
def test_uppercase_alias_reports_base_false_in_catalog_and_resolve(tmp_path, monkeypatch, alias):
    ctx = _setup(tmp_path, monkeypatch)
    _add_openai_channel(ctx, models=[alias])
    model_profile_service.save_profile(
        "codex-gpt-image-2", {"capabilities": {"supports_mask": False}}
    )
    catalog = _catalog(ctx)

    items = _catalog_items(catalog, ctx)
    assert items[alias]["capabilities"]["supports_mask"] is False
    decision = catalog.resolve_for_invoke(ctx.user["id"], "image.edit", alias)
    assert decision["capabilities"]["supports_mask"] is False


def test_mask_helper_resolves_alias_candidates_in_a_single_lookup(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    model_profile_service.save_profile(
        "codex-gpt-image-2", {"capabilities": {"supports_mask": False}}
    )
    calls: list[tuple[str, object]] = []
    real_single = model_profile_service.get_capabilities_case_insensitive
    real_map = model_profile_service.get_capabilities_map

    def spy_single(model):
        calls.append(("single", str(model)))
        return real_single(model)

    def spy_map(models):
        calls.append(("map", tuple(models)))
        return real_map(models)

    monkeypatch.setattr(model_profile_service, "get_capabilities_case_insensitive", spy_single)
    monkeypatch.setattr(model_profile_service, "get_capabilities_map", spy_map)

    with _capability_selects(ctx.portal) as counts:
        assert _model_supports_mask("PLUS-CODEX-GPT-IMAGE-2") is False
    # One helper call resolves raw + base candidates (previously once per candidate).
    assert calls == [
        ("single", "PLUS-CODEX-GPT-IMAGE-2"),
        ("map", ("PLUS-CODEX-GPT-IMAGE-2",)),
    ]
    # Targeted lookup: no full-table SELECT; the WHERE IN binds raw + base.
    assert counts["full_scan"] == 0
    assert counts["candidate"] == 1
    assert counts["total"] == 1
    assert set(counts["candidate_params"][0]) == {
        "plus-codex-gpt-image-2",
        "codex-gpt-image-2",
    }

    calls.clear()
    with _capability_selects(ctx.portal) as counts:
        assert _model_supports_mask("seedream-5.5") is True
    assert calls == [("single", "seedream-5.5"), ("map", ("seedream-5.5",))]
    assert counts["full_scan"] == 0
    assert counts["candidate"] == 1
    assert set(counts["candidate_params"][0]) == {"seedream-5.5"}

    # auto -> gpt-image-2 is part of the same targeted candidate lookup.
    model_profile_service.save_profile(
        "gpt-image-2", {"capabilities": {"supports_mask": False}}
    )
    calls.clear()
    with _capability_selects(ctx.portal) as counts:
        assert _model_supports_mask("AUTO") is False
    assert calls == [("single", "AUTO"), ("map", ("AUTO",))]
    assert counts["full_scan"] == 0
    assert counts["candidate"] == 1
    assert set(counts["candidate_params"][0]) == {"auto", "gpt-image-2"}


def test_list_catalog_resolves_all_alias_capabilities_with_one_candidate_read(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    models = [
        "gpt-image-2",
        "gpt-image-2.5",
        "plus-codex-gpt-image-2",
        "team-codex-gpt-image-2",
        "pro-codex-gpt-image-2",
    ]
    _add_openai_channel(ctx, models=models)
    model_profile_service.save_profile(
        "gpt-image-2", {"capabilities": {"supports_mask": False}}
    )
    catalog = _catalog(ctx)
    detail_calls: list[str] = []
    real_get_detail = model_profile_service.get_detail

    def spy_get_detail(model):
        detail_calls.append(str(model))
        return real_get_detail(model)

    monkeypatch.setattr(model_profile_service, "get_detail", spy_get_detail)

    with _capability_selects(ctx.portal) as counts:
        items = _catalog_items(catalog, ctx)

    assert set(models) <= set(items)
    # One bounded candidate lookup for the whole catalogue; no full-table read.
    assert counts["full_scan"] == 0
    assert counts["candidate"] == 1
    params = set(counts["candidate_params"][0])
    assert {
        "gpt-image-2",
        "gpt-image-2.5",
        "auto",
        "plus-codex-gpt-image-2",
        "team-codex-gpt-image-2",
        "pro-codex-gpt-image-2",
        "codex-gpt-image-2",
    } <= params
    # The only other capability SELECTs are the exact primary-key reads that
    # each get_detail performs (chat models are inspected but filtered out).
    assert len(detail_calls) >= len(items)
    assert counts["pk"] == len(detail_calls)
    assert counts["total"] == counts["candidate"] + counts["pk"]


def test_portal_mask_gate_uses_resolved_alias_capabilities_with_one_candidate_read(
    tmp_path, monkeypatch, local_media
):
    ctx = _setup(tmp_path, monkeypatch)
    _add_openai_channel(
        ctx, models=["plus-codex-gpt-image-2", "PLUS-CODEX-GPT-IMAGE-2"]
    )
    ctx.billing.adjust_balance(ctx.user["id"], 1000, note="alias capability gate")
    model_profile_service.save_profile(
        "codex-gpt-image-2", {"capabilities": {"supports_mask": False}}
    )
    captured = _capturing_upstream(monkeypatch)
    before_records = ctx.billing.billing_records(ctx.user["id"])
    before_balance = ctx.billing.wallet(ctx.user["id"])["balance_cents"]

    calls: list[str] = []
    real_single = model_profile_service.get_capabilities_case_insensitive
    real_map = model_profile_service.get_capabilities_map

    def spy_single(model):
        calls.append("single")
        return real_single(model)

    def spy_map(models):
        calls.append("map")
        return real_map(models)

    monkeypatch.setattr(model_profile_service, "get_capabilities_case_insensitive", spy_single)
    monkeypatch.setattr(model_profile_service, "get_capabilities_map", spy_map)

    for model in ("plus-codex-gpt-image-2", "PLUS-CODEX-GPT-IMAGE-2"):
        calls.clear()
        with _capability_selects(ctx.portal) as counts:
            response = _post_portal_edit(ctx, model=model, with_mask=True)
        assert response.status_code == 400, response.text
        assert response.json()["detail"] == {
            "error": "当前模型不支持蒙版局部重绘，请更换模型",
            "code": "mask_not_supported",
        }
        # The gate trusts the effective capabilities resolved once by the
        # catalog; it never loops over candidates or calls the fallback helper.
        assert calls == ["map"]
        assert counts["full_scan"] == 0
        assert counts["candidate"] == 1
        assert counts["pk"] == 1
        assert counts["total"] == 2  # one targeted read + one exact get_detail read
        assert set(counts["candidate_params"][0]) == {
            "plus-codex-gpt-image-2",
            "codex-gpt-image-2",
        }

    assert captured == []
    assert local_media.saved == []
    assert ctx.billing.billing_records(ctx.user["id"]) == before_records
    assert ctx.billing.wallet(ctx.user["id"])["balance_cents"] == before_balance

    # Mask-free edits of the same alias still follow the normal billed path.
    calls.clear()
    with _capability_selects(ctx.portal) as counts:
        allowed = _post_portal_edit(
            ctx, model="plus-codex-gpt-image-2", with_mask=False
        )
    assert allowed.status_code == 200, allowed.text
    assert len(captured) == 1
    assert calls == ["map"]
    assert counts["full_scan"] == 0
    assert counts["candidate"] == 1


def test_portal_mask_gate_auto_uses_gpt_image_2_with_one_candidate_read(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    _add_openai_channel(ctx, models=["gpt-image-2"])
    ctx.billing.adjust_balance(ctx.user["id"], 1000, note="auto mask gate")
    model_profile_service.save_profile(
        "gpt-image-2", {"capabilities": {"supports_mask": False}}
    )
    captured = _capturing_upstream(monkeypatch)
    before_records = ctx.billing.billing_records(ctx.user["id"])
    before_balance = ctx.billing.wallet(ctx.user["id"])["balance_cents"]

    with _capability_selects(ctx.portal) as counts:
        response = _post_portal_edit(ctx, model="auto", with_mask=True)

    assert response.status_code == 400, response.text
    assert response.json()["detail"]["code"] == "mask_not_supported"
    assert counts["full_scan"] == 0, counts
    assert counts["candidate"] == 1, counts
    assert counts["pk"] == 1, counts
    assert counts["total"] == 2, counts
    # The portal route normalises ``auto`` to gpt-image-2 before resolving.
    assert set(counts["candidate_params"][0]) == {"gpt-image-2"}
    assert captured == []
    assert ctx.billing.billing_records(ctx.user["id"]) == before_records
    assert ctx.billing.wallet(ctx.user["id"])["balance_cents"] == before_balance


def test_portal_mask_gate_allows_alias_when_base_explicitly_supports_mask(
    tmp_path, monkeypatch, local_media
):
    ctx = _setup(tmp_path, monkeypatch)
    _add_openai_channel(ctx, models=["plus-codex-gpt-image-2"])
    ctx.billing.adjust_balance(ctx.user["id"], 1000, note="alias explicit true")
    model_profile_service.save_profile(
        "codex-gpt-image-2", {"capabilities": {"supports_mask": True, "max_n": 2}}
    )
    captured = _capturing_upstream(monkeypatch)
    before_records = ctx.billing.billing_records(ctx.user["id"])

    with _capability_selects(ctx.portal) as counts:
        response = _post_portal_edit(
            ctx, model="plus-codex-gpt-image-2", with_mask=True
        )

    assert response.status_code == 200, response.text
    assert len(captured) == 1
    # The explicit base true is trusted: the mask reaches the upstream once.
    assert b'name="mask"; filename="mask.png"' in captured[0].data
    assert counts["full_scan"] == 0
    assert counts["candidate"] == 1
    assert counts["pk"] == 1
    assert counts["total"] == 2
    records = ctx.billing.billing_records(ctx.user["id"])
    assert len(records) == len(before_records) + 1
    assert records[0]["model"] == "plus-codex-gpt-image-2"


@pytest.mark.parametrize(
    "profile_factory", [_LegacyProfileService, _EmptyMapProfileService]
)
def test_portal_mask_gate_falls_back_when_capabilities_are_not_effective(
    tmp_path, monkeypatch, profile_factory
):
    """QA258 P2-2: a legacy profile without effective resolution must not relax
    the portal mask gate; the shared alias-aware helper still blocks the mask.
    """
    ctx = _setup(tmp_path, monkeypatch)
    _add_openai_channel(ctx, models=["plus-codex-gpt-image-2"])
    ctx.billing.adjust_balance(ctx.user["id"], 1000, note="legacy profile mask gate")
    model_profile_service.save_profile(
        "codex-gpt-image-2", {"capabilities": {"supports_mask": False}}
    )
    legacy = profile_factory()
    catalog = CreativeCatalogService(
        billing_service=ctx.billing,
        channel_service=ctx.channels,
        profile_service=legacy,
    )

    # Exact-name resolution cannot see the base override through the alias, so
    # the resolved bool alone would allow the mask; the decision says so.
    decision = catalog.resolve_for_invoke(
        ctx.user["id"], "image.edit", "plus-codex-gpt-image-2"
    )
    assert decision["capabilities"]["supports_mask"] is True
    assert decision["capabilities_effective"] is False
    monkeypatch.setattr(creative_invocation_service, "_catalog_override", catalog)

    calls: list[str] = []
    real_single = model_profile_service.get_capabilities_case_insensitive

    def spy_single(model):
        calls.append(str(model))
        return real_single(model)

    monkeypatch.setattr(
        model_profile_service, "get_capabilities_case_insensitive", spy_single
    )
    captured = _capturing_upstream(monkeypatch)
    before_records = ctx.billing.billing_records(ctx.user["id"])
    before_balance = ctx.billing.wallet(ctx.user["id"])["balance_cents"]

    with _capability_selects(ctx.portal) as counts:
        response = _post_portal_edit(
            ctx, model="plus-codex-gpt-image-2", with_mask=True
        )

    assert response.status_code == 400, response.text
    assert response.json()["detail"]["code"] == "mask_not_supported"
    # The gate refused to trust the non-effective exact-name True and ran the
    # shared alias-aware helper once; it found the base explicit false.
    assert calls == ["plus-codex-gpt-image-2"]
    assert captured == []
    assert ctx.billing.billing_records(ctx.user["id"]) == before_records
    assert ctx.billing.wallet(ctx.user["id"])["balance_cents"] == before_balance
    assert counts["full_scan"] == 0
    assert counts["candidate"] == 1
    assert counts["pk"] == 1  # the fake get_detail's exact-name read
