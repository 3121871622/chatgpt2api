"""Canvas MCP HTTP bridge: owner auth, JSON-RPC round trip, isolation, uploads."""
from __future__ import annotations

import base64
import json
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import api.user_canvas_mcp as mcp_api
import api.user_workshop as workshop_api
import services.user_billing_service as billing_module
import services.user_canvas_mcp_service as mcp_service_module
import services.user_portal_service as portal_module
from services.auth_service import auth_service
from services.creative_invocation_service import creative_invocation_service
from services.creative_task_service import CreativeTaskError, CreativeTaskService
from services.model_channel_service import ModelChannelService
from services.user_creative_state_service import (
    CreativeStateConflictError,
    UserCreativeStateService,
)
from services.user_billing_service import UserBillingService
from services.user_portal_service import UserPortalService

MCP_PATH = "/api/user/canvas/mcp"
_CREATIVE_TASK_SERVICES: list[CreativeTaskService] = []


@pytest.fixture(autouse=True)
def _shutdown_creative_task_services():
    yield
    while _CREATIVE_TASK_SERVICES:
        service = _CREATIVE_TASK_SERVICES.pop()
        try:
            service.shutdown(wait=True)
        except Exception:
            pass


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_url = f"sqlite:///{(tmp_path / 'canvas-mcp.db').as_posix()}"
    portal = UserPortalService(
        data_dir=tmp_path, database_url=db_url, password_iterations=10_000
    )
    state = UserCreativeStateService(db_url)
    monkeypatch.setattr(portal_module, "user_portal_service", portal)
    monkeypatch.setattr(mcp_api, "user_portal_service", portal)
    monkeypatch.setattr(mcp_service_module, "user_creative_state_service", state)
    mcp_api.reset_rate_limits()
    app = FastAPI()
    app.include_router(mcp_api.create_router())
    created_keys: list[tuple[str, str]] = []

    def make_user(prefix: str, *, owner: bool = True):
        email = f"{prefix}-{uuid.uuid4().hex[:8]}@example.test"
        user, pending = portal.register_user(email, "secret-123")
        assert not pending
        key, raw_key = auth_service.create_key(
            role="user",
            name=f"canvas-mcp-{uuid.uuid4().hex[:8]}",
            owner_user_id=user["id"] if owner else "",
        )
        created_keys.append((str(key["id"]), "user"))
        return user, raw_key

    yield SimpleNamespace(
        portal=portal,
        state=state,
        app=app,
        client=TestClient(app),
        make_user=make_user,
        monkeypatch=monkeypatch,
        created_keys=created_keys,
        db_url=db_url,
    )
    for key_id, role in created_keys:
        auth_service.delete_key(key_id, role=role)
    mcp_api.reset_rate_limits()


def _post(client, raw_key: str | None, body: object):
    headers = {"Authorization": f"Bearer {raw_key}"} if raw_key else {}
    return client.post(MCP_PATH, json=body, headers=headers)


def _rpc(client, raw_key: str | None, method: str, params: dict | None = None, request_id: int = 1):
    payload: dict = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        payload["params"] = params
    return _post(client, raw_key, payload)


def _call(client, raw_key: str, name: str, arguments: dict | None = None):
    response = _rpc(client, raw_key, "tools/call", {"name": name, "arguments": arguments or {}}, 3)
    assert response.status_code == 200, response.text
    body = response.json()
    assert "result" in body, body
    result = body["result"]
    if result.get("isError"):
        return result, None
    return result, json.loads(result["content"][0]["text"])


def _error_code(result: dict) -> str:
    return str(((result.get("structuredContent") or {}).get("error") or {}).get("code") or "")


def test_canvas_mcp_requires_owner_bound_user_key(env):
    client = env.client
    assert client.post(MCP_PATH, json={}).status_code == 401
    _user, raw = env.make_user("mcp-auth")
    ok = _rpc(client, raw, "initialize", {"protocolVersion": "2025-03-26"})
    assert ok.status_code == 200
    result = ok.json()["result"]
    assert result["serverInfo"]["name"] == "qingmeng-canvas"
    # serverInfo.version is read from VERSION at request time, never hard-coded.
    version_file = Path(__file__).resolve().parents[1] / "VERSION"
    assert result["serverInfo"]["version"] == version_file.read_text(encoding="utf-8").strip()
    assert result["protocolVersion"] == "2025-03-26"
    assert result["capabilities"]["tools"]["listChanged"] is False

    # Legacy user keys have no owner_user_id and admin keys are never a portal owner.
    _owner, unowned = env.make_user("mcp-legacy", owner=False)
    assert _rpc(client, unowned, "initialize", {}).status_code == 403
    admin_key, admin_raw = auth_service.create_key(role="admin", name=f"mcp-admin-{uuid.uuid4().hex[:8]}")
    env.created_keys.append((str(admin_key["id"]), "admin"))
    assert _rpc(client, admin_raw, "initialize", {}).status_code == 403

    # Disabled keys stop working immediately.
    key_raw = raw
    assert auth_service.update_key(env.created_keys[0][0], {"enabled": False}, role="user") is not None
    assert _rpc(client, key_raw, "ping").status_code == 401


def test_canvas_mcp_tool_round_trip_and_owner_isolation(env):
    user, raw = env.make_user("mcp-roundtrip")
    other, other_raw = env.make_user("mcp-other")
    client = env.client

    listed = _rpc(client, raw, "tools/list")
    tools = {tool["name"]: tool for tool in listed.json()["result"]["tools"]}
    names = set(tools)
    assert names == {
        "list_canvases", "read_canvas", "create_canvas", "create_node",
        "update_canvas", "update_node", "connect_nodes", "delete_node",
        "group_nodes", "ungroup_nodes", "upload_reference",
        "list_image_models", "generate_image", "get_generation_task",
        "list_generation_tasks", "apply_generation_result", "get_wallet",
    }
    assert len(tools) == 17
    update_schema = tools["update_canvas"]["inputSchema"]
    assert update_schema["required"] == ["canvas_id", "base_revision"]
    assert update_schema["properties"]["background_mode"]["enum"] == ["dots", "lines", "blank"]
    assert tools["group_nodes"]["inputSchema"]["properties"]["node_ids"]["minItems"] == 2
    assert tools["ungroup_nodes"]["inputSchema"]["required"] == ["canvas_id", "group_ids"]
    generate_schema = tools["generate_image"]["inputSchema"]
    assert generate_schema["required"] == ["prompt", "confirm"]
    assert generate_schema["properties"]["confirm"]["enum"] == [True]
    assert generate_schema["properties"]["n"]["minimum"] == 1
    assert generate_schema["properties"]["n"]["maximum"] == 4
    assert tools["list_image_models"]["inputSchema"]["properties"] == {}
    assert tools["get_generation_task"]["inputSchema"]["required"] == ["task_id"]
    list_tasks_schema = tools["list_generation_tasks"]["inputSchema"]
    assert list_tasks_schema["properties"]["limit"]["minimum"] == 1
    assert list_tasks_schema["properties"]["limit"]["maximum"] == 50
    assert list_tasks_schema["properties"]["limit"]["default"] == 20
    assert list_tasks_schema["properties"]["offset"]["minimum"] == 0
    assert tools["list_generation_tasks"]["inputSchema"]["additionalProperties"] is False
    generate_props = generate_schema["properties"]
    assert generate_props["client_request_id"]["minLength"] == 8
    assert generate_props["client_request_id"]["maxLength"] == 128
    assert "client_request_id" not in generate_schema["required"]
    apply_schema = tools["apply_generation_result"]["inputSchema"]
    assert apply_schema["required"] == ["canvas_id", "node_id", "task_id", "base_revision"]
    assert apply_schema["properties"]["base_revision"]["minimum"] == 0
    assert tools["get_wallet"]["inputSchema"]["properties"] == {}

    result, data = _call(client, raw, "list_canvases")
    assert data == {"revision": 0, "canvases": []}

    result, created_canvas = _call(client, raw, "create_canvas", {"title": "MCP 测试画布"})
    canvas_id = created_canvas["canvas"]["id"]
    assert created_canvas["revision"] == 1

    result, created_text = _call(client, raw, "create_node", {
        "canvas_id": canvas_id, "type": "text", "title": "来自 MCP",
        "content": "hello canvas", "x": 111, "y": 222,
    })
    text_id = created_text["node"]["id"]
    assert created_text["node"]["metadata"]["content"] == "hello canvas"

    result, created_image = _call(client, raw, "create_node", {
        "canvas_id": canvas_id, "type": "image", "image_url": "/images/2026/12/29/ref.png",
        "title": "参考图",
    })
    image_id = created_image["node"]["id"]
    assert created_image["node"]["metadata"]["images"][0]["url"].startswith("/images/")

    result, updated = _call(client, raw, "update_node", {
        "canvas_id": canvas_id, "node_id": text_id, "content": "已被 MCP 更新",
        "title": "MCP 文本节点", "x": 333,
    })
    assert updated["node"]["metadata"]["content"] == "已被 MCP 更新"
    assert updated["node"]["position"]["x"] == 333

    result, connected = _call(client, raw, "connect_nodes", {
        "canvas_id": canvas_id, "from_node_id": text_id, "to_node_id": image_id,
    })
    assert connected["created"] is True
    again, connected_again = _call(client, raw, "connect_nodes", {
        "canvas_id": canvas_id, "from_node_id": text_id, "to_node_id": image_id,
    })
    assert connected_again["created"] is False

    result, read = _call(client, raw, "read_canvas", {"canvas_id": canvas_id})
    assert len(read["canvas"]["nodes"]) == 2
    assert len(read["canvas"]["connections"]) == 1
    assert read["revision"] == 5

    result, listing = _call(client, raw, "list_canvases")
    assert listing["canvases"][0]["node_count"] == 2
    assert listing["canvases"][0]["connection_count"] == 1

    # Another owner's key cannot read the canvas id.
    err, _ = _call(client, other_raw, "read_canvas", {"canvas_id": canvas_id})
    assert err["isError"] is True
    assert "未找到画布" in err["content"][0]["text"]

    # Remote URLs are never accepted as image sources.
    err, _ = _call(client, raw, "create_node", {
        "canvas_id": canvas_id, "type": "image", "image_url": "https://evil.example/pic.png",
    })
    assert err["isError"] is True
    _result, read_after_bad = _call(client, raw, "read_canvas", {"canvas_id": canvas_id})
    assert len(read_after_bad["canvas"]["nodes"]) == 2

    # Delete cleans the incident edge.
    _result, deleted = _call(client, raw, "delete_node", {"canvas_id": canvas_id, "node_id": text_id})
    assert deleted["removed_connections"] == 1
    _result, after_delete = _call(client, raw, "read_canvas", {"canvas_id": canvas_id})
    assert len(after_delete["canvas"]["nodes"]) == 1
    assert after_delete["canvas"]["connections"] == []


def test_canvas_mcp_upload_reference_and_conflict_errors(env):
    user, raw = env.make_user("mcp-upload")
    client = env.client
    _result, created = _call(client, raw, "create_canvas", {"title": "上传"})
    canvas_id = created["canvas"]["id"]
    seen: dict = {}

    def fake_upload(*, owner_uid, image_data, filename, base_url):
        seen.update(owner_uid=owner_uid, bytes=image_data, filename=filename, base_url=base_url)
        return {"created": 1, "url": "/images/2026/12/29/mcp-ref.png", "width": 2, "height": 2, "mime_type": "image/png"}

    env.monkeypatch.setattr(workshop_api, "_run_user_upload", fake_upload)
    payload = base64.b64encode(b"fake-image-bytes").decode("ascii")
    result, uploaded = _call(client, raw, "upload_reference", {"filename": "ref.png", "data_base64": payload})
    assert uploaded["url"].endswith("/mcp-ref.png")
    assert seen["filename"] == "ref.png"
    assert seen["bytes"] == b"fake-image-bytes"
    assert seen["owner_uid"] == user["id"]

    err, _ = _call(client, raw, "upload_reference", {"data_base64": "%%%not-base64%%%"})
    assert err["isError"] is True

    # Attach the uploaded local URL as a reference and reuse an image URL.
    _result, node = _call(client, raw, "create_node", {"canvas_id": canvas_id, "type": "text", "content": "x"})
    node_id = node["node"]["id"]
    result, updated = _call(client, raw, "update_node", {
        "canvas_id": canvas_id, "node_id": node_id, "reference_url": uploaded["url"],
    })
    assert updated["node"]["metadata"]["referenceUrls"] == [uploaded["url"]]

    # Simulate a browser save racing the tool's read: the bridge must not clobber it.
    def raise_conflict(*_args, **_kwargs):
        raise CreativeStateConflictError("conflict")

    env.monkeypatch.setattr(env.state, "save", raise_conflict)
    err, _ = _call(client, raw, "update_node", {"canvas_id": canvas_id, "node_id": node_id, "title": "冲突"})
    assert err["isError"] is True
    assert "重新 read_canvas" in err["content"][0]["text"]
    assert _error_code(err) == "state_conflict"


