"""G07 phase 1: async image-generation task table + /api/user/workshop/tasks."""
from __future__ import annotations

import json
import threading
import time
import uuid
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import api.user_workshop as user_workshop_api
import services.user_billing_service as billing_module
import services.user_portal_service as portal_module
from services.creative_invocation_service import creative_invocation_service
from services.creative_task_service import (
    CreativeTaskError,
    CreativeTaskService,
    MAX_TASK_RESULT_BYTES,
    TASK_INTERNAL_ERROR,
    TASK_STALE_ERROR,
    TASK_STALE_ERROR_CODE,
)
from services.model_channel_service import ModelChannelService
from services.storage.creative_task_model import CreativeTaskModel
from services.user_billing_service import UserBillingService
from services.user_portal_service import (
    CSRF_HEADER_NAME,
    SESSION_COOKIE_NAME,
    UserPortalService,
    require_portal_user,
)
from utils.timezone import beijing_now_str

_SERVICES: list[CreativeTaskService] = []


@pytest.fixture(autouse=True)
def _shutdown_task_services():
    yield
    while _SERVICES:
        service = _SERVICES.pop()
        try:
            service.shutdown(wait=True)
        except Exception:
            pass


def _setup(tmp_path, monkeypatch, *, max_workers: int = 2):
    url = f"sqlite:///{(tmp_path / 'creative-tasks.db').as_posix()}"
    portal = UserPortalService(data_dir=tmp_path, database_url=url, password_iterations=10_000)
    monkeypatch.setattr(portal_module, "user_portal_service", portal)
    billing = UserBillingService(url)
    monkeypatch.setattr(billing_module, "user_billing_service", billing)
    user, pending = portal.register_user("creative-tasks@example.test", "secret-123")
    assert not pending
    billing.seed_defaults()
    channels = ModelChannelService()
    official = channels.ensure_official_channel()
    assert official is not None
    billing.adjust_balance(user["id"], 5000, note="test")
    # Like the production singleton, use the current billing session factory
    # (patched to this test's temp DB).
    tasks = CreativeTaskService(max_workers=max_workers)
    _SERVICES.append(tasks)
    monkeypatch.setattr(user_workshop_api, "creative_task_service", tasks)
    # Task tests focus on the task queue; asset capture is covered separately.
    monkeypatch.setattr(
        user_workshop_api,
        "user_asset_service",
        SimpleNamespace(
            capture_generated_result=lambda *args, **kwargs: {
                "created": 0, "duplicates": 0, "failed": 0, "items": [], "errors": [],
            }
        ),
    )
    _set_handler(monkeypatch, _default_handler)
    return SimpleNamespace(
        portal=portal, billing=billing, channels=channels, user=user,
        tasks=tasks, db_url=url,
    )


def _client(ctx, user=None):
    app = FastAPI()
    app.include_router(user_workshop_api.create_router())
    app.dependency_overrides[require_portal_user] = (
        (lambda: user) if user is not None else (lambda: ctx.user)
    )
    return TestClient(app)


def _good_result(url: str = "/images/tasks/result-1.png"):
    return {
        "created": 1,
        "data": [{"url": url, "width": 16, "height": 12}],
        "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
    }


def _default_handler(payload):
    return _good_result()


def _set_handler(monkeypatch, handler):
    monkeypatch.setattr(
        creative_invocation_service,
        "handler_for",
        lambda operation, **kwargs: handler,
    )


def _wait_for_task(client, task_id: str, *, timeout: float = 8.0):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        response = client.get(f"/api/user/workshop/tasks/{task_id}")
        assert response.status_code == 200, response.text
        last = response.json()["task"]
        if last["status"] in {"succeeded", "failed"}:
            return last
        time.sleep(0.02)
    raise AssertionError(f"task did not finish: {last}")


def _submit(client, prompt: str = "一只在沙发上的猫", **overrides):
    body = {"model": "gpt-image-2", "prompt": prompt, "n": 1, "quality": "auto"}
    body.update(overrides)
    return client.post("/api/user/workshop/tasks", json=body)


def _required_task_keys():
    return {
        "id", "kind", "status", "model", "prompt", "created_at", "updated_at",
        "result", "error", "error_code", "call_id", "retryable",
    }


