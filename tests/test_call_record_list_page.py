"""Regression tests for the paged call-record read path.

The console polls ``/api/logs``; the old implementation ran 8 aggregate
queries (two identical outcome GROUP BYs), hydrated 200 ORM rows, deep-copied
~3MB of payloads and shipped every account in ``facets.accounts`` (~4.6k
entries -> ~160KB decoded).  These tests pin the aggregation semantics and
the new opt-in facet controls.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import system as system_api
from api.call_contract import CallSummaryPage
from services.call_record_service import CallRecordService
from services.storage.call_record_repository import CallRecordRepository

HEADERS = {"Authorization": "Bearer test-auth-key"}
PAGE_KEYS = {
    "items",
    "total",
    "limit",
    "offset",
    "has_more",
    "facets_scope",
    "stats_scope",
    "total_scope",
    "facets",
    "stats",
}


def _record(
    index: int,
    *,
    account: str = "acc@example.com",
    model: str = "img-model",
    endpoint: str = "/v1/images/generations",
    status: str = "success",
    status_code: int = 200,
    log_type: str = "call",
    image: bool = True,
) -> dict:
    detail: dict = {
        "endpoint": endpoint,
        "model": model,
        "account_email": account,
        "status": status,
        "status_code": status_code,
        "duration_ms": 100,
    }
    if image:
        detail["image_requested_count"] = 1
        detail["image_succeeded_count"] = 1 if status == "success" else 0
    return {
        "id": f"rec-{index:04d}",
        "time": "2026-12-20 01:00:00",
        "type": log_type,
        "summary": f"record {index}",
        "detail": detail,
    }


def _dataset() -> list[dict]:
    items: list[dict] = []
    counter = 0
    # 20 successful image generations spread over four accounts (5 each).
    for index in range(20):
        items.append(_record(counter, account=f"acc{index % 4}@example.com"))
        counter += 1
    # A few non-success outcomes on both image endpoints.
    items.append(_record(counter, account="acc0@example.com", status="failed", status_code=500))
    counter += 1
    items.append(_record(counter, account="acc1@example.com", status="text_review", status_code=400))
    counter += 1
    items.append(_record(
        counter,
        account="acc2@example.com",
        endpoint="/v1/images/edits",
        status="partial_success",
    ))
    counter += 1
    items.append(_record(counter, account="acc3@example.com", status="rate_limited", status_code=429))
    counter += 1
    # A text call (not counted in stats.image).
    items.append(_record(
        counter,
        account="acc5@example.com",
        endpoint="/v1/chat/completions",
        model="text-model",
        image=False,
    ))
    counter += 1
    # An account diagnostic log (type=account).
    items.append(_record(
        counter,
        account="acc6@example.com",
        log_type="account",
        endpoint="",
        model="",
        status="正常",
        image=False,
    ))
    return items


def _service(tmp_path: Path) -> CallRecordService:
    database_url = f"sqlite:///{(tmp_path / 'call-records.db').as_posix()}"
    service = CallRecordService(CallRecordRepository(database_url))
    service.append_items(_dataset())
    return service


@pytest.fixture()
def service(tmp_path: Path) -> CallRecordService:
    return _service(tmp_path)


def test_list_page_stats_match_the_records(service: CallRecordService) -> None:
    page = service.list_page(limit=100, facet_limit=0)

    assert page["total"] == 26
    assert page["stats"] == {
        "total": 26,
        "success": 23,  # 22 success (20 image + chat + account) + 1 partial_success
        "text_review": 1,
        "failed": 1,
        "limited": 1,
        "image": 24,  # every call record except the chat call and account log
    }
    assert page["total_scope"] == "all"
    assert page["stats_scope"] == "filtered"
    assert page["facets_scope"] == "filtered"
    assert len(page["items"]) == 26
    assert page["has_more"] is False
    assert CallSummaryPage.model_validate(page).total == 26
    assert [item["id"] for item in page["items"]][:2] == ["rec-0025", "rec-0024"]


def test_facets_are_full_when_facet_limit_is_zero(service: CallRecordService) -> None:
    page = service.list_page(limit=1, facet_limit=0)

    facets = page["facets"]
    assert facets["accounts"] == {
        "acc0@example.com": 6,
        "acc1@example.com": 6,
        "acc2@example.com": 6,
        "acc3@example.com": 6,
        "acc5@example.com": 1,
        "acc6@example.com": 1,
    }
    assert facets["endpoints"] == {
        "/v1/images/generations": 23,
        "/v1/chat/completions": 1,
        "/v1/images/edits": 1,
    }
    assert facets["models"] == {"img-model": 24, "text-model": 1}
    assert facets["statuses"] == {
        "success": 22,
        "failed": 1,
        "partial_success": 1,
        "rate_limited": 1,
        "text_review": 1,
    }


def test_facet_limit_caps_each_facet_by_count_then_key(service: CallRecordService) -> None:
    full = service.list_page(limit=1, facet_limit=0)
    capped = service.list_page(limit=1, facet_limit=2)

    for name, counts in capped["facets"].items():
        assert len(counts) <= 2, name
        expected = sorted(full["facets"][name].items(), key=lambda kv: (-kv[1], kv[0]))[:2]
        assert list(counts.items()) == expected

    # Four accounts tie at 6; the deterministic tie-break keeps acc0 + acc1.
    assert list(capped["facets"]["accounts"].items()) == [
        ("acc0@example.com", 6),
        ("acc1@example.com", 6),
    ]
    # Three endpoints tie at 1; alphabetical order picks the chat endpoint.
    assert list(capped["facets"]["endpoints"]) == [
        "/v1/images/generations",
        "/v1/chat/completions",
    ]


def test_default_facet_limit_is_200(service: CallRecordService) -> None:
    capped = service.list_page(limit=1)
    assert capped["facets"] == service.list_page(limit=1, facet_limit=200)["facets"]
    assert len(capped["facets"]["accounts"]) <= 200


def test_include_facets_false_keeps_shape_and_stats(service: CallRecordService) -> None:
    full = service.list_page(limit=5, facet_limit=0)
    light = service.list_page(limit=5, include_facets=False, facet_limit=0)

    assert set(light["facets"]) == {"statuses", "endpoints", "models", "accounts"}
    assert all(value == {} for value in light["facets"].values())
    assert light["stats"] == full["stats"]
    assert light["total"] == full["total"]
    assert [item["id"] for item in light["items"]] == [item["id"] for item in full["items"]]


def test_filters_and_pagination_keep_stats_consistent(service: CallRecordService) -> None:
    success = service.list_page(limit=100, status="success", facet_limit=0)
    assert success["total"] == 23  # status=success includes partial_success
    assert success["stats"]["failed"] == 0
    assert success["stats"]["success"] == 23

    failed = service.list_page(limit=100, status="failed", facet_limit=0)
    assert failed["total"] == 1
    assert failed["stats"]["failed"] == 1

    edits = service.list_page(limit=100, endpoint="/v1/images/edits", facet_limit=0)
    assert edits["total"] == 1
    assert edits["stats"]["image"] == 1

    call_only = service.list_page(limit=100, type="call", facet_limit=0)
    assert call_only["total"] == 25
    assert call_only["total_scope"] == "type"

    page = service.list_page(limit=10, offset=10, facet_limit=0)
    assert page["limit"] == 10 and page["offset"] == 10
    assert page["has_more"] is True
    assert len(page["items"]) == 10
    assert len({item["id"] for item in page["items"]}) == 10


def test_summary_cache_is_reused_but_new_records_stay_visible(service: CallRecordService) -> None:
    first = service.list_page(limit=5)
    second = service.list_page(limit=5)
    assert first["items"] == second["items"]
    # The cached summary dict is reused rather than rebuilt.
    assert first["items"][0] is second["items"][0]

    service.append_item(_record(999, account="fresh@example.com"))
    third = service.list_page(limit=5)
    assert third["total"] == 27
    assert third["items"][0]["id"] == "rec-0999"
    assert third["items"][0] is not first["items"][0]


def test_summary_cache_is_bounded(service: CallRecordService, monkeypatch: pytest.MonkeyPatch) -> None:
    from services import call_record_service as call_record_service_module

    monkeypatch.setattr(call_record_service_module, "_SUMMARY_CACHE_LIMIT", 2)
    service.list_page(limit=5)
    assert len(service._summary_cache) <= 2


def test_page_cache_is_invalidated_by_appends_deletes_and_cleanup(service: CallRecordService) -> None:
    first = service.list_page(limit=5)
    second = service.list_page(limit=5)
    # Exact state fingerprint hit: identical question, identical state.
    assert first is second

    service.append_item(_record(500, account="new@example.com"))
    after_append = service.list_page(limit=5)
    assert after_append is not first
    assert after_append["total"] == 27
    assert after_append["items"][0]["id"] == "rec-0500"

    # The console delete keeps the append cursor (preserve_cursor=True), so the
    # row count is what invalidates the cached page.
    service.delete(["rec-0500"])
    after_delete = service.list_page(limit=5)
    assert after_delete["total"] == 26
    assert after_delete["items"][0]["id"] == "rec-0025"

    removed = service.repository.cleanup_before(
        "2026-12-20 23:59:59", dry_run=False, preserve_cursor=True
    )
    assert removed["removed"] == 26
    after_cleanup = service.list_page(limit=5)
    assert after_cleanup["total"] == 0
    assert after_cleanup["items"] == []
    assert after_cleanup["facets"]["accounts"] == {}


def test_list_keeps_returning_raw_payloads(service: CallRecordService) -> None:
    items = service.list(limit=3)
    assert len(items) == 3
    assert items[0]["id"] == "rec-0025"
    assert "summary" in items[0]


@pytest.fixture()
def logs_client(service: CallRecordService, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(system_api, "log_service", service)
    app = FastAPI()
    app.include_router(system_api.create_router("test-version"))
    return TestClient(app)


def test_logs_endpoint_exposes_facet_controls(logs_client: TestClient) -> None:
    response = logs_client.get("/api/logs?limit=5", headers=HEADERS)
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == PAGE_KEYS
    assert payload["limit"] == 5 and payload["offset"] == 0
    assert len(payload["items"]) == 5
    assert payload["facets"]["accounts"] == {
        "acc0@example.com": 6,
        "acc1@example.com": 6,
        "acc2@example.com": 6,
        "acc3@example.com": 6,
        "acc5@example.com": 1,
        "acc6@example.com": 1,
    }
    assert payload["stats"]["image"] == 24

    limited = logs_client.get("/api/logs?limit=5&facet_limit=1", headers=HEADERS)
    assert limited.status_code == 200
    assert limited.json()["facets"]["accounts"] == {"acc0@example.com": 6}

    light = logs_client.get("/api/logs?limit=5&include_facets=false", headers=HEADERS)
    assert light.status_code == 200
    light_payload = light.json()
    assert light_payload["facets"] == {"statuses": {}, "endpoints": {}, "models": {}, "accounts": {}}
    assert light_payload["stats"] == payload["stats"]
    assert light_payload["total"] == payload["total"]

    # Validation still guards the new numeric query parameter.
    assert logs_client.get("/api/logs?facet_limit=-1", headers=HEADERS).status_code == 422
    assert logs_client.get("/api/logs?facet_limit=20001", headers=HEADERS).status_code == 422


def test_logs_endpoint_requires_admin(logs_client: TestClient) -> None:
    assert logs_client.get("/api/logs").status_code == 401


def test_logs_response_body_is_compact_json(logs_client: TestClient) -> None:
    response = logs_client.get("/api/logs?limit=3&facet_limit=0", headers=HEADERS)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    raw = response.content
    assert b", " not in raw and b'": ' not in raw
    assert json.loads(raw)["total"] == 26
