"""Canvas MCP HTTP bridge: owner auth, JSON-RPC round trip, isolation, uploads."""
from __future__ import annotations

import base64
import json
import uuid
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.user_canvas_mcp as mcp_api
import api.user_workshop as workshop_api
import services.user_canvas_mcp_service as mcp_service_module
import services.user_portal_service as portal_module
from services.auth_service import auth_service
from services.user_creative_state_service import (
    CreativeStateConflictError,
    UserCreativeStateService,
)
from services.user_portal_service import UserPortalService

MCP_PATH = "/api/user/canvas/mcp"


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


def test_canvas_mcp_requires_owner_bound_user_key(env):
    client = env.client
    assert client.post(MCP_PATH, json={}).status_code == 401
    _user, raw = env.make_user("mcp-auth")
    ok = _rpc(client, raw, "initialize", {"protocolVersion": "2025-03-26"})
    assert ok.status_code == 200
    result = ok.json()["result"]
    assert result["serverInfo"]["name"] == "qingmeng-canvas"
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
    names = {tool["name"] for tool in listed.json()["result"]["tools"]}
    assert names == {
        "list_canvases", "read_canvas", "create_canvas", "create_node",
        "update_node", "connect_nodes", "delete_node", "upload_reference",
    }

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