def test_create_task_goes_queued_running_succeeded_with_shared_core(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    client = _client(ctx)
    started = threading.Event()
    release = threading.Event()

    def handler(payload):
        started.set()
        assert release.wait(5)
        return _good_result()

    _set_handler(monkeypatch, handler)
    logged_calls = []
    original_logged_call = user_workshop_api.LoggedCall

    class CapturingLoggedCall(original_logged_call):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            logged_calls.append(self)

    monkeypatch.setattr(user_workshop_api, "LoggedCall", CapturingLoggedCall)
    before_balance = ctx.billing.wallet(ctx.user["id"])["balance_cents"]
    created_response = _submit(client)
    assert created_response.status_code == 202, created_response.text
    created = created_response.json()["task"]
    assert created["status"] == "queued"
    assert created["kind"] == "image.generate"
    assert created["model"] == "gpt-image-2"
    assert created["prompt"] == "一只在沙发上的猫"
    assert _required_task_keys() <= set(created)
    assert created["result"] is None and created["error"] == ""
    assert created["retryable"] is False
    assert created["call_id"]

    assert started.wait(5), "background worker did not start"
    running = client.get(f"/api/user/workshop/tasks/{created['id']}").json()["task"]
    assert running["status"] == "running"
    assert running["started_at"] and not running["finished_at"]
    filtered = client.get(
        "/api/user/workshop/tasks", params={"status": "running"}
    ).json()
    assert [item["id"] for item in filtered["items"]] == [created["id"]]

    release.set()
    done = _wait_for_task(client, created["id"])
    assert done["status"] == "succeeded"
    assert done["result"] == _good_result()
    assert done["error"] == "" and done["error_code"] == ""
    assert done["finished_at"]
    assert done["retryable"] is False
    # The task call_id is the same LoggedCall id used for billing/logging.
    assert [item.call_id for item in logged_calls] == [done["call_id"]]
    after_balance = ctx.billing.wallet(ctx.user["id"])["balance_cents"]
    assert after_balance < before_balance

    page = client.get("/api/user/workshop/tasks").json()
    assert page["total"] == 1 and len(page["items"]) == 1
    listed = page["items"][0]
    assert _required_task_keys() <= set(listed)
    assert listed["result"] == _good_result()
    assert listed["call_id"] == done["call_id"]


def test_failed_task_can_retry_to_success_and_retry_is_idempotent(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    client = _client(ctx)
    calls: list[str] = []

    def handler(payload):
        calls.append(str(payload.get("prompt")))
        if len(calls) == 1:
            raise HTTPException(
                status_code=503,
                detail={"error": "secret upstream body DoNotLeak", "code": "upstream_rate_limited"},
            )
        return _good_result("/images/tasks/retried.png")

    _set_handler(monkeypatch, handler)
    original = _submit(client, "第一次会失败").json()["task"]
    failed = _wait_for_task(client, original["id"])
    assert failed["status"] == "failed"
    assert failed["error_code"] == "upstream_rate_limited"
    assert "繁忙" in failed["error"]
    assert "secret" not in json.dumps(failed, ensure_ascii=False)
    assert "DoNotLeak" not in json.dumps(failed, ensure_ascii=False)
    assert failed["result"] is None and failed["retryable"] is True

    retried = client.post(f"/api/user/workshop/tasks/{original['id']}/retry")
    assert retried.status_code == 202, retried.text
    child = retried.json()["task"]
    assert child["id"] != original["id"]
    assert child["retry_of"] == original["id"]
    assert child["status"] == "queued"
    assert child["prompt"] == "第一次会失败"
    succeeded = _wait_for_task(client, child["id"])
    assert succeeded["status"] == "succeeded"
    assert succeeded["result"]["data"][0]["url"] == "/images/tasks/retried.png"
    assert len(calls) == 2

    # Original stays failed and a repeated retry click returns the same child (no new run/charge).
    after_success = ctx.billing.wallet(ctx.user["id"])["balance_cents"]
    before_records = len(ctx.billing.billing_records(ctx.user["id"]))
    repeat = client.post(f"/api/user/workshop/tasks/{original['id']}/retry")
    assert repeat.status_code == 200, repeat.text
    assert repeat.json()["task"]["id"] == child["id"]
    assert ctx.billing.wallet(ctx.user["id"])["balance_cents"] == after_success
    assert len(ctx.billing.billing_records(ctx.user["id"])) == before_records
    assert client.get("/api/user/workshop/tasks").json()["total"] == 2

    # A succeeded task is not retryable.
    not_retryable = client.post(f"/api/user/workshop/tasks/{child['id']}/retry")
    assert not_retryable.status_code == 400
    assert not_retryable.json()["detail"]["code"] == "task_not_retryable"


def test_task_list_pagination_status_and_order(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    client = _client(ctx)
    created_ids: list[str] = []
    for index in range(3):
        # keep created_ns strictly increasing even on a coarse clock
        time.sleep(0.002)
        response = _submit(client, f"分页任务 {index}")
        assert response.status_code == 202, response.text
        created_ids.append(response.json()["task"]["id"])
    for task_id in created_ids:
        assert _wait_for_task(client, task_id)["status"] == "succeeded"

    page = client.get("/api/user/workshop/tasks", params={"limit": 2, "offset": 0}).json()
    assert page["total"] == 3 and page["limit"] == 2 and page["offset"] == 0
    assert [item["id"] for item in page["items"]] == list(reversed(created_ids))[:2]
    page2 = client.get("/api/user/workshop/tasks", params={"limit": 2, "offset": 2}).json()
    assert [item["id"] for item in page2["items"]] == [created_ids[0]]
    assert page2["total"] == 3

    succeeded = client.get("/api/user/workshop/tasks", params={"status": "succeeded"}).json()
    assert succeeded["total"] == 3
    failed = client.get("/api/user/workshop/tasks", params={"status": "failed"}).json()
    assert failed["total"] == 0
    bad = client.get("/api/user/workshop/tasks", params={"status": "bogus"})
    assert bad.status_code == 400
    assert bad.json()["detail"]["code"] == "invalid_task_status"
    too_large = client.get("/api/user/workshop/tasks", params={"limit": 101})
    assert too_large.status_code == 422


def test_task_auth_csrf_and_owner_isolation(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    client_a = _client(ctx)
    created = _submit(client_a).json()["task"]
    assert _wait_for_task(client_a, created["id"])["status"] == "succeeded"

    # Another cookie user cannot read or retry A's task.
    other, pending = ctx.portal.register_user("task-other@example.test", "secret-123")
    assert not pending
    client_b = _client(ctx, user=other)
    assert client_b.get("/api/user/workshop/tasks").json()["total"] == 0
    assert client_b.get(f"/api/user/workshop/tasks/{created['id']}").status_code == 404
    assert client_b.post(f"/api/user/workshop/tasks/{created['id']}/retry").status_code == 404

    # Real cookie dependency: 401 without a session; 403 on POST without CSRF; GET needs no CSRF.
    app = FastAPI()
    app.include_router(user_workshop_api.create_router())
    anonymous = TestClient(app)
    assert anonymous.get("/api/user/workshop/tasks").status_code == 401
    assert anonymous.post("/api/user/workshop/tasks", json={"prompt": "x"}).status_code == 401
    token, csrf_token, _ttl = ctx.portal.create_session(ctx.user["id"])
    authed = TestClient(app)
    authed.cookies.set(SESSION_COOKIE_NAME, token)
    assert authed.get("/api/user/workshop/tasks").status_code == 200
    no_csrf = authed.post("/api/user/workshop/tasks", json={"prompt": "需要 CSRF"})
    assert no_csrf.status_code == 403
    ok = authed.post(
        "/api/user/workshop/tasks",
        json={"prompt": "带 CSRF 的异步任务"},
        headers={CSRF_HEADER_NAME: csrf_token},
    )
    assert ok.status_code == 202, ok.text


def test_worker_exceptions_are_sanitized(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    client = _client(ctx)

    def crashing(payload):
        raise RuntimeError("TOP-SECRET traceback password=abc stack line 42")

    _set_handler(monkeypatch, crashing)
    task = _submit(client, "异常不泄露").json()["task"]
    failed = _wait_for_task(client, task["id"])
    assert failed["status"] == "failed"
    assert failed["error"] == TASK_INTERNAL_ERROR
    # LoggedCall converts unexpected handler exceptions into a JSONResponse
    # with the existing image failure code; the task keeps that machine code.
    assert failed["error_code"] == "internal_error"
    serialized = json.dumps(failed, ensure_ascii=False)
    assert "TOP-SECRET" not in serialized and "traceback" not in serialized
    assert "RuntimeError" not in serialized

    def bad_gateway(payload):
        raise HTTPException(
            status_code=502,
            detail={"error": "TOP-SECRET upstream body", "code": "upstream_error"},
        )

    _set_handler(monkeypatch, bad_gateway)
    task2 = _submit(client, "上游错误也不泄露").json()["task"]
    failed2 = _wait_for_task(client, task2["id"])
    assert failed2["status"] == "failed"
    assert failed2["error_code"] == "upstream_error"
    assert "TOP-SECRET" not in json.dumps(failed2, ensure_ascii=False)
    assert failed2["error"] == "上游生成失败，请稍后重试"


def test_task_result_is_bounded_and_keeps_local_url(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    client = _client(ctx)

    async def huge_runner(**kwargs):
        return {
            "created": 1,
            "data": [{
                "url": "/images/tasks/huge.png",
                "b64_json": "A" * 1_200_000,
                "width": 32,
                "height": 24,
            }],
            "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
        }

    monkeypatch.setattr(user_workshop_api, "run_workshop_generate_core", huge_runner)
    task = _submit(client, "超大结果测试").json()["task"]
    done = _wait_for_task(client, task["id"])
    assert done["status"] == "succeeded", done.get("error")
    result = done["result"]
    assert result["data"][0]["url"] == "/images/tasks/huge.png"
    assert "b64_json" not in result["data"][0]
    assert len(json.dumps(result, ensure_ascii=False).encode("utf-8")) <= MAX_TASK_RESULT_BYTES

    huge_request = {
        "model": "gpt-image-2", "prompt": "x" * 950_000, "n": 1,
        "size": None, "quality": "auto", "base_url": "https://example.test",
    }
    with pytest.raises(CreativeTaskError) as info:
        ctx.tasks.create_task(ctx.user["id"], huge_request)
    assert info.value.code == "task_request_too_large"


def test_restart_stale_queued_and_running_become_retryable_failed(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    now = beijing_now_str()
    stale_ids = []
    with ctx.billing.Session() as db:
        for index, status_value in enumerate(("queued", "running")):
            task_id = f"stale-{index}-{uuid.uuid4().hex[:12]}"
            stale_ids.append(task_id)
            request = {
                "model": "gpt-image-2", "prompt": f"旧任务 {index}", "n": 1,
                "size": None, "quality": "auto", "base_url": "https://example.test",
            }
            db.add(CreativeTaskModel(
                id=task_id, user_id=ctx.user["id"], kind="image.generate",
                status=status_value,
                request_json=json.dumps(request, ensure_ascii=False),
                request_key="", call_id=uuid.uuid4().hex[:16],
                created_ns=time.time_ns() + index, created_at=now, updated_at=now,
                started_at=now if status_value == "running" else "",
            ))
        db.commit()

    # A new service instance represents a fresh process: no active background ids.
    fresh = CreativeTaskService(max_workers=1)
    _SERVICES.append(fresh)
    page = fresh.list_tasks(ctx.user["id"])
    assert page["total"] == 2
    for item in page["items"]:
        assert item["status"] == "failed"
        assert item["error"] == TASK_STALE_ERROR
        assert item["error_code"] == TASK_STALE_ERROR_CODE
        assert item["retryable"] is True
        assert item["finished_at"]

    assert fresh.recover_stale_tasks() == 0
    # retry after recovery is allowed and uses the current request base_url
    child, created = fresh.retry_task(
        ctx.user["id"], stale_ids[0], base_url="https://workshop.example.test"
    )
    assert created is True
    deadline = time.monotonic() + 8
    final = None
    while time.monotonic() < deadline:
        final = fresh.get_task(ctx.user["id"], child["id"])
        if final and final["status"] in {"succeeded", "failed"}:
            break
        time.sleep(0.02)
    assert final and final["status"] == "succeeded", final


def test_duplicate_inflight_submit_coalesces_and_concurrency_cap(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch, max_workers=1)
    client = _client(ctx)
    started = threading.Event()
    release = threading.Event()
    guard = threading.Lock()
    active = 0
    max_active = 0
    call_count = 0

    def handler(payload):
        nonlocal active, max_active, call_count
        with guard:
            active += 1
            max_active = max(max_active, active)
            call_count += 1
            this_call = call_count
        try:
            if this_call == 1:
                started.set()
                assert release.wait(5)
            return _good_result()
        finally:
            with guard:
                active -= 1

    _set_handler(monkeypatch, handler)
    first = _submit(client, "完全相同的请求").json()["task"]
    assert started.wait(5)
    duplicate = _submit(client, "完全相同的请求")
    assert duplicate.status_code == 200, duplicate.text
    assert duplicate.json()["task"]["id"] == first["id"]
    assert client.get("/api/user/workshop/tasks").json()["total"] == 1

    second = _submit(client, "另一个不同请求").json()["task"]
    assert second["id"] != first["id"]
    snapshot = client.get("/api/user/workshop/tasks").json()["items"]
    statuses = {item["id"]: item["status"] for item in snapshot}
    assert statuses[first["id"]] == "running"
    assert statuses[second["id"]] == "queued"
    assert max_active == 1

    release.set()
    assert _wait_for_task(client, first["id"])["status"] == "succeeded"
    assert _wait_for_task(client, second["id"])["status"] == "succeeded"
    assert max_active == 1

    # Once terminal, submitting the same body is an intentional new generation.
    again = _submit(client, "完全相同的请求")
    assert again.status_code == 202, again.text
    assert again.json()["task"]["id"] != first["id"]
    assert _wait_for_task(client, again.json()["task"]["id"])["status"] == "succeeded"
    assert client.get("/api/user/workshop/tasks").json()["total"] == 3


def test_sync_generate_still_works_and_does_not_create_a_task(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    client = _client(ctx)
    response = client.post(
        "/api/user/workshop/generate",
        json={"model": "gpt-image-2", "prompt": "同步接口回归", "n": 1, "quality": "auto"},
    )
    assert response.status_code == 200, response.text
    assert response.json() == _good_result()
    assert client.get("/api/user/workshop/tasks").json()["total"] == 0


def test_invalid_task_submit_uses_sync_generate_validation(tmp_path, monkeypatch):
    ctx = _setup(tmp_path, monkeypatch)
    client = _client(ctx)
    missing = client.post("/api/user/workshop/tasks", json={"model": "gpt-image-2", "prompt": "   "})
    assert missing.status_code == 400
    assert missing.json()["detail"]["error"] == "请输入提示词"
    wrong_model = client.post(
        "/api/user/workshop/tasks", json={"model": "gpt-6", "prompt": "一只猫"}
    )
    assert wrong_model.status_code == 422
    assert wrong_model.json()["detail"]["code"] == "operation_not_supported"
    assert client.get("/api/user/workshop/tasks").json()["total"] == 0


def test_client_request_id_persists_across_service_instances_and_isolates_owner(
    tmp_path, monkeypatch
):
    ctx = _setup(tmp_path, monkeypatch)
    client = _client(ctx)
    request = {
        "model": "gpt-image-2", "prompt": "跨实例幂等", "n": 1,
        "size": None, "quality": "auto", "base_url": "",
        "client_request_id": "task-idem-0001",
    }
    task, created = ctx.tasks.create_task(ctx.user["id"], request)
    assert created is True
    assert _wait_for_task(client, task["id"])["status"] == "succeeded"
    assert ctx.tasks.get_task_by_client_request_id(
        ctx.user["id"], "task-idem-0001"
    )["id"] == task["id"]
    assert ctx.tasks.list_tasks(ctx.user["id"])["total"] == 1

    # A fresh instance stands in for a restarted process: the key lives in the
    # task request JSON / deterministic task id, not in process memory.
    fresh = CreativeTaskService(max_workers=1)
    _SERVICES.append(fresh)
    replay, created_again = fresh.create_task(ctx.user["id"], request)
    assert created_again is False
    assert replay["id"] == task["id"]
    assert fresh.list_tasks(ctx.user["id"])["total"] == 1

    # The same key under another owner is independent and never reuses the row.
    other, pending = ctx.portal.register_user("task-idem-other@example.test", "secret-123")
    assert not pending
    other_task, other_created = fresh.create_task(other["id"], request)
    assert other_created is True
    assert other_task["id"] != task["id"]
    assert fresh.list_tasks(ctx.user["id"])["total"] == 1
    assert fresh.list_tasks(other["id"])["total"] == 1


def test_client_request_id_binds_to_inflight_task_and_survives_terminal(
    tmp_path, monkeypatch
):
    ctx = _setup(tmp_path, monkeypatch, max_workers=2)
    client = _client(ctx)
    started = threading.Event()
    release = threading.Event()

    def handler(payload):
        started.set()
        assert release.wait(5)
        return _good_result("/images/tasks/alias-bound.png")

    _set_handler(monkeypatch, handler)
    base = {
        "model": "gpt-image-2", "prompt": "在途别名绑定", "n": 1,
        "size": None, "quality": "auto", "base_url": "",
    }
    first, created = ctx.tasks.create_task(ctx.user["id"], base)
    assert created is True
    assert started.wait(5)
    # No-id in-flight task: the id coalesces and is recorded as an alias.
    merged, merged_created = ctx.tasks.create_task(
        ctx.user["id"], dict(base, client_request_id="alias_req_0001")
    )
    assert merged_created is False
    assert merged["id"] == first["id"]
    with ctx.tasks._session() as db:
        row = db.get(CreativeTaskModel, first["id"])
        stored = json.loads(row.request_json)
        assert stored["client_request_ids"] == ["alias_req_0001"]
        assert "client_request_id" not in stored

    release.set()
    assert _wait_for_task(client, first["id"])["status"] == "succeeded"
    assert len(ctx.billing.billing_records(ctx.user["id"])) == 1

    fresh = CreativeTaskService(max_workers=1)
    _SERVICES.append(fresh)
    assert fresh.get_task_by_client_request_id(
        ctx.user["id"], "alias_req_0001"
    )["id"] == first["id"]
    # create_task's own alias fallback (not just the MCP-side lookup) returns
    # the original task after the terminal state.
    replay, replay_created = fresh.create_task(
        ctx.user["id"], dict(base, client_request_id="alias_req_0001")
    )
    assert replay_created is False
    assert replay["id"] == first["id"]
    assert fresh.list_tasks(ctx.user["id"])["total"] == 1
    assert len(ctx.billing.billing_records(ctx.user["id"])) == 1
    # LIKE wildcards in a non-matching id never resolve to the alias row.
    assert fresh.get_task_by_client_request_id(
        ctx.user["id"], "aliasXreqX0001"
    ) is None


def test_inflight_alias_select_row_lock_is_pg_only_and_wired(tmp_path, monkeypatch):
    from sqlalchemy.dialects import postgresql, sqlite

    import services.creative_task_service as creative_task_module

    locked = creative_task_module._inflight_task_select(
        "user-1", "request-key", for_update=True
    )
    locked_pg = str(locked.compile(dialect=postgresql.dialect()))
    assert "FOR UPDATE" in locked_pg
    assert "portal_creative_tasks" in locked_pg
    locked_sqlite = str(locked.compile(dialect=sqlite.dialect()))
    assert "FOR UPDATE" not in locked_sqlite
    unlocked_pg = str(
        creative_task_module._inflight_task_select(
            "user-1", "request-key"
        ).compile(dialect=postgresql.dialect())
    )
    assert "FOR UPDATE" not in unlocked_pg

    class _EmptyResult:
        def scalars(self):
            return self

        def all(self):
            return []

    class _FakeDb:
        def __init__(self):
            self.statements = []

        def execute(self, statement):
            self.statements.append(statement)
            return _EmptyResult()

    fake_db = _FakeDb()
    creative_task_module.CreativeTaskService._find_task_by_client_request_alias(
        fake_db, "user-1", "request-key", for_update=True
    )
    alias_pg = str(fake_db.statements[0].compile(dialect=postgresql.dialect()))
    assert "FOR UPDATE" in alias_pg

    ctx = _setup(tmp_path, monkeypatch)
    client = _client(ctx)
    started = threading.Event()
    release = threading.Event()

    def handler(payload):
        started.set()
        assert release.wait(5)
        return _good_result()

    _set_handler(monkeypatch, handler)
    call_flags: list[bool] = []
    original = creative_task_module._inflight_task_select

    def spy(uid, request_key, *, for_update=False):
        call_flags.append(bool(for_update))
        return original(uid, request_key, for_update=for_update)

    monkeypatch.setattr(creative_task_module, "_inflight_task_select", spy)
    base = {
        "model": "gpt-image-2", "prompt": "行锁接线", "n": 1,
        "size": None, "quality": "auto", "base_url": "",
    }
    first, created = ctx.tasks.create_task(ctx.user["id"], base)
    assert created is True
    assert started.wait(5)
    second, _second_created = ctx.tasks.create_task(
        ctx.user["id"], dict(base, client_request_id="lock-req-0001")
    )
    assert second["id"] == first["id"]
    # The id-less path does not mutate request_json and stays unlocked; the
    # alias-coalescing path requests the row lock.
    assert call_flags == [False, True]
    release.set()
    assert _wait_for_task(client, first["id"])["status"] == "succeeded"
