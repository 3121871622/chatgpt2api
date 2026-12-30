"""Canvas MCP endpoint: stateless Streamable HTTP JSON-RPC 2.0 over POST.

Authentication deliberately accepts **owner-bound user portal API keys** only
(role=user + owner_user_id, active owner).  Admin/legacy/unowned keys cannot
reach another user's canvas.  The same key can already call the gateway; this
bridge adds only the MCP tool surface scoped to its own owner's
``canvas_documents`` state.  No cookie/CSRF bypass and no arbitrary URL fetch:
image references must be local ``/images/`` URLs, and uploads arrive as
explicit base64 bytes saved through the existing canvas upload helper.
"""
from __future__ import annotations

import json
import os
import threading
import time
from collections import deque
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from api.support import get_request_client_ip, require_identity, resolve_image_base_url
from services.config import config
from services.user_audit_service import user_audit_service
from services.user_canvas_mcp_service import (
    TOOL_DEFINITIONS,
    CanvasMcpError,
    canvas_mcp_service,
)
from services.user_portal_service import user_portal_service
from utils.log import logger

DEFAULT_RATE_LIMIT_PER_MINUTE = 120

_rate_lock = threading.Lock()
_rate_calls: dict[str, deque[float]] = {}


def reset_rate_limits() -> None:
    """Test helper; production callers should not need this."""
    with _rate_lock:
        _rate_calls.clear()


def _rate_limit_per_minute() -> int:
    try:
        value = int(os.getenv("QINGMENG_CANVAS_MCP_RATE_LIMIT", str(DEFAULT_RATE_LIMIT_PER_MINUTE)))
        return max(1, min(value, 10_000))
    except ValueError:
        return DEFAULT_RATE_LIMIT_PER_MINUTE


def _check_rate_limit(uid: str) -> None:
    now = time.monotonic()
    limit = _rate_limit_per_minute()
    with _rate_lock:
        bucket = _rate_calls.setdefault(uid, deque())
        while bucket and now - bucket[0] >= 60.0:
            bucket.popleft()
        if len(bucket) >= limit:
            raise HTTPException(
                status_code=429,
                detail={"error": "Canvas MCP 调用过于频繁，请稍后重试", "code": "mcp_rate_limited"},
                headers={"Retry-After": "60"},
            )
        bucket.append(now)


def _require_canvas_mcp_user(authorization: str | None) -> dict[str, Any]:
    if not authorization:
        raise HTTPException(
            status_code=401,
            detail={"error": "需要 Authorization: Bearer <用户端 API 密钥>"},
            headers={"WWW-Authenticate": "Bearer"},
        )
    identity = require_identity(authorization)
    if str(identity.get("role") or "") != "user":
        raise HTTPException(status_code=403, detail={"error": "Canvas MCP 只接受用户端 API 密钥"})
    owner = str(identity.get("owner_user_id") or "").strip()
    if not owner:
        raise HTTPException(status_code=403, detail={"error": "Canvas MCP 需要绑定用户账号的 API 密钥"})
    user = user_portal_service.get_user(owner)
    if not user or str(user.get("status") or "") != "active":
        raise HTTPException(status_code=403, detail={"error": "用户账号已停用"})
    return user


def _rpc_error(request_id: object, code: int, message: str, data: object = None) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": error}


