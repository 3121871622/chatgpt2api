"""Tests for portal-user log attribution and the admin-only user-logs page.

Covers the four identity kinds (cookie session, user API key, admin key,
legacy unowned key), the additive ``call_record_owners`` index, the backfill
helper, and the ``/api/admin/user-logs`` contract.  The total /api/logs view
must keep returning every call with unchanged statistics.
"""

from __future__ import annotations

import time
import uuid
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from api import system as system_api
from api.call_contract import CallSummaryPage
from services.auth_service import auth_service
from services.call_record_owner_backfill import (
    auth_key_owner_map,
    backfill_call_record_owners,
)
from services.call_record_service import CallRecordService
from services.creative_invocation_service import creative_invocation_service
from services.log_service import LoggedCall, call_owner_scope_fields
from services.storage.call_record_repository import (
    CallRecordModel,
    CallRecordOwnerModel,
    CallRecordRepository,
)
from services.storage.user_center_models import UserAccountModel

ADMIN_HEADERS = {"Authorization": "Bearer test-auth-key"}


def _make_key_identity(*, role: str = "user", owner_user_id: str = "") -> dict:
    _item, raw = auth_service.create_key(
        role=role,
        name=f"ul-{role}-{uuid.uuid4().hex[:8]}",
        owner_user_id=owner_user_id,
    )
    identity = auth_service.authenticate(raw)
    assert identity is not None
    return identity


def _log_call(
    identity: dict,
    *,
    call_id: str,
    endpoint: str = "/v1/images/generations",
    model: str = "gpt-image-2.5",
    summary: str = "文生图",
    status: str = "success",
    account_email: str = "pool@example.com",
) -> str:
    call = LoggedCall(
        identity=identity,
        endpoint=endpoint,
        model=model,
        summary=summary,
        started=time.time() - 1.0,
        call_id=call_id,
    )
    call.log("完成", status=status, account_email=account_email)
    return call_id


def _record_id_for_call(service: CallRecordService, call_id: str) -> str | None:
    with service.repository.Session() as session:
        rows = session.scalars(select(CallRecordModel)).all()
        for row in rows:
            payload = row.payload if isinstance(row.payload, dict) else {}
            detail = payload.get("detail") if isinstance(payload.get("detail"), dict) else {}
            if detail.get("call_id") == call_id:
                return row.id
    return None