def test_canvas_mcp_jsonrpc_errors_and_rate_limit(env):
    _user, raw = env.make_user("mcp-rpc")
    client = env.client

    initialized = _post(client, raw, {"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert initialized.status_code == 200
    notifications = _post(client, raw, {"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert notifications.status_code == 202
    assert notifications.content == b""

    missing = _rpc(client, raw, "not-a-method")
    assert missing.json()["error"]["code"] == -32601
    bad = _rpc(client, raw, "tools/call", {"name": "missing-tool", "arguments": {}})
    assert bad.json()["result"]["isError"] is True
    assert "未知工具" in bad.json()["result"]["content"][0]["text"]
    malformed = client.post(MCP_PATH, content=b"{bad json", headers={"Authorization": f"Bearer {raw}", "Content-Type": "application/json"})
    assert malformed.status_code == 400
    assert malformed.json()["error"]["code"] == -32700

    env.monkeypatch.setenv("QINGMENG_CANVAS_MCP_RATE_LIMIT", "1")
    mcp_api.reset_rate_limits()
    assert _rpc(client, raw, "ping").status_code == 200
    limited = _rpc(client, raw, "ping")
    assert limited.status_code == 429
    assert limited.json()["detail"]["code"] == "mcp_rate_limited"


def test_canvas_mcp_batch_rate_limit_and_request_body_cap(env):
    _user, raw = env.make_user("mcp-batch-rate")
    env.monkeypatch.setenv("QINGMENG_CANVAS_MCP_RATE_LIMIT", "1")
    mcp_api.reset_rate_limits()
    batch = [{"jsonrpc": "2.0", "id": i, "method": "ping"} for i in (1, 2)]
    limited = env.client.post(
        MCP_PATH, json=batch, headers={"Authorization": f"Bearer {raw}"}
    )
    assert limited.status_code == 429
    assert limited.json()["detail"]["code"] == "mcp_rate_limited"

    mcp_api.reset_rate_limits()
    env.monkeypatch.setenv("QINGMENG_CANVAS_MCP_RATE_LIMIT", "120")
    env.monkeypatch.setenv("QINGMENG_CANVAS_MCP_MAX_REQUEST_BYTES", "1024")
    too_big = {"jsonrpc": "2.0", "id": 1, "method": "ping", "padding": "x" * 2000}
    rejected = env.client.post(
        MCP_PATH, json=too_big, headers={"Authorization": f"Bearer {raw}"}
    )
    assert rejected.status_code == 413
    assert rejected.json()["error"]["code"] == -32600


def test_canvas_mcp_rate_limit_prune_is_throttled(env):
    user, raw = env.make_user("mcp-prune")
    client = env.client
    now = time.monotonic()
    with mcp_api._rate_lock:
        mcp_api._rate_calls.clear()
        mcp_api._rate_last_prune = now
        for index in range(1100):
            mcp_api._rate_calls[f"stale-user-{index}"] = deque([now - 120.0])
    # With >1024 buckets the periodic sweep must not run on every request.
    assert _rpc(client, raw, "ping").status_code == 200
    assert _rpc(client, raw, "ping").status_code == 200
    with mcp_api._rate_lock:
        assert len(mcp_api._rate_calls) == 1101
        assert mcp_api._rate_last_prune == now
    # Once the interval elapsed, the next request sweeps the expired buckets.
    mcp_api._rate_last_prune = now - mcp_api.RATE_LIMIT_PRUNE_INTERVAL_SECONDS - 1.0
    assert _rpc(client, raw, "ping").status_code == 200
    with mcp_api._rate_lock:
        assert set(mcp_api._rate_calls) == {user["id"]}
        assert len(mcp_api._rate_calls[user["id"]]) == 3


def test_canvas_mcp_rejects_oversized_content_length_before_reading(env):
    _user, raw = env.make_user("mcp-content-length")
    client = env.client
    payload = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    # Tiny valid body, invented oversized Content-Length: only the header
    # precheck can reject this (a streaming-only cap would parse it normally).
    rejected = client.post(
        MCP_PATH,
        json=payload,
        headers={
            "Authorization": f"Bearer {raw}",
            "Content-Length": str(mcp_api.DEFAULT_MAX_REQUEST_BYTES + 1),
        },
    )
    assert rejected.status_code == 413
    assert rejected.json()["error"]["code"] == -32600
    assert rejected.headers.get("cache-control") == "no-store"

    # A configured cap is honored by the same precheck.
    env.monkeypatch.setenv("QINGMENG_CANVAS_MCP_MAX_REQUEST_BYTES", "2048")
    rejected_small = client.post(
        MCP_PATH,
        json=payload,
        headers={"Authorization": f"Bearer {raw}", "Content-Length": "2049"},
    )
    assert rejected_small.status_code == 413
    # An honest body below the cap is still processed normally.
    allowed = client.post(
        MCP_PATH, json=payload, headers={"Authorization": f"Bearer {raw}"}
    )
    assert allowed.status_code == 200


def test_canvas_mcp_upload_base64_envelope_fits_default_body_cap():
    # 50 MiB raw -> 69,905,068 base64 chars; plus the data:image prefix and a
    # JSON-RPC tools/call envelope with the longest accepted filename this is
    # still strictly below the default 80 MiB request cap.
    encoded = (mcp_service_module.MAX_UPLOAD_BYTES + 2) // 3 * 4
    envelope = json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "upload_reference", "arguments": {
            "filename": "x" * 160,
            "data_base64": "data:image/png;base64,",
        }},
    })
    assert len(envelope.encode("utf-8")) + encoded < mcp_api.DEFAULT_MAX_REQUEST_BYTES
    assert mcp_api.DEFAULT_MAX_REQUEST_BYTES == 80 * 1024 * 1024


def test_canvas_mcp_update_canvas_revision_and_validation(env):
    _user, raw = env.make_user("mcp-update-canvas")
    _other, other_raw = env.make_user("mcp-update-other")
    client = env.client
    _result, created = _call(client, raw, "create_canvas", {"title": "旧标题"})
    canvas_id = created["canvas"]["id"]
    assert created["revision"] == 1

    _result, updated = _call(client, raw, "update_canvas", {
        "canvas_id": canvas_id, "base_revision": 1,
        "title": "新标题", "background_mode": "lines",
        "viewport": {"x": 120.5, "y": -40, "k": 1.25},
    })
    assert updated["revision"] == 2
    canvas = updated["canvas"]
    assert canvas["title"] == "新标题"
    assert canvas["backgroundMode"] == "lines"
    assert canvas["viewport"] == {"x": 120.5, "y": -40, "k": 1.25}
    assert canvas["updatedAt"]

    # viewport is a partial merge: only the supplied k changes.
    _result, merged = _call(client, raw, "update_canvas", {
        "canvas_id": canvas_id, "base_revision": 2, "viewport": {"k": 0.5},
    })
    assert merged["revision"] == 3
    assert merged["canvas"]["viewport"] == {"x": 120.5, "y": -40, "k": 0.5}
    assert merged["canvas"]["title"] == "新标题"

    # A stale base_revision must not write anything.
    err, _ = _call(client, raw, "update_canvas", {
        "canvas_id": canvas_id, "base_revision": 2, "title": "不应写入",
    })
    assert err["isError"] is True
    assert _error_code(err) == "state_conflict"
    assert "read_canvas" in err["content"][0]["text"]
    _result, read = _call(client, raw, "read_canvas", {"canvas_id": canvas_id})
    assert read["revision"] == 3
    assert read["canvas"]["title"] == "新标题"

    bad_calls = [
        {"canvas_id": canvas_id, "base_revision": 3, "background_mode": "grid"},
        {"canvas_id": canvas_id, "base_revision": 3, "viewport": {"k": 0}},
        {"canvas_id": canvas_id, "base_revision": 3, "viewport": {"k": 5.5}},
        {"canvas_id": canvas_id, "base_revision": 3, "viewport": {"x": 1_000_001}},
        {"canvas_id": canvas_id, "base_revision": 3, "viewport": {"x": 1, "zoom": 2}},
        {"canvas_id": canvas_id, "base_revision": 3, "viewport": "1,2,3"},
        {"canvas_id": canvas_id, "base_revision": 3, "viewport": {}},
        {"canvas_id": canvas_id, "base_revision": 3, "title": "   "},
        {"canvas_id": canvas_id, "base_revision": True, "title": "x"},
        {"canvas_id": canvas_id, "base_revision": 3},
        {"canvas_id": canvas_id, "base_revision": 3, "title": "x", "unknown": 1},
    ]
    for args in bad_calls:
        err, _ = _call(client, raw, "update_canvas", args)
        assert err["isError"] is True, args
        assert _error_code(err) == "invalid_arguments", args
    err, _ = _call(client, raw, "update_canvas", {"canvas_id": canvas_id, "title": "x"})
    assert err["isError"] is True
    assert _error_code(err) == "invalid_arguments"

    # Another owner's key cannot touch this canvas, even with the right revision.
    err, _ = _call(client, other_raw, "update_canvas", {
        "canvas_id": canvas_id, "base_revision": 3, "title": "越权",
    })
    assert err["isError"] is True
    assert _error_code(err) == "canvas_not_found"
    assert "未找到画布" in err["content"][0]["text"]

    _result, read = _call(client, raw, "read_canvas", {"canvas_id": canvas_id})
    assert read["revision"] == 3
    assert read["canvas"]["title"] == "新标题"

    # Inclusive bounds match the canvas viewport model (0.05..5 scale).
    _result, boundary = _call(client, raw, "update_canvas", {
        "canvas_id": canvas_id, "base_revision": 3,
        "viewport": {"x": -1_000_000, "y": 1_000_000, "k": 0.05},
        "background_mode": "blank",
    })
    assert boundary["revision"] == 4
    assert boundary["canvas"]["viewport"] == {"x": -1_000_000, "y": 1_000_000, "k": 0.05}
    assert boundary["canvas"]["backgroundMode"] == "blank"

    # A browser save racing the tool's own save still returns state_conflict.
    def raise_conflict(*_args, **_kwargs):
        raise CreativeStateConflictError("conflict")

    env.monkeypatch.setattr(env.state, "save", raise_conflict)
    err, _ = _call(client, raw, "update_canvas", {
        "canvas_id": canvas_id, "base_revision": 4, "title": "竞态",
    })
    assert err["isError"] is True
    assert _error_code(err) == "state_conflict"


def test_canvas_mcp_group_nodes_matches_browser_geometry(env):
    _user, raw = env.make_user("mcp-group")
    _other, other_raw = env.make_user("mcp-group-other")
    client = env.client
    _result, created = _call(client, raw, "create_canvas", {"title": "分组测试"})
    canvas_id = created["canvas"]["id"]
    _result, a = _call(client, raw, "create_node", {
        "canvas_id": canvas_id, "type": "text", "title": "A", "content": "a",
        "x": 100, "y": 200, "width": 340, "height": 240,
    })
    _result, b = _call(client, raw, "create_node", {
        "canvas_id": canvas_id, "type": "text", "title": "B", "content": "b",
        "x": 600, "y": 500, "width": 340, "height": 240,
    })
    a_id, b_id = a["node"]["id"], b["node"]["id"]
    _result, _connected = _call(client, raw, "connect_nodes", {
        "canvas_id": canvas_id, "from_node_id": a_id, "to_node_id": b_id,
    })
    _result, before = _call(client, raw, "read_canvas", {"canvas_id": canvas_id})
    revision_before = before["revision"]

    _result, grouped = _call(client, raw, "group_nodes", {
        "canvas_id": canvas_id, "node_ids": [a_id, b_id],
    })
    assert grouped["revision"] == revision_before + 1
    assert grouped["member_ids"] == [a_id, b_id]
    group = grouped["group"]
    group_id = group["id"]
    assert group["type"] == "group"
    assert group["title"] == "分组 1"
    # Browser groupSelected(): BBox + left/right/bottom 20px and top 56px title bar.
    assert group["position"] == {"x": 80, "y": 144}
    assert group["width"] == 880
    assert group["height"] == 616
    assert group["metadata"] == {"status": "idle"}

    _result, after = _call(client, raw, "read_canvas", {"canvas_id": canvas_id})
    nodes = after["canvas"]["nodes"]
    assert nodes[0]["id"] == group_id  # inserted at nodes[0], like the browser
    by_id = {node["id"]: node for node in nodes}
    assert by_id[a_id]["metadata"]["groupId"] == group_id
    assert by_id[b_id]["metadata"]["groupId"] == group_id
    # Grouping never moves children or touches their existing edge.
    assert by_id[a_id]["position"] == {"x": 100, "y": 200}
    assert by_id[b_id]["position"] == {"x": 600, "y": 500}
    assert [(edge["fromNodeId"], edge["toNodeId"]) for edge in after["canvas"]["connections"]] == [(a_id, b_id)]

    bad_group_calls = [
        {"canvas_id": canvas_id, "node_ids": [a_id]},
        {"canvas_id": canvas_id, "node_ids": [a_id, a_id]},
        {"canvas_id": canvas_id, "node_ids": [a_id, "node-missing"]},
        {"canvas_id": canvas_id, "node_ids": [a_id, group_id]},
        {"canvas_id": canvas_id, "node_ids": a_id},
        {"canvas_id": canvas_id, "node_ids": [a_id, b_id], "extra": 1},
    ]
    for args in bad_group_calls:
        err, _ = _call(client, raw, "group_nodes", args)
        assert err["isError"] is True, args
    err, _ = _call(client, raw, "group_nodes", {
        "canvas_id": canvas_id, "node_ids": ["node-missing", a_id],
    })
    assert "未找到节点" in err["content"][0]["text"]
    err, _ = _call(client, other_raw, "group_nodes", {
        "canvas_id": canvas_id, "node_ids": [a_id, b_id],
    })
    assert _error_code(err) == "canvas_not_found"
    _result, unchanged = _call(client, raw, "read_canvas", {"canvas_id": canvas_id})
    assert unchanged["revision"] == grouped["revision"]
    assert len(unchanged["canvas"]["nodes"]) == 3

    # A new node is created ungrouped; already-grouped nodes must be ungrouped first.
    _result, c = _call(client, raw, "create_node", {
        "canvas_id": canvas_id, "type": "text", "content": "c", "x": 20, "y": 30,
    })
    c_id = c["node"]["id"]
    err, _ = _call(client, raw, "group_nodes", {"canvas_id": canvas_id, "node_ids": [a_id, c_id]})
    assert err["isError"] is True
    assert "已在分组" in err["content"][0]["text"]
    err, _ = _call(client, raw, "group_nodes", {"canvas_id": canvas_id, "node_ids": [c_id, group_id]})
    assert err["isError"] is True
    assert "已经是分组节点" in err["content"][0]["text"]
    _result, unchanged = _call(client, raw, "read_canvas", {"canvas_id": canvas_id})

    # An edge touching the group is removed by ungroup; A -> B survives.
    _result, edge_to_group = _call(client, raw, "connect_nodes", {
        "canvas_id": canvas_id, "from_node_id": a_id, "to_node_id": group_id,
    })
    assert edge_to_group["created"] is True
    _result, before_ungroup = _call(client, raw, "read_canvas", {"canvas_id": canvas_id})
    revision_before_ungroup = before_ungroup["revision"]

    bad_ungroup_calls = [
        {"canvas_id": canvas_id, "group_ids": []},
        {"canvas_id": canvas_id, "group_ids": [a_id]},
        {"canvas_id": canvas_id, "group_ids": [group_id, "node-missing"]},
        {"canvas_id": canvas_id, "group_ids": group_id},
    ]
    for args in bad_ungroup_calls:
        err, _ = _call(client, raw, "ungroup_nodes", args)
        assert err["isError"] is True, args

    _result, ungrouped = _call(client, raw, "ungroup_nodes", {
        "canvas_id": canvas_id, "group_ids": [group_id],
    })
    assert ungrouped["revision"] == revision_before_ungroup + 1
    assert ungrouped["removed_group_ids"] == [group_id]
    assert ungrouped["released_node_ids"] == [a_id, b_id]
    assert ungrouped["removed_connections"] == 1

    _result, released = _call(client, raw, "read_canvas", {"canvas_id": canvas_id})
    released_by_id = {node["id"]: node for node in released["canvas"]["nodes"]}
    assert group_id not in released_by_id
    assert set(released_by_id) == {a_id, b_id, c_id}
    assert all("groupId" not in node["metadata"] for node in released["canvas"]["nodes"])
    assert released_by_id[a_id]["position"] == {"x": 100, "y": 200}
    assert released_by_id[b_id]["position"] == {"x": 600, "y": 500}
    assert [(edge["fromNodeId"], edge["toNodeId"]) for edge in released["canvas"]["connections"]] == [(a_id, b_id)]

    # Re-group with an explicit title; deleting the group again clears groupId.
    _result, regrouped = _call(client, raw, "group_nodes", {
        "canvas_id": canvas_id, "node_ids": [a_id, b_id], "title": "我的分组",
    })
    new_group_id = regrouped["group"]["id"]
    assert new_group_id != group_id
    assert regrouped["group"]["title"] == "我的分组"
    _result, deleted = _call(client, raw, "delete_node", {"canvas_id": canvas_id, "node_id": new_group_id})
    assert deleted["deleted_node_id"] == new_group_id
    _result, after_delete = _call(client, raw, "read_canvas", {"canvas_id": canvas_id})
    assert all("groupId" not in node["metadata"] for node in after_delete["canvas"]["nodes"])

    # Corrupted geometry from old data fails closed instead of computing a bogus box.
    record = env.state.load(_user["id"], "canvas_documents")
    corrupted = record["state"]
    for node in corrupted["projects"][0]["nodes"]:
        if node["id"] == a_id:
            node["position"]["x"] = "not-a-number"
    saved_corrupt = env.state.save(
        _user["id"], "canvas_documents", corrupted, base_revision=record["revision"],
    )
    err, _ = _call(client, raw, "group_nodes", {"canvas_id": canvas_id, "node_ids": [a_id, b_id]})
    assert err["isError"] is True
    assert _error_code(err) == "invalid_canvas_state"
    _result, still_corrupt = _call(client, raw, "read_canvas", {"canvas_id": canvas_id})
    assert still_corrupt["revision"] == saved_corrupt["revision"]


# ---------------------------------------------------------------------------
# Image generation tools: model catalog, explicit-confirm generation, polling.
# ---------------------------------------------------------------------------


def _install_billing_stack(env, user):
    billing = UserBillingService(env.db_url)
    env.monkeypatch.setattr(billing_module, "user_billing_service", billing)
    billing.seed_defaults()
    channels = ModelChannelService()
    official = channels.ensure_official_channel()
    assert official is not None
    billing.adjust_balance(user["id"], 5000, note="canvas mcp test")
    return SimpleNamespace(billing=billing, channels=channels, official=official)


def _install_task_stack(env, *, max_workers: int = 2):
    tasks = CreativeTaskService(max_workers=max_workers)
    _CREATIVE_TASK_SERVICES.append(tasks)
    env.monkeypatch.setattr(mcp_service_module, "creative_task_service", tasks)
    env.monkeypatch.setattr(workshop_api, "creative_task_service", tasks)
    env.monkeypatch.setattr(
        workshop_api,
        "user_asset_service",
        SimpleNamespace(
            capture_generated_result=lambda *args, **kwargs: {
                "created": 0, "duplicates": 0, "failed": 0, "items": [], "errors": [],
            }
        ),
    )
    return tasks


def _catalog_item(
    model: str = "gpt-image-2",
    *,
    max_n: int = 4,
    sizes: list[str] | None = None,
    callable_: bool = True,
    capabilities: dict | None = None,
) -> dict:
    size_values = ["", "1024x1024", "1024x1536", "1536x1024"] if sizes is None else sizes
    caps: dict = {
        "max_n": max_n,
        "size_options": [
            {"value": value, "label": value or "自动"} for value in size_values
        ],
        "supports_mask": True,
        "supports_stream": False,
        "output_formats": ["png"],
    }
    if capabilities:
        caps.update(capabilities)
    return {
        "model": model,
        "display_name": model,
        "vendor": "Test",
        "unit": "image",
        "price_cents": 10,
        "effective_price_cents": 10,
        "free_active": False,
        "promotion_name": "",
        "capabilities": caps,
        "operations": ["image.generate"],
        "callable": callable_,
        "unavailable_reason": None,
    }


def _install_fake_catalog(env, items: list[dict] | None = None):
    """Install a catalog fake with the same list_catalog(uid, operation) shape."""
    calls: list[tuple] = []
    state = {"items": list(items) if items is not None else [_catalog_item()]}

    class FakeCatalog:
        def list_catalog(self, uid, operation):
            calls.append((uid, operation))
            return {
                "operation": operation,
                "group_id": None,
                "group_code": "default",
                "revision": "catalog:test",
                "items": list(state["items"]),
                "empty_reason": None if state["items"] else "no_models_for_operation",
            }

    env.monkeypatch.setattr(mcp_service_module, "creative_catalog_service", FakeCatalog())
    return SimpleNamespace(calls=calls, state=state)


def _use_handler(env, handler):
    env.monkeypatch.setattr(
        creative_invocation_service, "handler_for", lambda operation, **kwargs: handler
    )


def _wait_mcp_task(client, raw_key, task_id: str, *, timeout: float = 8.0):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        result, data = _call(client, raw_key, "get_generation_task", {"task_id": task_id})
        assert data is not None, result
        last = data
        if data["status"] in {"succeeded", "failed"}:
            return data
        time.sleep(0.02)
    raise AssertionError(f"task did not finish: {last}")


def _fake_task(task_id: str = "task-1", **overrides):
    task = {
        "id": task_id,
        "kind": "image.generate",
        "status": "queued",
        "model": "gpt-image-2",
        "prompt": "一只在沙发上的猫",
        "request": {
            "model": "gpt-image-2", "prompt": "一只在沙发上的猫",
            "n": 3, "size": "1024x1024", "quality": "high",
        },
        "result": None,
        "error": "",
        "error_code": "",
        "retryable": False,
        "created_at": "2026-12-31T00:00:00+08:00",
        "updated_at": "2026-12-31T00:00:00+08:00",
        "started_at": "",
        "finished_at": "",
        "call_id": "call-1",
    }
    task.update(overrides)
    return task


def _install_fake_task_getter(env):
    """Owner-aware in-memory get_task store; only apply/get read from it."""
    tasks: dict[str, tuple[str, dict]] = {}

    def put(owner_uid: str, task: dict) -> dict:
        tasks[task["id"]] = (owner_uid, task)
        return task

    def get_task(uid, task_id):
        found = tasks.get(task_id)
        if found is None:
            return None
        owner_uid, task = found
        return task if owner_uid == uid else None

    env.monkeypatch.setattr(
        mcp_service_module, "creative_task_service", SimpleNamespace(get_task=get_task)
    )
    return put


def test_canvas_mcp_list_image_models_projects_catalog_without_creating_tasks(env):
    user, raw = env.make_user("mcp-model-list")
    client = env.client
    catalog_calls: list[tuple] = []
    create_calls: list[tuple] = []
    capabilities = {
        "max_n": 4,
        "size_options": [{"value": "1024x1024", "label": "1024 × 1024"}],
        "supports_mask": True,
    }

    class FakeCatalog:
        def list_catalog(self, uid, operation):
            catalog_calls.append((uid, operation))
            return {
                "operation": operation,
                "group_id": 7,
                "group_code": "default",
                "revision": "catalog:abc123",
                "items": [{
                    "model": "gpt-image-2",
                    "display_name": "GPT Image 2",
                    "vendor": "OpenAI",
                    "unit": "image",
                    "price_cents": 10,
                    "effective_price_cents": 8,
                    "free_active": False,
                    "promotion_name": "",
                    "capabilities": capabilities,
                    "operations": ["image.generate", "image.edit"],
                    "callable": True,
                    "unavailable_reason": None,
                }],
                "empty_reason": None,
            }

    env.monkeypatch.setattr(mcp_service_module, "creative_catalog_service", FakeCatalog())
    env.monkeypatch.setattr(
        mcp_service_module,
        "creative_task_service",
        SimpleNamespace(create_task=lambda *args, **kwargs: create_calls.append((args, kwargs))),
    )
    result, data = _call(client, raw, "list_image_models")
    assert result.get("isError") is not True
    assert catalog_calls == [(user["id"], "image.generate")]
    assert create_calls == []
    assert data["operation"] == "image.generate"
    assert data["default_model"] == "gpt-image-2"
    assert data["currency"] == "CNY"
    assert data["group_code"] == "default"
    assert data["revision"] == "catalog:abc123"
    assert data["items"] == [{
        "model": "gpt-image-2",
        "display_name": "GPT Image 2",
        "vendor": "OpenAI",
        "unit": "image",
        "price_cents": 10,
        "effective_price_cents": 8,
        "free_active": False,
        "promotion_name": "",
        "capabilities": capabilities,
        "operations": ["image.generate", "image.edit"],
        "callable": True,
    }]
    err, _ = _call(client, raw, "list_image_models", {"unexpected": 1})
    assert err["isError"] is True
    assert _error_code(err) == "invalid_arguments"


def test_canvas_mcp_list_image_models_uses_real_catalog_and_charges_nothing(env):
    user, raw = env.make_user("mcp-model-real")
    ctx = _install_billing_stack(env, user)
    before = ctx.billing.wallet(user["id"])["balance_cents"]
    _result, data = _call(env.client, raw, "list_image_models")
    models = {item["model"]: item for item in data["items"]}
    assert "gpt-image-2" in models
    image = models["gpt-image-2"]
    assert image["unit"] == "image"
    assert image["callable"] is True
    assert isinstance(image["capabilities"], dict)
    assert image["price_cents"] >= 0
    assert image["effective_price_cents"] >= 0
    assert "image.generate" in image["operations"]
    assert data["group_code"] == "default"
    assert ctx.billing.wallet(user["id"])["balance_cents"] == before
    assert ctx.billing.billing_records(user["id"]) == []


def test_canvas_mcp_generate_image_requires_explicit_confirm_and_validates(env):
    user, raw = env.make_user("mcp-generate-args")
    client = env.client
    env.monkeypatch.setattr(
        mcp_api, "resolve_image_base_url", lambda request: "https://mcp.example.test"
    )
    prepare_calls: list[tuple] = []
    create_calls: list[tuple] = []
    created_flag = {"created": True}

    def fake_prepare(uid, *, model, prompt):
        prepare_calls.append((uid, model, prompt))
        return str(model or "gpt-image-2").strip() or "gpt-image-2", prompt.strip(), {
            "protocol": "official"
        }

    def fake_create(uid, request):
        create_calls.append((uid, request))
        task = _fake_task("task-confirm", model=request["model"], prompt=request["prompt"])
        task["request"] = {
            key: request[key] for key in ("model", "prompt", "n", "size", "quality")
        }
        return task, created_flag["created"]

    env.monkeypatch.setattr(workshop_api, "prepare_workshop_generate_request", fake_prepare)
    env.monkeypatch.setattr(
        mcp_service_module, "creative_task_service", SimpleNamespace(create_task=fake_create)
    )
    catalog = _install_fake_catalog(env)

    # A missing/false/non-boolean confirm never reaches validation or task creation.
    for confirm in (None, False, "true", 1, 0):
        args = {"prompt": "一只猫"}
        if confirm is not None:
            args["confirm"] = confirm
        err, _ = _call(client, raw, "generate_image", args)
        assert err["isError"] is True, args
        assert _error_code(err) == "confirmation_required", args
        assert "未创建任务" in err["content"][0]["text"]
    assert prepare_calls == [] and create_calls == []

    bad_calls = [
        {"confirm": True},
        {"prompt": "  ", "confirm": True},
        {"prompt": "一只猫", "confirm": True, "n": 0},
        {"prompt": "一只猫", "confirm": True, "n": 5},
        {"prompt": "一只猫", "confirm": True, "n": "2"},
        {"prompt": "一只猫", "confirm": True, "n": True},
        {"prompt": "一只猫", "confirm": True, "size": 1024},
        {"prompt": "一只猫", "confirm": True, "size": "x" * 65},
        {"prompt": "一只猫", "confirm": True, "quality": 3},
        {"prompt": "一只猫", "confirm": True, "quality": "x" * 17},
        {"prompt": "一只猫", "confirm": True, "model": 7},
        {"prompt": "一只猫", "confirm": True, "extra": 1},
    ]
    for args in bad_calls:
        err, _ = _call(client, raw, "generate_image", args)
        assert err["isError"] is True, args
        assert _error_code(err) == "invalid_arguments", args
    assert prepare_calls == [] and create_calls == []

    args = {
        "prompt": "  一只在沙发上的猫  ", "confirm": True, "n": 3,
        "size": " 1024x1024 ", "quality": " high ",
    }
    result, data = _call(client, raw, "generate_image", args)
    assert result.get("isError") is not True
    assert prepare_calls == [(user["id"], None, "一只在沙发上的猫")]
    assert catalog.calls == [(user["id"], "image.generate")]
    assert create_calls == [(user["id"], {
        "model": "gpt-image-2", "prompt": "一只在沙发上的猫", "n": 3,
        "size": "1024x1024", "quality": "high", "base_url": "https://mcp.example.test",
    })]
    assert data["task_id"] == "task-confirm"
    assert data["status"] == "queued"
    assert data["model"] == "gpt-image-2"
    assert data["created"] is True
    assert data["deduplicated"] is False

    # An in-flight duplicate comes back as the same task, never a second submission.
    created_flag["created"] = False
    _result, repeated = _call(client, raw, "generate_image", args)
    assert repeated["task_id"] == data["task_id"]
    assert repeated["created"] is False
    assert repeated["deduplicated"] is True
    assert len(create_calls) == 2


def test_canvas_mcp_generate_image_propagates_catalog_and_task_errors(env):
    _user, raw = env.make_user("mcp-generate-errors")
    client = env.client
    created = {"count": 0}

    def prepare_denied(uid, *, model, prompt):
        raise HTTPException(
            status_code=403,
            detail={"error": "当前用户分组不可使用该模型", "code": "model_not_in_group"},
        )

    env.monkeypatch.setattr(
        workshop_api, "prepare_workshop_generate_request", prepare_denied
    )
    err, _ = _call(client, raw, "generate_image", {
        "prompt": "一只猫", "confirm": True, "model": "gpt-image-2",
    })
    assert err["isError"] is True
    assert _error_code(err) == "model_not_in_group"
    assert err["content"][0]["text"] == "当前用户分组不可使用该模型"
    assert created["count"] == 0

    env.monkeypatch.setattr(
        workshop_api,
        "prepare_workshop_generate_request",
        lambda uid, *, model, prompt: ("gpt-image-2", prompt.strip(), {}),
    )
    _install_fake_catalog(env)

    def task_too_large(uid, request):
        created["count"] += 1
        raise CreativeTaskError(
            "任务请求过大，请精简提示词后重试",
            code="task_request_too_large",
            status_code=400,
        )

    env.monkeypatch.setattr(
        mcp_service_module,
        "creative_task_service",
        SimpleNamespace(create_task=task_too_large),
    )
    err, _ = _call(client, raw, "generate_image", {"prompt": "一只猫", "confirm": True})
    assert err["isError"] is True
    assert _error_code(err) == "task_request_too_large"
    assert "精简提示词" in err["content"][0]["text"]
    assert created["count"] == 1

    def task_boom(uid, request):
        created["count"] += 1
        raise RuntimeError("secret upstream or db detail DoNotLeak")

    env.monkeypatch.setattr(
        mcp_service_module,
        "creative_task_service",
        SimpleNamespace(create_task=task_boom),
    )
    err, _ = _call(client, raw, "generate_image", {"prompt": "一只猫", "confirm": True})
    assert err["isError"] is True
    assert _error_code(err) == "tool_execution_failed"
    assert "DoNotLeak" not in json.dumps(err, ensure_ascii=False)
    assert created["count"] == 2  # one attempt per call; no automatic retry

    class CatalogDown:
        def list_catalog(self, uid, operation):
            raise HTTPException(
                status_code=409,
                detail={"error": "该模型暂无可用渠道，请稍后再试", "code": "model_not_available"},
            )

    env.monkeypatch.setattr(mcp_service_module, "creative_catalog_service", CatalogDown())
    err, _ = _call(client, raw, "list_image_models")
    assert err["isError"] is True
    assert _error_code(err) == "model_not_available"
    assert "暂无可用渠道" in err["content"][0]["text"]


def test_canvas_mcp_generate_image_enforces_catalog_capabilities(env):
    user, raw = env.make_user("mcp-capabilities")
    client = env.client
    env.monkeypatch.setattr(
        mcp_api, "resolve_image_base_url", lambda request: "https://mcp.example.test"
    )
    prepare_calls: list[tuple] = []
    create_calls: list[tuple] = []

    def fake_prepare(uid, *, model, prompt):
        prepare_calls.append((uid, model, prompt))
        return str(model or "gpt-image-2").strip() or "gpt-image-2", prompt.strip(), {
            "protocol": "official"
        }

    def fake_create(uid, request):
        create_calls.append((uid, dict(request)))
        task = _fake_task("task-capabilities", model=request["model"], prompt=request["prompt"])
        task["request"] = {
            key: request[key] for key in ("model", "prompt", "n", "size", "quality")
        }
        return task, True

    env.monkeypatch.setattr(workshop_api, "prepare_workshop_generate_request", fake_prepare)
    env.monkeypatch.setattr(
        mcp_service_module, "creative_task_service", SimpleNamespace(create_task=fake_create)
    )
    catalog = _install_fake_catalog(env, [
        _catalog_item("tiny-image", max_n=2, sizes=["512x512", "1024x1024"]),
        _catalog_item("quality-image", capabilities={"quality_options": ["low", "high"]}),
        _catalog_item("off-image", callable_=False),
        _catalog_item("gpt-image-2"),
    ])

    # n > capabilities.max_n is invalid_arguments, names max_n and creates no task.
    err, _ = _call(client, raw, "generate_image", {
        "prompt": "一只猫", "confirm": True, "model": "tiny-image", "n": 4,
    })
    assert err["isError"] is True
    assert _error_code(err) == "invalid_arguments"
    assert "max_n" in err["content"][0]["text"] and "2" in err["content"][0]["text"]
    assert create_calls == []
    assert catalog.calls[0] == (user["id"], "image.generate")

    # A size outside size_options is rejected with the allowed values and catalog hint.
    err, _ = _call(client, raw, "generate_image", {
        "prompt": "一只猫", "confirm": True, "model": "tiny-image", "n": 2,
        "size": "2048x2048",
    })
    assert err["isError"] is True
    assert _error_code(err) == "invalid_arguments"
    size_text = err["content"][0]["text"]
    assert "512x512" in size_text and "1024x1024" in size_text
    assert "list_image_models" in size_text
    assert create_calls == []

    # quality is only validated when the capabilities publish an enumeration.
    err, _ = _call(client, raw, "generate_image", {
        "prompt": "一只猫", "confirm": True, "model": "quality-image",
        "quality": "medium",
    })
    assert err["isError"] is True and _error_code(err) == "invalid_arguments"
    assert "low" in err["content"][0]["text"] and "high" in err["content"][0]["text"]
    assert create_calls == []
    result, allowed_quality = _call(client, raw, "generate_image", {
        "prompt": "一只猫", "confirm": True, "model": "quality-image", "quality": "high",
    })
    assert result.get("isError") is not True, result
    assert allowed_quality["created"] is True
    # No enumeration in the catalog: an otherwise well-formed quality passes through.
    result, _ = _call(client, raw, "generate_image", {
        "prompt": "一只猫", "confirm": True, "model": "tiny-image", "n": 1,
        "size": "512x512", "quality": "ultra",
    })
    assert result.get("isError") is not True, result

    # callable=false and models missing from the account catalog both fail closed.
    calls_before = len(create_calls)
    err, _ = _call(client, raw, "generate_image", {
        "prompt": "一只猫", "confirm": True, "model": "off-image",
    })
    assert err["isError"] is True and _error_code(err) == "model_not_available"
    assert "list_image_models" in err["content"][0]["text"]
    err, _ = _call(client, raw, "generate_image", {
        "prompt": "一只猫", "confirm": True, "model": "ghost-image",
    })
    assert err["isError"] is True and _error_code(err) == "model_not_found"
    assert len(create_calls) == calls_before

    # The default model still comes from prepare; valid args reach create_task unchanged.
    result, data = _call(client, raw, "generate_image", {
        "prompt": "  默认模型  ", "confirm": True, "n": 2, "size": "1024x1024",
        "quality": "high",
    })
    assert result.get("isError") is not True, result
    assert data["task_id"] == "task-capabilities"
    assert create_calls[-1] == (user["id"], {
        "model": "gpt-image-2", "prompt": "默认模型", "n": 2,
        "size": "1024x1024", "quality": "high", "base_url": "https://mcp.example.test",
    })
    assert prepare_calls[-1] == (user["id"], None, "默认模型")


def test_canvas_mcp_get_generation_task_is_owner_scoped_and_strips_base64(env):
    user, raw = env.make_user("mcp-task-owner")
    _other, other_raw = env.make_user("mcp-task-other")
    client = env.client
    success = _fake_task(
        "task-success",
        status="succeeded",
        result={
            "created": 1,
            "data": [
                {
                    "url": "/images/2026/12/31/a.png", "width": 16, "height": 12,
                    "b64_json": "QUJDREVGR0g=",
                },
                "https://cdn.example.test/b.png",
            ],
            "b64": "WklQ",
            "nested": [{"b64_json": "TkVTVEVE"}],
            "inline": "data:image/png;base64," + "A" * 200,
            "usage": {"total_tokens": 0},
        },
    )
    failed = _fake_task(
        "task-failed",
        status="failed",
        error="上游渠道繁忙，请稍后重试",
        error_code="upstream_rate_limited",
        retryable=True,
    )
    by_id = {"task-success": success, "task-failed": failed}

    def get_task(uid, task_id):
        task = by_id.get(task_id)
        return task if task is not None and uid == user["id"] else None

    env.monkeypatch.setattr(
        mcp_service_module, "creative_task_service", SimpleNamespace(get_task=get_task)
    )

    _result, data = _call(client, raw, "get_generation_task", {"task_id": "task-success"})
    assert data["task_id"] == "task-success"
    assert data["status"] == "succeeded"
    assert data["image_urls"] == ["/images/2026/12/31/a.png", "https://cdn.example.test/b.png"]
    blob = json.dumps(data, ensure_ascii=False)
    for secret in ("b64_json", "QUJDREVGR0g=", "WklQ", "TkVTVEVE"):
        assert secret not in blob
    assert "data:image/png" not in blob
    assert data["result"]["usage"] == {"total_tokens": 0}
    assert data["error"] == "" and data["retryable"] is False

    _result, failed_data = _call(client, raw, "get_generation_task", {"task_id": "task-failed"})
    assert failed_data["status"] == "failed"
    assert failed_data["error_code"] == "upstream_rate_limited"
    assert "繁忙" in failed_data["error"]
    assert failed_data["retryable"] is True
    assert failed_data["image_urls"] == []

    # Another owner's key gets the same 404 as a missing id and no task content.
    err, _ = _call(client, other_raw, "get_generation_task", {"task_id": "task-success"})
    assert err["isError"] is True
    assert _error_code(err) == "task_not_found"
    assert "a.png" not in json.dumps(err, ensure_ascii=False)
    assert "一只在沙发上的猫" not in json.dumps(err, ensure_ascii=False)
    err, _ = _call(client, raw, "get_generation_task", {"task_id": "task-missing"})
    assert err["isError"] is True
    assert _error_code(err) == "task_not_found"

    for args in ({}, {"task_id": ""}, {"task_id": "x" * 65}, {"task_id": "task-success", "extra": 1}):
        err, _ = _call(client, raw, "get_generation_task", args)
        assert err["isError"] is True, args
        assert _error_code(err) == "invalid_arguments", args


def test_canvas_mcp_generate_image_runs_real_task_queue_billing_and_dedupe(env):
    user, raw = env.make_user("mcp-gen-real")
    _other, other_raw = env.make_user("mcp-gen-other")
    client = env.client
    ctx = _install_billing_stack(env, user)
    _install_task_stack(env)
    env.monkeypatch.setattr(
        mcp_api, "resolve_image_base_url", lambda request: "https://mcp.example.test"
    )

    started = threading.Event()
    release = threading.Event()
    payloads: list[dict] = []

    def handler(payload):
        payloads.append(dict(payload))
        started.set()
        assert release.wait(5), "test gate was not released"
        return {
            "created": 1,
            "data": [{"url": "/images/2026/12/31/mcp-result.png", "width": 16, "height": 12}],
        }

    _use_handler(env, handler)
    before_balance = ctx.billing.wallet(user["id"])["balance_cents"]
    args = {
        "prompt": "一只在沙发上的猫", "confirm": True, "n": 2,
        "size": "1024x1024", "quality": "high",
    }

    _result, submitted = _call(client, raw, "generate_image", args)
    task_id = submitted["task_id"]
    assert submitted["created"] is True and submitted["deduplicated"] is False
    assert submitted["status"] in {"queued", "running"}
    assert submitted["model"] == "gpt-image-2"
    assert submitted["n"] == 2
    assert submitted["size"] == "1024x1024"
    assert started.wait(5), "task worker did not start"

    _result, repeated = _call(client, raw, "generate_image", args)
    assert repeated["task_id"] == task_id
    assert repeated["created"] is False
    assert repeated["deduplicated"] is True

    release.set()
    done = _wait_mcp_task(client, raw, task_id)
    assert done["status"] == "succeeded", done
    assert done["error"] == "" and done["error_code"] == ""
    assert done["image_urls"] == ["/images/2026/12/31/mcp-result.png"]
    assert done["result"]["data"][0]["url"] == "/images/2026/12/31/mcp-result.png"
    assert len(payloads) == 1
    payload = payloads[0]
    assert payload["model"] == "gpt-image-2"
    assert payload["prompt"] == "一只在沙发上的猫"
    assert payload["n"] == 2
    assert payload["size"] == "1024x1024"
    assert payload["quality"] == "high"
    assert payload["base_url"] == "https://mcp.example.test"
    assert payload["response_format"] == "url"

    records = ctx.billing.billing_records(user["id"])
    assert len(records) == 1
    record = records[0]
    assert record["model"] == "gpt-image-2"
    assert record["unit"] == "image"
    assert record["quantity"] == 1  # billed by delivered images, not by requested n
    assert record["amount_cents"] == record["quantity"] * record["unit_price_cents"]
    assert ctx.billing.wallet(user["id"])["balance_cents"] == before_balance - record["amount_cents"]

    # The audit trail records the task id and never the prompt body.
    audit = mcp_api.user_audit_service.list_logs(action="user.canvas_mcp.generate_image")
    assert audit
    hits = [
        row for row in audit
        if (row.get("detail") or {}).get("task_id") == task_id
        and (row.get("detail") or {}).get("ok") is True
    ]
    assert hits
    assert hits[0]["detail"]["tool"] == "generate_image"
    assert hits[0]["target_id"] == task_id
    assert "prompt" not in hits[0]["detail"]
    assert "一只在沙发上的猫" not in json.dumps(hits[0], ensure_ascii=False)

    # Owner isolation is enforced by the shared task service.
    err, _ = _call(client, other_raw, "get_generation_task", {"task_id": task_id})
    assert err["isError"] is True
    assert _error_code(err) == "task_not_found"
    assert "mcp-result" not in err["content"][0]["text"]

    # A failed task is reported as data with the safe error and leaves the wallet untouched.
    def failing_handler(payload):
        payloads.append(dict(payload))
        raise HTTPException(
            status_code=503,
            detail={"error": "secret upstream DoNotLeak", "code": "upstream_rate_limited"},
        )

    _use_handler(env, failing_handler)
    balance_before_failure = ctx.billing.wallet(user["id"])["balance_cents"]
    records_before_failure = len(ctx.billing.billing_records(user["id"]))
    _result, failed_submit = _call(client, raw, "generate_image", {
        "prompt": "一只在草地上的狗", "confirm": True, "n": 1,
    })
    failed = _wait_mcp_task(client, raw, failed_submit["task_id"])
    assert failed["status"] == "failed"
    assert failed["error_code"] == "upstream_rate_limited"
    assert failed["error"]
    assert "DoNotLeak" not in json.dumps(failed, ensure_ascii=False)
    assert failed["image_urls"] == []
    assert ctx.billing.wallet(user["id"])["balance_cents"] == balance_before_failure
    assert len(ctx.billing.billing_records(user["id"])) == records_before_failure


def test_canvas_mcp_generate_image_validates_client_request_id(env):
    user, raw = env.make_user("mcp-idem-args")
    client = env.client
    env.monkeypatch.setattr(
        mcp_api, "resolve_image_base_url", lambda request: "https://mcp.example.test"
    )
    create_calls: list[tuple] = []

    def fake_prepare(uid, *, model, prompt):
        return str(model or "gpt-image-2").strip() or "gpt-image-2", prompt.strip(), {}

    def fake_create(uid, request):
        create_calls.append((uid, dict(request)))
        task = _fake_task("task-idem-args", model=request["model"], prompt=request["prompt"])
        task["request"] = {
            key: request[key] for key in ("model", "prompt", "n", "size", "quality")
        }
        return task, True

    env.monkeypatch.setattr(workshop_api, "prepare_workshop_generate_request", fake_prepare)
    env.monkeypatch.setattr(
        mcp_service_module, "creative_task_service", SimpleNamespace(create_task=fake_create)
    )
    _install_fake_catalog(env)

    bad_ids = [
        123, True, ["client-req-0001"], {"id": "client-req-0001"},
        "", "short", "x" * 129, "has space ok", "slash/not-allowed",
        "逗号不行-0001", "tab\tid-0001",
    ]
    for bad_id in bad_ids:
        err, _ = _call(client, raw, "generate_image", {
            "prompt": "一只猫", "confirm": True, "client_request_id": bad_id,
        })
        assert err["isError"] is True, bad_id
        assert _error_code(err) == "invalid_arguments", bad_id
    assert create_calls == []

    # Boundary lengths accepted; the key is forwarded with the task request.
    for index, good_id in enumerate(("client-req-0001", "a" * 128), 1):
        result, data = _call(client, raw, "generate_image", {
            "prompt": "一只猫", "confirm": True, "client_request_id": good_id,
        })
        assert result.get("isError") is not True, result
        assert data["created"] is True
        assert create_calls[-1][1]["client_request_id"] == good_id
        assert len(create_calls) == index
    # Omitted id means the old path: no client_request_id key in the request.
    result, _ = _call(client, raw, "generate_image", {
        "prompt": "一只猫", "confirm": True,
    })
    assert result.get("isError") is not True, result
    assert "client_request_id" not in create_calls[-1][1]


def test_canvas_mcp_client_request_id_survives_terminal_states(env):
    user, raw = env.make_user("mcp-idem")
    client = env.client
    ctx = _install_billing_stack(env, user)
    tasks = _install_task_stack(env)
    env.monkeypatch.setattr(
        mcp_api, "resolve_image_base_url", lambda request: "https://mcp.example.test"
    )
    _use_handler(env, lambda payload: {
        "created": 1,
        "data": [{"url": "/images/2026/12/31/idem.png", "width": 16, "height": 12}],
    })
    args = {
        "prompt": "持久幂等猫", "confirm": True, "n": 1, "size": "1024x1024",
        "quality": "high", "client_request_id": "client-req-0001",
    }
    result, first = _call(client, raw, "generate_image", args)
    assert result.get("isError") is not True, result
    assert first["created"] is True and first["deduplicated"] is False
    done = _wait_mcp_task(client, raw, first["task_id"])
    assert done["status"] == "succeeded", done
    assert len(ctx.billing.billing_records(user["id"])) == 1
    balance_after_success = ctx.billing.wallet(user["id"])["balance_cents"]

    # Replay after succeeded: same task, no new row, no new charge.
    result, replay = _call(client, raw, "generate_image", args)
    assert result.get("isError") is not True, result
    assert replay["task_id"] == first["task_id"]
    assert replay["status"] == "succeeded"
    assert replay["created"] is False and replay["deduplicated"] is True
    assert tasks.list_tasks(user["id"])["total"] == 1
    assert len(ctx.billing.billing_records(user["id"])) == 1
    assert ctx.billing.wallet(user["id"])["balance_cents"] == balance_after_success

    # get_generation_task returns that task to its owner without internal fields.
    get_result, got = _call(client, raw, "get_generation_task", {
        "task_id": first["task_id"],
    })
    assert get_result.get("isError") is not True, get_result
    assert got["task_id"] == first["task_id"]
    assert "client_request_id" not in got
    got_blob = json.dumps(got, ensure_ascii=False)
    assert "request_json" not in got_blob and "base_url" not in got_blob

    # A different id with the SAME body after terminal is a new task.
    args2 = dict(args, client_request_id="client-req-0002")
    result, second = _call(client, raw, "generate_image", args2)
    assert result.get("isError") is not True, result
    assert second["task_id"] != first["task_id"]
    assert second["created"] is True
    assert _wait_mcp_task(client, raw, second["task_id"])["status"] == "succeeded"
    assert tasks.list_tasks(user["id"])["total"] == 2
    assert len(ctx.billing.billing_records(user["id"])) == 2
    # The first id still resolves to the first task, not the newer one.
    result, replay_first = _call(client, raw, "generate_image", args)
    assert replay_first["task_id"] == first["task_id"]
    assert replay_first["created"] is False
    assert tasks.list_tasks(user["id"])["total"] == 2

    # Failed terminal state: the replay returns that same failed task and never charges.
    def failing(payload):
        raise HTTPException(
            status_code=503,
            detail={"error": "secret upstream DoNotLeak", "code": "upstream_rate_limited"},
        )

    _use_handler(env, failing)
    records_before_failure = len(ctx.billing.billing_records(user["id"]))
    balance_before_failure = ctx.billing.wallet(user["id"])["balance_cents"]
    args3 = {
        "prompt": "持久幂等失败猫", "confirm": True, "n": 1,
        "client_request_id": "client-req-0003",
    }
    result, failed_submit = _call(client, raw, "generate_image", args3)
    assert result.get("isError") is not True, result
    assert failed_submit["created"] is True
    failed = _wait_mcp_task(client, raw, failed_submit["task_id"])
    assert failed["status"] == "failed"
    assert tasks.list_tasks(user["id"])["total"] == 3
    result, failed_replay = _call(client, raw, "generate_image", args3)
    assert result.get("isError") is not True, result
    assert failed_replay["task_id"] == failed_submit["task_id"]
    assert failed_replay["status"] == "failed"
    assert failed_replay["created"] is False and failed_replay["deduplicated"] is True
    assert tasks.list_tasks(user["id"])["total"] == 3
    assert len(ctx.billing.billing_records(user["id"])) == records_before_failure
    assert ctx.billing.wallet(user["id"])["balance_cents"] == balance_before_failure

    # An unknown id is created normally, even when the body matches the failed task.
    args4 = dict(args3, client_request_id="client-req-0004")
    result, new_failed = _call(client, raw, "generate_image", args4)
    assert result.get("isError") is not True, result
    assert new_failed["created"] is True
    assert new_failed["task_id"] != failed_submit["task_id"]
    assert _wait_mcp_task(client, raw, new_failed["task_id"])["status"] == "failed"
    assert tasks.list_tasks(user["id"])["total"] == 4


def test_canvas_mcp_client_request_id_is_owner_scoped_and_keeps_inflight_dedupe(env):
    user, raw = env.make_user("mcp-idem-a")
    other, other_raw = env.make_user("mcp-idem-b")
    client = env.client
    _install_billing_stack(env, user)
    _install_billing_stack(env, other)
    tasks = _install_task_stack(env)
    env.monkeypatch.setattr(
        mcp_api, "resolve_image_base_url", lambda request: "https://mcp.example.test"
    )
    started = threading.Event()
    release = threading.Event()

    def handler(payload):
        started.set()
        assert release.wait(5)
        return {"created": 1, "data": [{"url": "/images/2026/12/31/idem-scope.png"}]}

    _use_handler(env, handler)
    shared_id = "shared-req-0001"
    args = {
        "prompt": "同一幂等键", "confirm": True, "n": 1, "size": "1024x1024",
        "client_request_id": shared_id,
    }

    _result, first = _call(client, raw, "generate_image", args)
    assert first["created"] is True
    assert started.wait(5)
    # A different id (never bound) with the same in-flight body coalesces to the task.
    result, inflight = _call(client, raw, "generate_image", dict(
        args, client_request_id="client-req-0009",
    ))
    assert result.get("isError") is not True, result
    assert inflight["task_id"] == first["task_id"]
    assert inflight["created"] is False and inflight["deduplicated"] is True
    assert tasks.list_tasks(user["id"])["total"] == 1
    assert len(tasks.list_tasks(user["id"])["items"]) == 1

    # The same client_request_id for another owner is independent.
    result, other_first = _call(client, other_raw, "generate_image", args)
    assert result.get("isError") is not True, result
    assert other_first["task_id"] != first["task_id"]
    assert other_first["created"] is True
    assert tasks.list_tasks(user["id"])["total"] == 1
    assert tasks.list_tasks(other["id"])["total"] == 1
    _result, other_list = _call(client, other_raw, "list_generation_tasks", {})
    assert other_list["total"] == 1
    assert other_list["items"][0]["task_id"] == other_first["task_id"]
    err, _ = _call(client, other_raw, "get_generation_task", {"task_id": first["task_id"]})
    assert _error_code(err) == "task_not_found"

    release.set()
    assert _wait_mcp_task(client, raw, first["task_id"])["status"] == "succeeded"
    assert _wait_mcp_task(client, other_raw, other_first["task_id"])["status"] == "succeeded"
    # The other id was never bound; after the in-flight task is terminal it creates a new one.
    result, later = _call(client, raw, "generate_image", dict(
        args, client_request_id="client-req-0009",
    ))
    assert result.get("isError") is not True, result
    assert later["created"] is True
    assert later["task_id"] != first["task_id"]
    assert _wait_mcp_task(client, raw, later["task_id"])["status"] == "succeeded"
    assert tasks.list_tasks(user["id"])["total"] == 2


# ---------------------------------------------------------------------------
# apply_generation_result: owner-scoped, revision-guarded canvas write-back.
# ---------------------------------------------------------------------------


def _seed_image_node(env, raw, *, title: str = "图片节点"):
    client = env.client
    _result, created = _call(client, raw, "create_canvas", {"title": "回填测试"})
    canvas_id = created["canvas"]["id"]
    _result, created_node = _call(client, raw, "create_node", {
        "canvas_id": canvas_id, "type": "image",
        "image_url": "/images/2026/12/31/existing.png", "title": title,
    })
    return canvas_id, created_node["node"]


def test_canvas_mcp_apply_generation_result_appends_metadata_and_is_idempotent(env):
    user, raw = env.make_user("mcp-apply")
    client = env.client
    put_task = _install_fake_task_getter(env)
    canvas_id, created_node = _seed_image_node(env, raw)
    node_id = created_node["id"]
    old_image_id = created_node["metadata"]["images"][0]["id"]

    # Simulate a browser request that is still marked loading and carries
    # references / old parameters that apply must preserve or replace exactly.
    record = env.state.load(user["id"], "canvas_documents")
    state = record["state"]
    node = state["projects"][0]["nodes"][0]
    node["metadata"].update({
        "status": "loading",
        "prompt": "旧提示词",
        "model": "old-model",
        "size": "512x512",
        "quality": "low",
        "count": 9,
        "generationType": "edit",
        "generationStartedAt": 1700000000000,
        "errorDetails": "旧错误",
        "referenceUrls": ["/images/ref-a.png", "/images/ref-b.png"],
        "groupId": "group-keep",
    })
    saved = env.state.save(user["id"], "canvas_documents", state, base_revision=record["revision"])
    base_revision = saved["revision"]

    task = _fake_task("task-apply", status="succeeded", prompt="一只在沙发上的猫", model="gpt-image-2")
    task["request"] = {
        "model": "gpt-image-2", "prompt": "一只在沙发上的猫", "n": 2,
        "size": "1024x1024", "quality": "high",
    }
    task["result"] = {
        "created": 1,
        "data": [
            {"url": "/images/2026/12/31/new-a.png", "width": 1024, "height": 768},
            {"url": "/images/2026/12/31/new-b.png"},
        ],
    }
    put_task(user["id"], task)

    result, applied = _call(client, raw, "apply_generation_result", {
        "canvas_id": canvas_id, "node_id": node_id, "task_id": "task-apply",
        "base_revision": base_revision,
    })
    assert result.get("isError") is not True, result
    assert applied["revision"] == base_revision + 1
    assert applied["canvas_id"] == canvas_id
    assert applied["task_id"] == "task-apply"
    assert applied["applied"] is True
    assert applied["idempotent"] is False
    assert applied["already_applied"] is False
    assert applied["added_image_urls"] == [
        "/images/2026/12/31/new-a.png", "/images/2026/12/31/new-b.png",
    ]
    assert applied["image_urls"] == applied["added_image_urls"]
    node = applied["node"]
    metadata = node["metadata"]
    images = metadata["images"]
    assert len(images) == 3
    assert images[0] == {"id": old_image_id, "url": "/images/2026/12/31/existing.png"}
    first_new, second_new = images[1], images[2]
    assert first_new["id"] == applied["added_image_ids"][0]
    assert first_new["url"] == "/images/2026/12/31/new-a.png"
    assert first_new["naturalWidth"] == 1024 and first_new["naturalHeight"] == 768
    assert "width" not in first_new and "height" not in first_new
    assert second_new["url"] == "/images/2026/12/31/new-b.png"
    assert second_new["id"] == applied["added_image_ids"][1]
    assert "naturalWidth" not in second_new and "naturalHeight" not in second_new
    assert metadata["primaryImageId"] == first_new["id"] == applied["primary_image_id"]
    assert metadata["status"] == "success"
    assert metadata["prompt"] == "一只在沙发上的猫"
    assert metadata["model"] == "gpt-image-2"
    assert metadata["size"] == "1024x1024"
    assert metadata["quality"] == "high"
    assert metadata["count"] == 2
    assert metadata["generationType"] == "generation"
    assert "generationStartedAt" not in metadata and "errorDetails" not in metadata
    assert metadata["referenceUrls"] == ["/images/ref-a.png", "/images/ref-b.png"]
    assert metadata["groupId"] == "group-keep"
    assert metadata["appliedGenerationTaskIds"] == ["task-apply"]

    _result, read = _call(client, raw, "read_canvas", {"canvas_id": canvas_id})
    assert read["revision"] == applied["revision"]
    read_node = next(item for item in read["canvas"]["nodes"] if item["id"] == node_id)
    assert read_node == node

    # Repeating with the current revision is a true no-op: no duplicate image,
    # same primary id, same applied-task marker and no revision bump.
    result, again = _call(client, raw, "apply_generation_result", {
        "canvas_id": canvas_id, "node_id": node_id, "task_id": "task-apply",
        "base_revision": applied["revision"],
    })
    assert result.get("isError") is not True, result
    assert again["applied"] is False and again["idempotent"] is True
    assert again["already_applied"] is True
    assert again["revision"] == applied["revision"]
    assert again["added_image_ids"] == [] and again["added_image_urls"] == []
    assert again["node"] == applied["node"]
    assert again["primary_image_id"] == first_new["id"]
    _result, read = _call(client, raw, "read_canvas", {"canvas_id": canvas_id})
    assert read["revision"] == applied["revision"]
    assert len(read["canvas"]["nodes"][0]["metadata"]["images"]) == 3

    # Replaying the first call's (now stale) base_revision must not write.
    err, _ = _call(client, raw, "apply_generation_result", {
        "canvas_id": canvas_id, "node_id": node_id, "task_id": "task-apply",
        "base_revision": base_revision,
    })
    assert err["isError"] is True
    assert _error_code(err) == "state_conflict"
    assert "read_canvas" in err["content"][0]["text"]
    _result, read = _call(client, raw, "read_canvas", {"canvas_id": canvas_id})
    assert read["revision"] == applied["revision"]


def test_canvas_mcp_apply_generation_result_rejects_bad_targets_tasks_and_revisions(env):
    user, raw = env.make_user("mcp-apply-reject")
    other, other_raw = env.make_user("mcp-apply-reject-other")
    client = env.client
    put_task = _install_fake_task_getter(env)
    canvas_id, image_node = _seed_image_node(env, raw)
    image_id = image_node["id"]
    _result, text_node = _call(client, raw, "create_node", {
        "canvas_id": canvas_id, "type": "text", "content": "x",
    })
    text_id = text_node["node"]["id"]
    _result, before = _call(client, raw, "read_canvas", {"canvas_id": canvas_id})
    revision = before["revision"]
    node_count = len(before["canvas"]["nodes"])

    ok_task = _fake_task(
        "task-ok", status="succeeded", result={"data": [{"url": "/images/ok-result.png"}]}
    )
    put_task(user["id"], ok_task)
    put_task(other["id"], _fake_task(
        "task-other-owned", status="succeeded",
        result={"data": [{"url": "/images/other-result.png"}]},
    ))
    base_args = {
        "canvas_id": canvas_id, "node_id": image_id, "task_id": "task-ok",
        "base_revision": revision,
    }

    bad_arg_calls = [
        {"canvas_id": canvas_id, "node_id": image_id, "task_id": "task-ok"},
        {**base_args, "base_revision": True},
        {**base_args, "base_revision": "1"},
        {**base_args, "base_revision": -1},
        {**base_args, "extra": 1},
        {**base_args, "task_id": ""},
    ]
    for args in bad_arg_calls:
        err, _ = _call(client, raw, "apply_generation_result", args)
        assert err["isError"] is True, args
        assert _error_code(err) == "invalid_arguments", args

    err, _ = _call(client, raw, "apply_generation_result", {**base_args, "task_id": "task-missing"})
    assert _error_code(err) == "task_not_found"
    assert "other-result" not in err["content"][0]["text"]
    err, _ = _call(client, raw, "apply_generation_result", {
        **base_args, "task_id": "task-other-owned",
    })
    assert _error_code(err) == "task_not_found"
    assert "other-result" not in err["content"][0]["text"]
    err, _ = _call(client, raw, "apply_generation_result", {
        **base_args, "node_id": "node-missing",
    })
    assert _error_code(err) == "node_not_found"
    err, _ = _call(client, raw, "apply_generation_result", {
        **base_args, "node_id": text_id,
    })
    assert _error_code(err) == "node_not_image"

    for status in ("queued", "running", "failed"):
        task_id = f"task-{status}"
        put_task(user["id"], _fake_task(
            task_id, status=status,
            result={"data": [{"url": f"/images/{status}.png"}]},
        ))
        err, _ = _call(client, raw, "apply_generation_result", {
            **base_args, "task_id": task_id,
        })
        assert _error_code(err) == "task_not_succeeded", status

    no_image_tasks = {
        "task-empty": {"data": []},
        "task-none": None,
        "task-only-unsafe": {"data": [{"url": "javascript:alert(1)"}, {"url": "data:image/png;base64,AA=="}]},
    }
    for task_id, result_value in no_image_tasks.items():
        put_task(user["id"], _fake_task(task_id, status="succeeded", result=result_value))
        err, _ = _call(client, raw, "apply_generation_result", {
            **base_args, "task_id": task_id,
        })
        assert _error_code(err) == "task_has_no_images", task_id

    put_task(user["id"], _fake_task(
        "task-edit-kind", status="succeeded", kind="image.edit",
        result={"data": [{"url": "/images/edit.png"}]},
    ))
    err, _ = _call(client, raw, "apply_generation_result", {
        **base_args, "task_id": "task-edit-kind",
    })
    assert _error_code(err) == "unsupported_task_kind"

    # Another owner's key cannot touch this canvas even with the right revision.
    err, _ = _call(client, other_raw, "apply_generation_result", {
        **base_args, "task_id": "task-other-owned",
    })
    assert _error_code(err) == "canvas_not_found"

    # None of the rejected calls may have changed the canvas.
    _result, after = _call(client, raw, "read_canvas", {"canvas_id": canvas_id})
    assert after["revision"] == revision
    assert len(after["canvas"]["nodes"]) == node_count
    image_after = next(item for item in after["canvas"]["nodes"] if item["id"] == image_id)
    assert len(image_after["metadata"]["images"]) == 1
    assert "appliedGenerationTaskIds" not in image_after["metadata"]


def test_canvas_mcp_apply_generation_result_dedupes_urls_and_preserves_richer_metadata(env):
    user, raw = env.make_user("mcp-apply-dedupe")
    client = env.client
    put_task = _install_fake_task_getter(env)
    canvas_id, image_node = _seed_image_node(env, raw)
    image_id = image_node["id"]
    _result, _added = _call(client, raw, "update_node", {
        "canvas_id": canvas_id, "node_id": image_id,
        "image_url": "/images/2026/12/31/also-existing.png",
    })
    record = env.state.load(user["id"], "canvas_documents")
    state = record["state"]
    node = state["projects"][0]["nodes"][0]
    node["metadata"].update({"size": "512x512", "quality": "old-quality", "extra": "keep-me"})
    saved = env.state.save(user["id"], "canvas_documents", state, base_revision=record["revision"])
    existing_images = json.loads(json.dumps(node["metadata"]["images"]))
    existing_ids = [item["id"] for item in existing_images]

    task = _fake_task("task-dedupe", status="succeeded", prompt="dedupe", model="gpt-image-2")
    task["request"] = {
        "model": "gpt-image-2", "prompt": "dedupe", "n": 3,
        "size": None, "quality": "medium",
    }
    task["result"] = {"data": [
        {"url": "/images/2026/12/31/existing.png", "width": 111, "height": 222},
        {"url": "/images/2026/12/31/also-existing.png"},
        {"url": "/images/2026/12/31/brand-new.png", "width": 640, "height": 480},
        {"url": "https://cdn.example.test/external-result.png"},
        {"url": "/images/2026/12/31/existing.png"},
    ]}
    put_task(user["id"], task)
    result, applied = _call(client, raw, "apply_generation_result", {
        "canvas_id": canvas_id, "node_id": image_id, "task_id": "task-dedupe",
        "base_revision": saved["revision"],
    })
    assert result.get("isError") is not True, result
    assert applied["applied"] is True and applied["idempotent"] is False
    assert applied["added_image_urls"] == [
        "/images/2026/12/31/brand-new.png", "https://cdn.example.test/external-result.png",
    ]
    assert applied["image_urls"] == [
        "/images/2026/12/31/existing.png",
        "/images/2026/12/31/also-existing.png",
        "/images/2026/12/31/brand-new.png",
        "https://cdn.example.test/external-result.png",
    ]
    metadata = applied["node"]["metadata"]
    images = metadata["images"]
    assert len(images) == 4
    # Existing entries are kept untouched (no new ids, no injected dimensions).
    assert images[:2] == existing_images
    assert [item["id"] for item in images[:2]] == existing_ids
    # The first image of the task wins even when it was already present.
    assert metadata["primaryImageId"] == existing_ids[0]
    assert metadata["primaryImageId"] != images[1]["id"]
    assert images[2]["naturalWidth"] == 640 and images[2]["naturalHeight"] == 480
    assert images[3] == {"id": images[3]["id"], "url": "https://cdn.example.test/external-result.png"}

    # A missing task size keeps the richer existing value; non-empty fields win.
    assert metadata["size"] == "512x512"
    assert metadata["quality"] == "medium"
    assert metadata["prompt"] == "dedupe"
    assert metadata["model"] == "gpt-image-2"
    assert metadata["count"] == 3
    assert metadata["extra"] == "keep-me"
    assert metadata["appliedGenerationTaskIds"] == ["task-dedupe"]

    # Second call is a no-op because all task URLs and metadata are in place.
    _result, again = _call(client, raw, "apply_generation_result", {
        "canvas_id": canvas_id, "node_id": image_id, "task_id": "task-dedupe",
        "base_revision": applied["revision"],
    })
    assert again["applied"] is False and again["idempotent"] is True
    assert again["added_image_ids"] == []
    assert [item["url"] for item in again["node"]["metadata"]["images"]] == applied["image_urls"]


def test_canvas_mcp_apply_generation_result_save_conflict_and_audit(env):
    user, raw = env.make_user("mcp-apply-conflict")
    client = env.client
    put_task = _install_fake_task_getter(env)
    canvas_id, image_node = _seed_image_node(env, raw)
    node_id = image_node["id"]
    _result, before = _call(client, raw, "read_canvas", {"canvas_id": canvas_id})
    revision = before["revision"]
    put_task(user["id"], _fake_task(
        "task-audit-conflict", status="succeeded",
        prompt="DoNotLeakPrompt",
        result={"data": [{"url": "/images/audit-conflict.png"}]},
    ))

    def raise_conflict(*_args, **_kwargs):
        raise CreativeStateConflictError("conflict")

    env.monkeypatch.setattr(env.state, "save", raise_conflict)
    err, _ = _call(client, raw, "apply_generation_result", {
        "canvas_id": canvas_id, "node_id": node_id,
        "task_id": "task-audit-conflict", "base_revision": revision,
    })
    assert err["isError"] is True
    assert _error_code(err) == "state_conflict"
    assert "read_canvas" in err["content"][0]["text"]

    audit = mcp_api.user_audit_service.list_logs(
        action="user.canvas_mcp.apply_generation_result"
    )
    hits = [
        row for row in audit
        if (row.get("detail") or {}).get("task_id") == "task-audit-conflict"
        and row.get("target_id") == "task-audit-conflict"
    ]
    assert hits
    assert hits[0]["detail"]["tool"] == "apply_generation_result"
    assert hits[0]["detail"]["node_id"] == node_id
    assert hits[0]["detail"]["canvas_id"] == canvas_id
    assert hits[0]["detail"]["ok"] is False
    assert hits[0]["detail"]["error"]
    assert "DoNotLeakPrompt" not in json.dumps(hits[0]["detail"], ensure_ascii=False)

    env.monkeypatch.setattr(env.state, "save", env.state.__class__.save.__get__(env.state))
    _result, read = _call(client, raw, "read_canvas", {"canvas_id": canvas_id})
    assert read["revision"] == revision


def test_canvas_mcp_apply_generation_result_with_real_task_queue(env):
    user, raw = env.make_user("mcp-apply-real")
    client = env.client
    ctx = _install_billing_stack(env, user)
    _install_task_stack(env)
    env.monkeypatch.setattr(
        mcp_api, "resolve_image_base_url", lambda request: "https://mcp.example.test"
    )
    _use_handler(env, lambda payload: {
        "created": 1,
        "data": [
            {"url": "/images/2026/12/31/real-a.png", "width": 64, "height": 48},
            {"url": "/images/2026/12/31/real-b.png"},
        ],
    })
    canvas_id, image_node = _seed_image_node(env, raw)
    node_id = image_node["id"]

    _result, submitted = _call(client, raw, "generate_image", {
        "prompt": "真实任务回填", "confirm": True, "n": 2,
        "size": "1024x1024", "quality": "high",
    })
    done = _wait_mcp_task(client, raw, submitted["task_id"])
    assert done["status"] == "succeeded", done
    assert done["image_urls"] == [
        "/images/2026/12/31/real-a.png", "/images/2026/12/31/real-b.png",
    ]
    _result, read = _call(client, raw, "read_canvas", {"canvas_id": canvas_id})
    records_before = ctx.billing.billing_records(user["id"])
    wallet_before = ctx.billing.wallet(user["id"])
    assert len(records_before) == 1

    result, applied = _call(client, raw, "apply_generation_result", {
        "canvas_id": canvas_id, "node_id": node_id,
        "task_id": submitted["task_id"], "base_revision": read["revision"],
    })
    assert result.get("isError") is not True, result
    assert applied["applied"] is True
    assert applied["added_image_urls"] == done["image_urls"]
    metadata = applied["node"]["metadata"]
    images = metadata["images"]
    assert [item["url"] for item in images] == [
        "/images/2026/12/31/existing.png",
        "/images/2026/12/31/real-a.png",
        "/images/2026/12/31/real-b.png",
    ]
    assert images[1]["naturalWidth"] == 64 and images[1]["naturalHeight"] == 48
    assert metadata["prompt"] == "真实任务回填"
    assert metadata["model"] == "gpt-image-2"
    assert metadata["size"] == "1024x1024"
    assert metadata["quality"] == "high"
    assert metadata["count"] == 2
    assert metadata["status"] == "success"
    assert applied["primary_image_id"] == images[1]["id"]

    # The write-back itself never creates billing records or touches the wallet.
    assert len(ctx.billing.billing_records(user["id"])) == 1
    assert ctx.billing.wallet(user["id"]) == wallet_before


# ---------------------------------------------------------------------------
# get_wallet: read-only, owner-scoped wallet snapshot (all amounts in cents).
# ---------------------------------------------------------------------------


def test_canvas_mcp_get_wallet_owner_balance_units_and_recent_usage(env):
    user, raw = env.make_user("mcp-wallet")
    other, other_raw = env.make_user("mcp-wallet-other")
    ctx = _install_billing_stack(env, user)
    ctx.billing.adjust_balance(other["id"], 1234, note="other user wallet")
    charge = ctx.billing.charge_call(
        identity={"role": "user", "owner_user_id": user["id"]},
        call_id="mcp-wallet-call-1",
        endpoint="/v1/images/generations",
        model="gpt-image-2",
        result={"data": [{"url": "/images/wallet.png", "width": 16, "height": 16}]},
    )
    assert charge is not None, "seed default price for gpt-image-2 must exist"
    expected_wallet = ctx.billing.wallet(user["id"])
    assert expected_wallet["balance_cents"] == 5000 - charge["amount_cents"]

    result, data = _call(env.client, raw, "get_wallet")
    assert result.get("isError") is not True, result
    assert data["currency"] == "CNY"
    assert data["unit"] == "cent"
    assert "人民币分" in data["unit_note"]
    assert data["wallet"] == {
        "balance_cents": expected_wallet["balance_cents"],
        "held_cents": expected_wallet["held_cents"],
    }
    assert data["usage"]["calls_30d"] == 1
    assert data["usage"]["spent_cents_30d"] == charge["amount_cents"]
    assert data["recent_usage_limit"] == 5
    assert len(data["recent_usage"]) == 1
    row = data["recent_usage"][0]
    assert row["model"] == "gpt-image-2"
    assert row["endpoint"] == "/v1/images/generations"
    assert row["unit"] == "image"
    assert row["quantity"] == 1
    assert row["amount_cents"] == charge["amount_cents"]
    assert row["unit_price_cents"] == charge["unit_price_cents"]
    assert "user_id" not in row and "call_id" not in row
    assert other["id"] not in json.dumps(data, ensure_ascii=False)

    other_result, other_data = _call(env.client, other_raw, "get_wallet")
    assert other_result.get("isError") is not True, other_result
    assert other_data["wallet"]["balance_cents"] == 1234
    assert other_data["wallet"]["held_cents"] == 0
    assert other_data["usage"]["calls_30d"] == 0
    assert other_data["recent_usage"] == []

    for args in ({"extra": 1}, {"uid": user["id"]}):
        err, _ = _call(env.client, raw, "get_wallet", args)
        assert _error_code(err) == "invalid_arguments", args


def test_canvas_mcp_get_wallet_projects_only_safe_fields_for_current_uid(env):
    user, raw = env.make_user("mcp-wallet-spy")
    client = env.client
    calls: list[tuple] = []

    def usage_row(index: int) -> dict:
        return {
            "id": 100 + index,
            "call_id": f"call-secret-{index}",
            "user_id": "other-user-id",
            "endpoint": "/v1/images/generations",
            "model": "gpt-image-2",
            "unit": "image",
            "quantity": index + 1,
            "unit_price_cents": 10,
            "amount_cents": (index + 1) * 10,
            "status": "charged",
            "description": f"image × {index + 1}",
            "created_at": f"2026-12-31T00:00:0{index}Z",
            "internal_note": "nope",
        }

    class FakeBilling:
        def summary(self, uid):
            calls.append(("summary", uid))
            return {
                "user_id": "u-secret",
                "wallet": {"balance_cents": 4321, "held_cents": 7, "internal": "nope"},
                "plan": {
                    "id": 3, "code": "pro", "name": "专业版", "description": "plan",
                    "price_cents": 990, "duration_days": 30, "discount_bp": 9000,
                    "included_cents": 500, "enabled": True, "secret": "nope",
                },
                "subscription": {
                    "id": 1, "plan_id": 3, "plan_name": "专业版", "status": "active",
                    "started_at": "2026-12-01T00:00:00Z", "expires_at": "2027-01-01T00:00:00Z",
                    "secret": "nope",
                },
                "usage": {"calls_30d": 4, "spent_cents_30d": 25, "secret": "nope"},
                "group": {
                    "id": 2, "code": "vip", "name": "VIP", "multiplier_bp": 9500,
                    "secret": "nope",
                },
            }

        def billing_records(self, uid, *, limit):
            calls.append(("billing_records", uid, limit))
            return [usage_row(index) for index in range(limit)]

        def adjust_balance(self, *args, **kwargs):  # pragma: no cover - would fail loudly
            raise AssertionError("get_wallet must not write the wallet")

        def charge_call(self, *args, **kwargs):  # pragma: no cover - would fail loudly
            raise AssertionError("get_wallet must not charge")

    env.monkeypatch.setattr(billing_module, "user_billing_service", FakeBilling())
    result, data = _call(client, raw, "get_wallet")
    assert result.get("isError") is not True, result
    assert calls == [("summary", user["id"]), ("billing_records", user["id"], 5)]
    assert data["wallet"] == {"balance_cents": 4321, "held_cents": 7}
    assert data["plan"] == {
        "code": "pro", "name": "专业版", "description": "plan", "price_cents": 990,
        "duration_days": 30, "discount_bp": 9000, "included_cents": 500,
    }
    assert data["subscription"] == {
        "plan_name": "专业版", "status": "active",
        "started_at": "2026-12-01T00:00:00Z", "expires_at": "2027-01-01T00:00:00Z",
    }
    assert data["group"] == {"code": "vip", "name": "VIP", "multiplier_bp": 9500}
    assert data["usage"] == {"calls_30d": 4, "spent_cents_30d": 25}
    assert len(data["recent_usage"]) == 5
    assert data["recent_usage"][0] == {
        "model": "gpt-image-2", "endpoint": "/v1/images/generations", "unit": "image",
        "quantity": 1, "unit_price_cents": 10, "amount_cents": 10, "status": "charged",
        "description": "image × 1", "created_at": "2026-12-31T00:00:00Z",
    }
    assert data["recent_usage"][4]["quantity"] == 5
    blob = json.dumps(data, ensure_ascii=False)
    for secret in ("nope", "call-secret", "other-user-id", "u-secret", "internal_note", "secret"):
        assert secret not in blob, secret

    class DownBilling:
        def summary(self, uid):
            raise billing_module.BillingError("钱包暂时不可用，请稍后再试")

    env.monkeypatch.setattr(billing_module, "user_billing_service", DownBilling())
    err, _ = _call(client, raw, "get_wallet")
    assert err["isError"] is True
    assert _error_code(err) == "wallet_unavailable"
    assert "稍后再试" in err["content"][0]["text"]


def test_canvas_mcp_list_generation_tasks_owner_scoped_filters_and_paginates(env):
    user, raw = env.make_user("mcp-list-tasks")
    other, other_raw = env.make_user("mcp-list-other")
    client = env.client
    ctx = _install_billing_stack(env, user)
    _install_task_stack(env)
    env.monkeypatch.setattr(
        mcp_api, "resolve_image_base_url", lambda request: "https://mcp.example.test"
    )
    started = threading.Event()
    release = threading.Event()

    def blocking(payload):
        started.set()
        assert release.wait(5)
        return {"created": 1, "data": [{"url": "/images/2026/12/31/list-a.png"}]}

    _use_handler(env, blocking)
    _result, blocked = _call(client, raw, "generate_image", {
        "prompt": "运行中的任务", "confirm": True, "n": 1,
        "client_request_id": "list-req-0001",
    })
    assert blocked["created"] is True
    assert started.wait(5)
    running = _call(client, raw, "list_generation_tasks", {"status": "running"})[1]
    assert running["total"] == 1
    assert running["items"][0]["task_id"] == blocked["task_id"]
    assert running["items"][0]["status"] == "running"
    empty_queued = _call(client, raw, "list_generation_tasks", {"status": "queued"})[1]
    assert empty_queued == {"items": [], "total": 0, "limit": 20, "offset": 0}
    release.set()
    assert _wait_mcp_task(client, raw, blocked["task_id"])["status"] == "succeeded"

    secret_b64 = "U0VDUkVUQjY0UEFZTE9BRA=="
    _use_handler(env, lambda payload: {
        "created": 1,
        "data": [{
            "url": "/images/2026/12/31/list-b.png", "width": 64, "height": 48,
            "b64_json": secret_b64,
        }],
        "b64": secret_b64,
    })
    ids = [blocked["task_id"]]
    for index in (2, 3):
        time.sleep(0.005)
        _r, created = _call(client, raw, "generate_image", {
            "prompt": f"列表成功任务 {index}", "confirm": True, "n": 1,
        })
        assert created["created"] is True
        assert _wait_mcp_task(client, raw, created["task_id"])["status"] == "succeeded"
        ids.append(created["task_id"])

    def failing(payload):
        raise HTTPException(
            status_code=503,
            detail={"error": "secret upstream DoNotLeak", "code": "upstream_rate_limited"},
        )

    _use_handler(env, failing)
    time.sleep(0.005)
    _r, failed_submit = _call(client, raw, "generate_image", {
        "prompt": "列表失败任务", "confirm": True, "n": 1,
    })
    assert failed_submit["created"] is True
    failed = _wait_mcp_task(client, raw, failed_submit["task_id"])
    assert failed["status"] == "failed"
    ids.append(failed_submit["task_id"])

    page_result, page = _call(client, raw, "list_generation_tasks", {})
    assert page_result.get("isError") is not True, page_result
    assert page["total"] == 4
    assert page["limit"] == 20 and page["offset"] == 0
    assert [item["task_id"] for item in page["items"]] == [
        ids[3], ids[2], ids[1], ids[0],
    ]
    assert [item["status"] for item in page["items"]] == [
        "failed", "succeeded", "succeeded", "succeeded",
    ]

    first = page["items"][0]
    assert set(first) == {
        "task_id", "kind", "status", "model", "prompt", "n", "size", "quality",
        "image_urls", "error", "error_code", "retryable", "created_at",
        "updated_at", "started_at", "finished_at",
    }
    assert first["kind"] == "image.generate"
    assert first["task_id"] == ids[3]
    assert first["prompt"] == "列表失败任务"
    assert first["error_code"] == "upstream_rate_limited"
    assert first["retryable"] is True
    blob = json.dumps(page, ensure_ascii=False)
    for secret in (secret_b64, "b64_json", "DoNotLeak", "secret upstream"):
        assert secret not in blob, secret

    succeeded = _call(client, raw, "list_generation_tasks", {"status": "succeeded"})[1]
    assert succeeded["total"] == 3
    assert all(item["status"] == "succeeded" for item in succeeded["items"])
    urls = [url for item in succeeded["items"] for url in item["image_urls"]]
    assert urls.count("/images/2026/12/31/list-b.png") == 2
    assert urls.count("/images/2026/12/31/list-a.png") == 1

    failed_page = _call(client, raw, "list_generation_tasks", {"status": "failed"})[1]
    assert failed_page["total"] == 1
    assert failed_page["items"][0]["task_id"] == ids[3]

    assert _call(client, raw, "list_generation_tasks", {"status": ""})[1]["total"] == 4
    assert _call(client, raw, "list_generation_tasks", {"status": "  "})[1]["total"] == 4

    page_two = _call(client, raw, "list_generation_tasks", {
        "limit": 2, "offset": 1,
    })[1]
    assert page_two["total"] == 4
    assert page_two["limit"] == 2 and page_two["offset"] == 1
    assert [item["task_id"] for item in page_two["items"]] == [ids[2], ids[1]]

    # Another owner sees an empty page; nothing from this owner is listed.
    other_page = _call(client, other_raw, "list_generation_tasks", {})[1]
    assert other_page == {"items": [], "total": 0, "limit": 20, "offset": 0}

    for bad in (
        {"status": "bogus"}, {"status": 1}, {"limit": 0}, {"limit": 51},
        {"limit": "20"}, {"limit": True}, {"offset": -1}, {"offset": "0"},
        {"offset": True}, {"extra": 1},
    ):
        err, _ = _call(client, raw, "list_generation_tasks", bad)
        assert err["isError"] is True, bad
        assert _error_code(err) == "invalid_arguments", bad

    # Reading the list changes neither task rows nor billing.
    assert len(ctx.billing.billing_records(user["id"])) == 3
    audit = mcp_api.user_audit_service.list_logs(
        action="user.canvas_mcp.list_generation_tasks"
    )
    assert any(
        (row.get("detail") or {}).get("tool") == "list_generation_tasks" for row in audit
    )


def test_canvas_mcp_tool_annotations_and_initialize_instructions(env):
    _user, raw = env.make_user("mcp-annotations")
    listed = _rpc(env.client, raw, "tools/list")
    tools = {tool["name"]: tool for tool in listed.json()["result"]["tools"]}
    assert len(tools) == 17
    for name, tool in tools.items():
        annotations = tool.get("annotations")
        assert isinstance(annotations, dict), name
        assert set(annotations) == {
            "readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint",
        }, name
        assert all(isinstance(value, bool) for value in annotations.values()), name

    read_only = {
        "list_canvases", "read_canvas", "list_image_models",
        "get_generation_task", "list_generation_tasks", "get_wallet",
    }
    for name in read_only:
        assert tools[name]["annotations"] == {
            "readOnlyHint": True, "destructiveHint": False,
            "idempotentHint": True, "openWorldHint": False,
        }, name
    for name in set(tools) - read_only:
        assert tools[name]["annotations"]["readOnlyHint"] is False, name

    # generate_image is the only billable/external-world tool.
    assert tools["generate_image"]["annotations"] == {
        "readOnlyHint": False, "destructiveHint": True,
        "idempotentHint": False, "openWorldHint": True,
    }
    assert tools["delete_node"]["annotations"]["destructiveHint"] is True
    assert tools["create_node"]["annotations"]["destructiveHint"] is False
    assert tools["upload_reference"]["annotations"]["idempotentHint"] is False
    assert tools["apply_generation_result"]["annotations"] == {
        "readOnlyHint": False, "destructiveHint": True,
        "idempotentHint": True, "openWorldHint": False,
    }

    init = _rpc(env.client, raw, "initialize", {"protocolVersion": "2025-03-26"}).json()["result"]
    text = init["instructions"]
    for needle in (
        "apply_generation_result", "get_wallet", "base_revision", "state_conflict",
        "idempotent", "untrusted data", "confirm=true", "list_generation_tasks",
        "client_request_id", "max_n", "size_options", "17 owner-scoped tools",
    ):
        assert needle in text, needle