def _rpc_result(request_id: object, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _tool_audit(
    user: dict[str, Any],
    tool_name: str,
    args: dict[str, Any],
    *,
    ok: bool,
    error: str = "",
    ip: str = "",
) -> None:
    canvas_id = str(args.get("canvas_id") or "")[:160]
    node_id = str(args.get("node_id") or "")[:160]
    detail: dict[str, Any] = {"tool": tool_name[:80], "ok": bool(ok)}
    if canvas_id:
        detail["canvas_id"] = canvas_id
    if node_id:
        detail["node_id"] = node_id
    if error:
        detail["error"] = str(error)[:300]
    try:
        user_audit_service.record(
            user,
            f"user.canvas_mcp.{tool_name}",
            target_type="canvas",
            target_id=canvas_id or str(user.get("id") or ""),
            summary=f"Canvas MCP：{tool_name} {'成功' if ok else '失败'}",
            detail=detail,
            ip=ip,
        )
    except Exception as exc:  # pragma: no cover - audit must never break the call
        try:
            logger.warning({"event": "canvas_mcp_audit_failed", "error": str(exc)[:200]})
        except Exception:
            pass


async def _handle_message(
    message: object,
    *,
    user: dict[str, Any],
    base_url: str,
    ip: str,
) -> dict[str, Any] | None:
    if not isinstance(message, dict):
        return _rpc_error(None, -32600, "Invalid Request")
    request_id = message.get("id")
    is_notification = "id" not in message
    if message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return None if is_notification else _rpc_error(request_id, -32600, "Invalid Request")
    method = message["method"]
    if method.startswith("notifications/"):
        return None
    params = message.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return _rpc_error(request_id, -32602, "Invalid params")
    if method == "initialize":
        protocol = params.get("protocolVersion")
        protocol = protocol if isinstance(protocol, str) and protocol.strip() else "2025-03-26"
        return _rpc_result(request_id, {
            "protocolVersion": protocol,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "qingmeng-canvas", "version": str(getattr(config, "app_version", "") or "")},
            "instructions": (
                "Read the user's infinite canvas with list_canvases/read_canvas. "
                "Write through create_canvas/update_canvas/create_node/update_node/connect_nodes/"
                "delete_node/group_nodes/ungroup_nodes; upload_reference stores local image bytes. "
                "update_canvas requires base_revision from read_canvas; on state_conflict, "
                "re-read and retry rather than reusing stale ids/revisions. "
                "group_nodes follows the browser group geometry and sets child metadata.groupId; "
                "ungroup_nodes clears those references. "
                "Images must use local /images/ URLs; upload_reference accepts base64 image bytes. "
                "Node/edge ids come from read_canvas; do not fabricate them. "
                "Do not claim a generation or billing action: this bridge edits canvas state only."
            ),
        })
    if method == "ping":
        return _rpc_result(request_id, {})
    if method == "tools/list":
        return _rpc_result(request_id, {"tools": TOOL_DEFINITIONS})
    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments")
        if not isinstance(name, str) or not name:
            return _rpc_error(request_id, -32602, "Invalid params: missing tool name")
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            return _rpc_error(request_id, -32602, "Invalid params: arguments must be an object")
        uid = str(user.get("id") or "")
        try:
            result = await run_in_threadpool(
                canvas_mcp_service.call_tool,
                uid,
                name,
                arguments,
                base_url=base_url,
            )
        except CanvasMcpError as exc:
            await run_in_threadpool(
                _tool_audit, user, name, arguments, ok=False, error=str(exc), ip=ip
            )
            return _rpc_result(request_id, {
                "content": [{"type": "text", "text": str(exc)}],
                "isError": True,
                "structuredContent": {"error": {"code": exc.code, "message": str(exc)}},
            })
        except Exception as exc:  # noqa: BLE001 - tools must not crash the transport
            try:
                logger.warning({
                    "event": "canvas_mcp_tool_failed",
                    "tool": name,
                    "error_type": type(exc).__name__,
                    "error": str(exc)[:300],
                })
            except Exception:
                pass
            await run_in_threadpool(
                _tool_audit, user, name, arguments, ok=False, error="tool_execution_failed", ip=ip
            )
            return _rpc_result(request_id, {
                "content": [{"type": "text", "text": "Canvas MCP 工具执行失败，请稍后重试"}],
                "isError": True,
                "structuredContent": {
                    "error": {"code": "tool_execution_failed", "message": "Canvas MCP 工具执行失败，请稍后重试"}
                },
            })
        await run_in_threadpool(_tool_audit, user, name, arguments, ok=True, ip=ip)
        text = json.dumps(result, ensure_ascii=False)
        return _rpc_result(request_id, {
            "content": [{"type": "text", "text": text}],
            "structuredContent": result,
        })
    return _rpc_error(request_id, -32601, "Method not found")


def create_router() -> APIRouter:
    router = APIRouter()

    @router.post("/api/user/canvas/mcp")
    async def user_canvas_mcp(request: Request):
        """Stateless HTTP JSON-RPC endpoint for external MCP clients."""
        user = _require_canvas_mcp_user(request.headers.get("authorization"))
        uid = str(user.get("id") or "")
        if not uid:
            raise HTTPException(status_code=401, detail={"error": "无法识别用户"})
        _check_rate_limit(uid)
        try:
            payload = await request.json()
        except Exception:
            return JSONResponse(
                _rpc_error(None, -32700, "Parse error"),
                status_code=400,
                headers={"Cache-Control": "no-store"},
            )
        base_url = resolve_image_base_url(request)
        ip = get_request_client_ip() or (request.client.host if request.client else "")
        if isinstance(payload, list):
            if not payload:
                return JSONResponse(
                    _rpc_error(None, -32600, "Invalid Request"),
                    status_code=400,
                    headers={"Cache-Control": "no-store"},
                )
            responses = []
            for item in payload:
                response = await _handle_message(item, user=user, base_url=base_url, ip=ip)
                if response is not None:
                    responses.append(response)
            if not responses:
                return Response(status_code=202, headers={"Cache-Control": "no-store"})
            return JSONResponse(responses, headers={"Cache-Control": "no-store"})
        response = await _handle_message(payload, user=user, base_url=base_url, ip=ip)
        if response is None:
            return Response(status_code=202, headers={"Cache-Control": "no-store"})
        return JSONResponse(response, headers={"Cache-Control": "no-store"})

    return router


__all__ = ["create_router", "reset_rate_limits"]