@pytest.fixture()
def env(tmp_path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    database_url = f"sqlite:///{(tmp_path / 'user-logs.db').as_posix()}"
    service = CallRecordService(CallRecordRepository(database_url))
    import services.log_service as log_service_module
    import services.user_billing_service as billing_module
    import services.image_task_service as image_task_module
    import services.editable_file_task_service as editable_file_module

    # LoggedCall.log writes through the module-level singleton; point it at
    # this test's database.  Billing is not under test here.
    monkeypatch.setattr(log_service_module, "log_service", service)
    monkeypatch.setattr(billing_module, "charge_logged_call", lambda *args, **kwargs: None)
    monkeypatch.setattr(system_api, "log_service", service)
    monkeypatch.setattr(image_task_module, "log_service", service)
    monkeypatch.setattr(editable_file_module, "log_service", service)

    with service.repository.Session() as session:
        session.add(UserAccountModel(id="u-cookie", email="cookie@example.com", display_name="Cookie"))
        session.add(UserAccountModel(id="u-key", email="key@example.com", display_name="Key"))
        session.add(UserAccountModel(id="u-other", email="other@example.com", display_name="Other"))
        session.commit()

    app = FastAPI()
    app.include_router(system_api.create_router("test-version"))
    client = TestClient(app)
    return SimpleNamespace(service=service, client=client, app=app)


def _seed_four_identities(env: SimpleNamespace) -> SimpleNamespace:
    cookie_identity = creative_invocation_service.build_identity(
        "u-cookie", name="cookie-user"
    )
    user_key_identity = _make_key_identity(role="user", owner_user_id="u-key")
    admin_identity = _make_key_identity(role="admin")
    legacy_identity = _make_key_identity(role="user", owner_user_id="")

    _log_call(cookie_identity, call_id="cookie-call")
    _log_call(
        user_key_identity,
        call_id="key-call",
        endpoint="/v1/chat/completions",
        model="gpt-5",
        summary="对话",
    )
    _log_call(admin_identity, call_id="admin-call")
    _log_call(
        legacy_identity,
        call_id="legacy-call",
        endpoint="/v1/chat/completions",
        model="gpt-5",
        summary="对话",
    )
    return SimpleNamespace(
        cookie=cookie_identity,
        user_key=user_key_identity,
        admin=admin_identity,
        legacy=legacy_identity,
    )


def test_four_identity_kinds_split_between_user_logs_and_total_logs(
    env: SimpleNamespace,
) -> None:
    identities = _seed_four_identities(env)

    all_page = env.client.get("/api/logs?limit=100", headers=ADMIN_HEADERS)
    assert all_page.status_code == 200
    all_payload = all_page.json()
    assert all_payload["total"] == 4
    assert all_payload["stats"]["total"] == 4
    assert all_payload["stats"]["success"] == 4
    assert all_payload["stats"]["image"] == 2  # cookie + admin image calls
    assert len(all_payload["items"]) == 4
    assert CallSummaryPage.model_validate(all_payload).total == 4

    user_response = env.client.get("/api/admin/user-logs?limit=100", headers=ADMIN_HEADERS)
    assert user_response.status_code == 200
    users = user_response.json()
    assert users["total"] == 2
    assert users["stats"]["total"] == 2
    assert users["stats"]["success"] == 2
    assert users["stats"]["image"] == 1
    assert users["stats_scope"] == "filtered"
    assert users["facets_scope"] == "filtered"
    assert len(users["items"]) == 2
    assert all(item["user_id"] for item in users["items"])
    assert {item["user_id"] for item in users["items"]} == {"u-cookie", "u-key"}
    assert {item["user_email"] for item in users["items"]} == {
        "cookie@example.com",
        "key@example.com",
    }
    assert CallSummaryPage.model_validate(users).total == 2

    # User scope is the subset: same totals as the /api/logs counters minus
    # admin/legacy calls.
    assert users["facets"]["endpoints"] == {
        "/v1/images/generations": 1,
        "/v1/chat/completions": 1,
    }
    assert users["facets"]["models"] == {"gpt-image-2.5": 1, "gpt-5": 1}
    assert users["facets"]["accounts"] == {"pool@example.com": 2}

    # The owner fields are persisted on the record detail as well as indexed.
    by_user = {item["user_id"]: item for item in users["items"]}
    cookie_record = env.service.repository.get(by_user["u-cookie"]["id"])
    assert cookie_record is not None
    assert cookie_record["detail"]["owner_user_id"] == "u-cookie"
    assert cookie_record["detail"]["caller_scope"] == "user"
    cookie_record_id = _record_id_for_call(env.service, "cookie-call")

    # Admin and legacy calls are system scope, ownerless.
    with env.service.repository.Session() as session:
        owner_rows = session.scalars(select(CallRecordOwnerModel)).all()
        by_record = {row.call_record_id: row for row in owner_rows}
    assert by_record[cookie_record_id].owner_user_id == "u-cookie"
    assert by_record[cookie_record_id].caller_scope == "user"
    assert sum(1 for row in owner_rows if row.caller_scope == "system") == 2
    assert sum(1 for row in owner_rows if row.caller_scope == "user") == 2

    # The four identity kinds really differ.
    assert identities.cookie["owner_user_id"] == "u-cookie"
    assert identities.cookie["id"] == ""
    assert identities.user_key["owner_user_id"] == "u-key"
    assert identities.admin["role"] == "admin"
    assert "owner_user_id" in identities.admin and not identities.admin["owner_user_id"]
    assert not identities.legacy["owner_user_id"]


def test_legacy_ownerless_record_stays_only_in_total_logs(env: SimpleNamespace) -> None:
    _log_call(
        creative_invocation_service.build_identity("u-cookie", name="cookie-user"),
        call_id="cookie-call",
    )
    # Old-style record: no owner_user_id / caller_scope in the payload.
    env.service.append_item({
        "id": "legacy-old-1",
        "time": "2026-12-27 10:00:00",
        "type": "call",
        "summary": "旧记录",
        "detail": {
            "endpoint": "/v1/chat/completions",
            "model": "gpt-5",
            "status": "success",
            "status_code": 200,
            "key_id": "old-key",
            "key_name": "u-cookie",  # must never be used to guess an owner
            "call_id": "old-call-not-billed",
        },
    })

    total = env.client.get("/api/logs?limit=100", headers=ADMIN_HEADERS).json()
    users = env.client.get("/api/admin/user-logs?limit=100", headers=ADMIN_HEADERS).json()
    assert total["total"] == 2
    assert total["stats"]["total"] == 2
    assert users["total"] == 1
    assert users["stats"]["total"] == 1
    assert [item["user_id"] for item in users["items"]] == ["u-cookie"]
    assert all(item["id"] != "legacy-old-1" for item in users["items"])


def test_task_service_log_paths_also_write_owner(env: SimpleNamespace) -> None:
    """image_task_service / editable_file_task_service are call-log paths too."""
    import services.editable_file_task_service as editable_file_module
    import services.image_task_service as image_task_module

    cookie = creative_invocation_service.build_identity("u-cookie", name="cookie-user")
    editable_file_module.editable_file_task_service._log_call(
        cookie, "ppt", time.time() - 1.0, "preview"
    )
    image_task_module.image_task_service._log_call(
        cookie, "generate", "gpt-image-2.5", time.time() - 1.0, "完成"
    )

    page = env.client.get("/api/admin/user-logs?limit=100", headers=ADMIN_HEADERS).json()
    assert page["total"] == 2
    assert {item["user_id"] for item in page["items"]} == {"u-cookie"}
    assert {item["user_email"] for item in page["items"]} == {"cookie@example.com"}


def test_user_logs_filters_pagination_and_facets(env: SimpleNamespace) -> None:
    cookie = creative_invocation_service.build_identity("u-cookie", name="cookie-user")
    other = creative_invocation_service.build_identity("u-other", name="other-user")
    admin = _make_key_identity(role="admin")

    _log_call(cookie, call_id="c1", endpoint="/v1/images/generations", model="img-a")
    _log_call(cookie, call_id="c2", endpoint="/v1/chat/completions", model="text-a", summary="对话")
    _log_call(
        cookie,
        call_id="c3",
        endpoint="/v1/images/generations",
        model="img-a",
        status="failed",
    )
    _log_call(other, call_id="c4", endpoint="/v1/images/generations", model="img-b")
    _log_call(admin, call_id="c5", endpoint="/v1/images/generations", model="img-admin")
    # Old record with no owner must not affect user-log facets/stats.
    env.service.append_item({
        "id": "legacy-old-2",
        "time": "2026-12-27 10:00:00",
        "type": "call",
        "summary": "旧记录",
        "detail": {
            "endpoint": "/v1/chat/completions",
            "model": "legacy-model",
            "status": "success",
            "status_code": 200,
        },
    })

    page = env.client.get("/api/admin/user-logs?limit=100", headers=ADMIN_HEADERS).json()
    assert page["total"] == 4
    assert page["stats"] == {
        "total": 4,
        "success": 3,
        "text_review": 0,
        "failed": 1,
        "limited": 0,
        "image": 3,
    }
    assert "legacy-model" not in page["facets"]["models"]
    assert "img-admin" not in page["facets"]["models"]
    assert page["facets"]["statuses"] == {"success": 3, "failed": 1}
    assert page["total_scope"] == "all"

    by_user = env.client.get(
        "/api/admin/user-logs?limit=100&user_id=u-cookie", headers=ADMIN_HEADERS
    ).json()
    assert by_user["total"] == 3
    assert by_user["total_scope"] == "filtered"
    assert {item["user_id"] for item in by_user["items"]} == {"u-cookie"}
    assert set(by_user["facets"]["models"]) == {"img-a", "text-a"}

    failed = env.client.get(
        "/api/admin/user-logs?limit=100&status=failed", headers=ADMIN_HEADERS
    ).json()
    assert failed["total"] == 1
    assert failed["stats"]["failed"] == 1
    assert failed["items"][0]["user_id"] == "u-cookie"

    by_model = env.client.get(
        "/api/admin/user-logs?limit=100&model=img-a", headers=ADMIN_HEADERS
    ).json()
    assert by_model["total"] == 2

    by_date = env.client.get(
        "/api/admin/user-logs?limit=100&start_date=2099-01-01", headers=ADMIN_HEADERS
    ).json()
    assert by_date["total"] == 0
    assert by_date["items"] == []
    assert by_date["stats"]["total"] == 0

    searched = env.client.get(
        "/api/admin/user-logs?limit=100&search=img-a", headers=ADMIN_HEADERS
    ).json()
    assert searched["total"] == 2

    paged = env.client.get(
        "/api/admin/user-logs?limit=2&offset=0", headers=ADMIN_HEADERS
    ).json()
    assert len(paged["items"]) == 2
    assert paged["has_more"] is True
    assert paged["limit"] == 2 and paged["offset"] == 0
    rest = env.client.get(
        "/api/admin/user-logs?limit=2&offset=2", headers=ADMIN_HEADERS
    ).json()
    assert len(rest["items"]) == 2
    assert rest["has_more"] is False

    light = env.client.get(
        "/api/admin/user-logs?limit=2&include_facets=false", headers=ADMIN_HEADERS
    ).json()
    assert light["facets"] == {"statuses": {}, "endpoints": {}, "models": {}, "accounts": {}}
    assert light["stats"]["total"] == 4

    capped = env.client.get(
        "/api/admin/user-logs?limit=100&facet_limit=1", headers=ADMIN_HEADERS
    ).json()
    assert capped["facets"]["models"] == {"img-a": 2}

    # Validation guards the new parameters.
    assert env.client.get(
        "/api/admin/user-logs?limit=0", headers=ADMIN_HEADERS
    ).status_code == 422


def test_admin_user_logs_requires_admin(env: SimpleNamespace) -> None:
    assert env.client.get("/api/admin/user-logs").status_code == 401

    identity = _make_key_identity(role="user", owner_user_id="u-cookie")
    _item, raw = auth_service.create_key(
        role="user", name=f"ul-nonadmin-{uuid.uuid4().hex[:8]}", owner_user_id="u-cookie"
    )
    denied = env.client.get(
        "/api/admin/user-logs", headers={"Authorization": f"Bearer {raw}"}
    )
    assert denied.status_code == 403
    assert identity["role"] == "user"

    allowed = env.client.get("/api/admin/user-logs", headers=ADMIN_HEADERS)
    assert allowed.status_code == 200


def test_scope_fields_helper() -> None:
    cookie = creative_invocation_service.build_identity("u-1", name="Cookie")
    assert call_owner_scope_fields(cookie) == {
        "owner_user_id": "u-1",
        "caller_scope": "user",
    }
    assert call_owner_scope_fields({"role": "admin", "owner_user_id": "u-1"}) == {
        "owner_user_id": "",
        "caller_scope": "system",
    }
    assert call_owner_scope_fields({"role": "user", "owner_user_id": ""}) == {
        "owner_user_id": "",
        "caller_scope": "system",
    }
    assert call_owner_scope_fields({"role": "user", "name": "u-1"}) == {
        "owner_user_id": "",
        "caller_scope": "system",
    }
    assert call_owner_scope_fields(None)["caller_scope"] == "system"


def test_auth_key_owner_map_uses_explicit_user_owner_only() -> None:
    user_item, _raw = auth_service.create_key(
        role="user", name=f"ul-map-{uuid.uuid4().hex[:8]}", owner_user_id="u-map"
    )
    admin_item, _admin_raw = auth_service.create_key(
        role="admin", name=f"ul-map-admin-{uuid.uuid4().hex[:8]}"
    )
    legacy_item, _legacy_raw = auth_service.create_key(
        role="user", name=f"ul-map-legacy-{uuid.uuid4().hex[:8]}"
    )

    owners = auth_key_owner_map()
    assert owners[user_item["id"]] == "u-map"
    assert admin_item["id"] not in owners
    assert legacy_item["id"] not in owners


def test_page_cache_invalidates_when_backfill_changes_owner_index(
    env: SimpleNamespace,
) -> None:
    env.service.append_item({
        "id": "old-bill-1",
        "time": "2026-12-27 10:00:00",
        "type": "call",
        "summary": "旧记录",
        "detail": {
            "endpoint": "/v1/chat/completions",
            "model": "gpt-5",
            "status": "success",
            "status_code": 200,
            "call_id": "bill-call-1",
        },
    })
    empty = env.client.get("/api/admin/user-logs?limit=50", headers=ADMIN_HEADERS).json()
    assert empty["total"] == 0

    report = backfill_call_record_owners(
        env.service.repository,
        billing_owners={"bill-call-1": "u-cookie"},
        auth_key_owners={},
    )
    assert report["filled"] == 1
    assert report["filled_by_billing"] == 1

    filled = env.client.get("/api/admin/user-logs?limit=50", headers=ADMIN_HEADERS).json()
    assert filled["total"] == 1
    assert filled["items"][0]["user_id"] == "u-cookie"
    assert filled["items"][0]["user_email"] == "cookie@example.com"


def test_backfill_uses_only_reliable_relations_and_is_idempotent(
    env: SimpleNamespace,
) -> None:
    def old_record(index: int, detail: dict) -> None:
        env.service.append_item({
            "id": f"old-{index}",
            "time": "2026-12-27 10:00:00",
            "type": "call",
            "summary": "旧记录",
            "detail": {
                "endpoint": "/v1/chat/completions",
                "model": "gpt-5",
                "status": "success",
                "status_code": 200,
                **detail,
            },
        })

    old_record(1, {"call_id": "billed-1"})
    old_record(2, {"key_id": "key-owned"})
    old_record(3, {"key_id": "key-owned", "call_id": "billed-2"})  # conflicting
    old_record(4, {"key_id": "unknown-key", "key_name": "cookie@example.com"})  # no guess
    old_record(5, {"key_id": "admin-key"})

    report = backfill_call_record_owners(
        env.service.repository,
        billing_owners={"billed-1": "u-cookie", "billed-2": "u-cookie"},
        auth_key_owners={"key-owned": "u-key"},
        dry_run=True,
    )
    assert report["scanned"] == 5
    assert report["filled"] == 2
    assert report["filled_by_billing"] == 1
    assert report["filled_by_key"] == 1
    assert report["conflicts"] == 1
    assert report["unresolved"] == 2
    # Dry run must not write.
    assert env.service.list_page(limit=50, caller_scope="user")["total"] == 0

    report = backfill_call_record_owners(
        env.service.repository,
        billing_owners={"billed-1": "u-cookie", "billed-2": "u-cookie"},
        auth_key_owners={"key-owned": "u-key"},
    )
    assert report["filled"] == 2
    page = env.client.get("/api/admin/user-logs?limit=50", headers=ADMIN_HEADERS).json()
    assert page["total"] == 2
    by_id = {item["id"]: item for item in page["items"]}
    assert by_id["old-1"]["user_id"] == "u-cookie"
    assert by_id["old-2"]["user_id"] == "u-key"

    again = backfill_call_record_owners(
        env.service.repository,
        billing_owners={"billed-1": "u-cookie", "billed-2": "u-cookie"},
        auth_key_owners={"key-owned": "u-key"},
    )
    assert again["filled"] == 0
    assert again["conflicts"] == 1
    assert again["unresolved"] == 2
    assert env.service.list_page(limit=50, caller_scope="user")["total"] == 2


def test_delete_and_cleanup_remove_user_owner_rows(env: SimpleNamespace) -> None:
    cookie = creative_invocation_service.build_identity("u-cookie", name="cookie-user")
    _log_call(cookie, call_id="del-1")
    _log_call(cookie, call_id="del-2")
    _log_call(cookie, call_id="del-3")

    page = env.client.get("/api/admin/user-logs?limit=50", headers=ADMIN_HEADERS).json()
    assert page["total"] == 3
    record_id = page["items"][0]["id"]
    removed = env.client.post(
        "/api/logs/delete", headers=ADMIN_HEADERS, json={"ids": [record_id]}
    )
    assert removed.status_code == 200
    assert removed.json()["removed"] == 1
    after_delete = env.client.get(
        "/api/admin/user-logs?limit=50", headers=ADMIN_HEADERS
    ).json()
    assert after_delete["total"] == 2

    with env.service.repository.Session() as session:
        assert session.get(CallRecordOwnerModel, record_id) is None
        assert session.scalars(select(CallRecordOwnerModel)).all()
        before = len(session.scalars(select(CallRecordOwnerModel)).all())
    assert before == 2

    # Retention cleanup removes the companion index rows too.
    removed_rows = env.service.repository.cleanup_before(
        "2099-01-01 00:00:00", dry_run=False, preserve_cursor=True
    )
    assert removed_rows["removed"] == 2
    with env.service.repository.Session() as session:
        assert session.scalars(select(CallRecordOwnerModel)).all() == []
