"""Owner-scoped Canvas MCP tools (Streamable HTTP transport is in the API layer).

The MCP bridge deliberately reuses the existing ``canvas_documents`` creative
state instead of introducing a second canvas database.  It never accepts a
caller-supplied owner id: the API layer resolves the owner from a user-bound
API key and passes that id in here.

Writes use the state service's revision guard.  If the browser saved the
canvas between our load and save, the tool call fails with ``state_conflict``
instead of overwriting the user's edits.
"""
from __future__ import annotations

import base64
import binascii
import math
import uuid
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

from services.user_creative_state_service import (
    CreativeStateConflictError,
    CreativeStateError,
    user_creative_state_service,
)

CANVAS_MCP_NAMESPACE = "canvas_documents"
MAX_TEXT = 50_000
MAX_TITLE = 200
MAX_IMAGE_URL = 4_096
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
MAX_REFERENCE_URLS = 10


class CanvasMcpError(ValueError):
    """A safe, tool-call-level error returned to the MCP client."""

    def __init__(self, message: str, code: str = "canvas_mcp_error", status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4()}"


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _number(value: object, name: str, *, default: float, low: float, high: float) -> int | float:
    if value is None:
        return default
    if not _is_number(value):
        raise CanvasMcpError(f"{name} 必须是有限数字", "invalid_arguments")
    result = float(value)
    if result < low or result > high:
        raise CanvasMcpError(f"{name} 超出范围（{low}..{high}）", "invalid_arguments")
    return int(result) if result.is_integer() else result


def _text(value: object, name: str, *, max_length: int, default: str | None = None, required: bool = False) -> str:
    if value is None:
        if required or default is None:
            raise CanvasMcpError(f"缺少参数 {name}", "invalid_arguments")
        return default
    if not isinstance(value, str):
        raise CanvasMcpError(f"{name} 必须是字符串", "invalid_arguments")
    result = value.strip()
    if required and not result:
        raise CanvasMcpError(f"{name} 不能为空", "invalid_arguments")
    if len(result) > max_length:
        raise CanvasMcpError(f"{name} 过长（最多 {max_length} 字符）", "invalid_arguments")
    return result


def _reject_unknown_args(args: dict[str, Any], allowed: set[str]) -> None:
    extra = sorted(set(args) - allowed)
    if extra:
        raise CanvasMcpError(f"不支持的参数：{', '.join(extra)}", "invalid_arguments")


def _validate_local_image_url(url: object, base_url: str = "") -> str:
    """Only local /images/ URLs are accepted, never arbitrary remote fetch URLs."""
    value = _text(url, "image_url", max_length=MAX_IMAGE_URL, required=True)
    parsed = urlsplit(value)
    if parsed.username or parsed.password or parsed.query:
        raise CanvasMcpError("image_url 只接受本站 /images/ 图片地址", "invalid_image_url")
    if parsed.scheme or parsed.netloc:
        base = urlsplit(base_url or "")
        if not base.scheme or not base.netloc:
            raise CanvasMcpError("image_url 必须是本站 /images/ 图片地址", "invalid_image_url")
        if parsed.scheme.lower() != base.scheme.lower() or parsed.netloc.lower() != base.netloc.lower():
            raise CanvasMcpError("image_url 必须是本站 /images/ 图片地址", "invalid_image_url")
    path = parsed.path or ""
    if not path.startswith("/images/") or ".." in path.split("/") or len(path) <= len("/images/"):
        raise CanvasMcpError("image_url 只接受本站 /images/ 图片地址", "invalid_image_url")
    return path


def _validate_upload_data(args: dict[str, Any]) -> bytes:
    raw = args.get("data_base64")
    if not isinstance(raw, str) or not raw.strip():
        raise CanvasMcpError("缺少 data_base64（图片文件的 Base64）", "invalid_arguments")
    value = raw.strip()
    if value.startswith("data:"):
        header, comma, body = value.partition(",")
        if not comma or ";base64" not in header.lower():
            raise CanvasMcpError("data URL 必须是 base64 格式", "invalid_arguments")
        value = body.strip()
    if len(value) > (MAX_UPLOAD_BYTES * 4 // 3) + 1024:
        raise CanvasMcpError("图片超过 50MB 上限", "image_too_large", 413)
    try:
        data = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise CanvasMcpError("data_base64 不是有效的 Base64", "invalid_arguments") from exc
    if not data or len(data) > MAX_UPLOAD_BYTES:
        raise CanvasMcpError("图片为空或超过 50MB 上限", "image_too_large", 413)
    return data


TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "list_canvases",
        "description": "列出当前用户的无限画布（id、标题、节点/连线数量、更新时间）。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "read_canvas",
        "description": "读取一张画布的完整节点、连线、metadata 与图片 URL，以及当前 revision。",
        "inputSchema": {
            "type": "object",
            "properties": {"canvas_id": {"type": "string"}},
            "required": ["canvas_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "create_canvas",
        "description": "创建一张新的空白无限画布，返回 canvas_id。",
        "inputSchema": {
            "type": "object",
            "properties": {"title": {"type": "string", "maxLength": MAX_TITLE}},
            "additionalProperties": False,
        },
    },
    {
        "name": "create_node",
        "description": "在画布中创建 text 或 image 节点。text 用 content 存文本；image 必须给本站 /images/ 的 image_url。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "canvas_id": {"type": "string"},
                "type": {"type": "string", "enum": ["text", "image"]},
                "title": {"type": "string", "maxLength": MAX_TITLE},
                "content": {"type": "string", "maxLength": MAX_TEXT},
                "prompt": {"type": "string", "maxLength": MAX_TEXT},
                "image_url": {"type": "string", "maxLength": MAX_IMAGE_URL},
                "x": {"type": "number"},
                "y": {"type": "number"},
                "width": {"type": "number"},
                "height": {"type": "number"},
            },
            "required": ["canvas_id", "type"],
            "additionalProperties": False,
        },
    },
    {
        "name": "update_node",
        "description": "更新已有节点。可改标题/文本/提示词/位置/宽高；image 节点可用 image_url 追加并设为主图；任意节点可用 reference_url 追加一张参考图（最多10张）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "canvas_id": {"type": "string"},
                "node_id": {"type": "string"},
                "title": {"type": "string", "maxLength": MAX_TITLE},
                "content": {"type": "string", "maxLength": MAX_TEXT},
                "prompt": {"type": "string", "maxLength": MAX_TEXT},
                "image_url": {"type": "string", "maxLength": MAX_IMAGE_URL},
                "reference_url": {"type": "string", "maxLength": MAX_IMAGE_URL},
                "x": {"type": "number"},
                "y": {"type": "number"},
                "width": {"type": "number"},
                "height": {"type": "number"},
            },
            "required": ["canvas_id", "node_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "connect_nodes",
        "description": "创建一条从 from_node_id 指向 to_node_id 的有向连线（相同连线已存在时幂等返回）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "canvas_id": {"type": "string"},
                "from_node_id": {"type": "string"},
                "to_node_id": {"type": "string"},
            },
            "required": ["canvas_id", "from_node_id", "to_node_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "delete_node",
        "description": "删除一个节点并清理它的连线；删除 group 时会清理子节点的 groupId。",
        "inputSchema": {
            "type": "object",
            "properties": {"canvas_id": {"type": "string"}, "node_id": {"type": "string"}},
            "required": ["canvas_id", "node_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "upload_reference",
        "description": "把一张本地图片（Base64/Data URL）保存为本站 /images/ 资产，无模型调用、无扣费。返回 url 后可配合 update_node.reference_url 使用。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "filename": {"type": "string", "maxLength": 160},
                "data_base64": {"type": "string", "description": "图片文件 Base64，或 data:image/*;base64,... Data URL"},
            },
            "required": ["data_base64"],
            "additionalProperties": False,
        },
    },
]


class UserCanvasMcpService:
    """Business logic for the small, explicit MCP canvas tool set."""

    namespace = CANVAS_MCP_NAMESPACE

    # -------------------------------------------------------------- state io
    def _load(self, uid: str) -> tuple[dict[str, Any], int]:
        record = user_creative_state_service.load(uid, self.namespace)
        state = record.get("state")
        if state is None:
            state = {"version": 1, "projects": []}
        if not isinstance(state, dict) or not isinstance(state.get("projects"), list):
            raise CanvasMcpError("画布状态格式异常，未执行写入", "invalid_canvas_state", 409)
        return state, int(record.get("revision") or 0)

    def _save(self, uid: str, state: dict[str, Any], revision: int) -> int:
        try:
            saved = user_creative_state_service.save(
                uid, self.namespace, state, base_revision=revision
            )
        except CreativeStateConflictError as exc:
            raise CanvasMcpError(
                "画布已被其他设备修改；请先重新 read_canvas，再重试本次修改",
                "state_conflict",
                409,
            ) from exc
        except CreativeStateError as exc:
            raise CanvasMcpError(str(exc), getattr(exc, "code", "canvas_state_error"), getattr(exc, "status_code", 400)) from exc
        return int(saved.get("revision") or 0)

    @staticmethod
    def _canvas(state: dict[str, Any], canvas_id: object) -> dict[str, Any]:
        cid = _text(canvas_id, "canvas_id", max_length=200, required=True)
        for canvas in state.get("projects") or []:
            if isinstance(canvas, dict) and str(canvas.get("id") or "") == cid:
                if not isinstance(canvas.get("nodes"), list):
                    canvas["nodes"] = []
                if not isinstance(canvas.get("connections"), list):
                    canvas["connections"] = []
                return canvas
        raise CanvasMcpError(f"未找到画布：{cid}", "canvas_not_found", 404)

    @staticmethod
    def _node(canvas: dict[str, Any], node_id: object) -> dict[str, Any]:
        nid = _text(node_id, "node_id", max_length=200, required=True)
        for node in canvas.get("nodes") or []:
            if isinstance(node, dict) and str(node.get("id") or "") == nid:
                return node
        raise CanvasMcpError(f"未找到节点：{nid}", "node_not_found", 404)

    # ------------------------------------------------------------------ reads
    def list_canvases(self, uid: str, args: dict[str, Any]) -> dict[str, Any]:
        _reject_unknown_args(args, set())
        state, revision = self._load(uid)
        canvases: list[dict[str, Any]] = []
        for canvas in state.get("projects") or []:
            if not isinstance(canvas, dict):
                continue
            nodes = canvas.get("nodes") if isinstance(canvas.get("nodes"), list) else []
            connections = canvas.get("connections") if isinstance(canvas.get("connections"), list) else []
            canvases.append({
                "id": str(canvas.get("id") or ""),
                "title": str(canvas.get("title") or "未命名画布"),
                "node_count": len(nodes),
                "connection_count": len(connections),
                "created_at": str(canvas.get("createdAt") or ""),
                "updated_at": str(canvas.get("updatedAt") or ""),
            })
        return {"revision": revision, "canvases": canvases}

    def read_canvas(self, uid: str, args: dict[str, Any]) -> dict[str, Any]:
        _reject_unknown_args(args, {"canvas_id"})
        state, revision = self._load(uid)
        canvas = self._canvas(state, args.get("canvas_id"))
        return {"revision": revision, "canvas": canvas}

    # ----------------------------------------------------------------- writes
    def create_canvas(self, uid: str, args: dict[str, Any]) -> dict[str, Any]:
        _reject_unknown_args(args, {"title"})
        state, revision = self._load(uid)
        title = _text(args.get("title"), "title", max_length=MAX_TITLE, default="未命名画布")
        now = _now_iso()
        canvas = {
            "schemaVersion": 1,
            "id": _new_id("doc"),
            "title": title or "未命名画布",
            "createdAt": now,
            "updatedAt": now,
            "backgroundMode": "dots",
            "showImageInfo": False,
            "viewport": {"x": 0, "y": 0, "k": 1},
            "nodes": [],
            "connections": [],
        }
        state.setdefault("projects", []).append(canvas)
        saved_revision = self._save(uid, state, revision)
        return {"revision": saved_revision, "canvas": canvas}

    def create_node(self, uid: str, args: dict[str, Any], *, base_url: str = "") -> dict[str, Any]:
        allowed = {"canvas_id", "type", "title", "content", "prompt", "image_url", "x", "y", "width", "height"}
        _reject_unknown_args(args, allowed)
        node_type = _text(args.get("type"), "type", max_length=20, required=True)
        if node_type not in {"text", "image"}:
            raise CanvasMcpError("第一版 Canvas MCP 只支持 text 与 image 节点", "invalid_arguments")
        state, revision = self._load(uid)
        canvas = self._canvas(state, args.get("canvas_id"))
        nodes = canvas["nodes"]
        index = len(nodes)
        default_x = 120 + (index % 4) * 380
        default_y = 120 + (index // 4) * 300
        x = _number(args.get("x"), "x", default=default_x, low=-1_000_000, high=1_000_000)
        y = _number(args.get("y"), "y", default=default_y, low=-1_000_000, high=1_000_000)
        width = _number(args.get("width"), "width", default=340, low=80, high=20_000)
        height = _number(args.get("height"), "height", default=240, low=80, high=20_000)
        title = _text(args.get("title"), "title", max_length=MAX_TITLE, default="文本节点" if node_type == "text" else "图片节点") or (
            "文本节点" if node_type == "text" else "图片节点"
        )
        metadata: dict[str, Any] = {"status": "idle"}
        if args.get("prompt") is not None:
            metadata["prompt"] = _text(args["prompt"], "prompt", max_length=MAX_TEXT)
        if args.get("content") is not None:
            if node_type != "text":
                raise CanvasMcpError("content 只能用于 text 节点", "invalid_arguments")
            metadata["content"] = _text(args["content"], "content", max_length=MAX_TEXT)
        elif node_type == "text":
            metadata["content"] = ""
        if node_type == "text":
            metadata["fontSize"] = 16
        if node_type == "image":
            if args.get("image_url") is None:
                raise CanvasMcpError("image 节点需要 image_url（本站 /images/ 地址）", "invalid_arguments")
            url = _validate_local_image_url(args.get("image_url"), base_url=base_url)
            image_id = _new_id("img")
            metadata["images"] = [{"id": image_id, "url": url}]
            metadata["primaryImageId"] = image_id
        elif args.get("image_url") is not None:
            raise CanvasMcpError("image_url 只能用于 image 节点", "invalid_arguments")
        node = {
            "id": _new_id("node"),
            "type": node_type,
            "title": title,
            "position": {"x": x, "y": y},
            "width": width,
            "height": height,
            "metadata": metadata,
        }
        nodes.append(node)
        canvas["updatedAt"] = _now_iso()
        saved_revision = self._save(uid, state, revision)
        return {"revision": saved_revision, "canvas_id": str(canvas.get("id") or ""), "node": node}

    def update_node(self, uid: str, args: dict[str, Any], *, base_url: str = "") -> dict[str, Any]:
        allowed = {"canvas_id", "node_id", "title", "content", "prompt", "image_url", "reference_url", "x", "y", "width", "height"}
        _reject_unknown_args(args, allowed)
        state, revision = self._load(uid)
        canvas = self._canvas(state, args.get("canvas_id"))
        node = self._node(canvas, args.get("node_id"))
        metadata = node.get("metadata")
        if not isinstance(metadata, dict):
            metadata = {}
            node["metadata"] = metadata
        changed = False
        if "title" in args and args.get("title") is not None:
            node["title"] = _text(args["title"], "title", max_length=MAX_TITLE, required=True)
            changed = True
        if "content" in args and args.get("content") is not None:
            if str(node.get("type")) != "text":
                raise CanvasMcpError("content 只能更新 text 节点", "invalid_arguments")
            metadata["content"] = _text(args["content"], "content", max_length=MAX_TEXT)
            changed = True
        if "prompt" in args and args.get("prompt") is not None:
            metadata["prompt"] = _text(args["prompt"], "prompt", max_length=MAX_TEXT)
            changed = True
        for key, low, high in (("x", -1_000_000, 1_000_000), ("y", -1_000_000, 1_000_000), ("width", 80, 20_000), ("height", 80, 20_000)):
            if key in args and args.get(key) is not None:
                value = _number(args[key], key, default=0, low=low, high=high)
                if key in {"x", "y"}:
                    position = node.get("position") if isinstance(node.get("position"), dict) else {}
                    position[key] = value
                    node["position"] = position
                else:
                    node[key] = value
                changed = True
        if "image_url" in args and args.get("image_url") is not None:
            if str(node.get("type")) != "image":
                raise CanvasMcpError("image_url 只能更新 image 节点", "invalid_arguments")
            url = _validate_local_image_url(args["image_url"], base_url=base_url)
            images = metadata.get("images") if isinstance(metadata.get("images"), list) else []
            existing = next((item for item in images if isinstance(item, dict) and str(item.get("url") or "") == url), None)
            if existing is None:
                existing = {"id": _new_id("img"), "url": url}
                images.append(existing)
            metadata["images"] = images
            metadata["primaryImageId"] = existing.get("id") or metadata.get("primaryImageId") or ""
            changed = True
        if "reference_url" in args and args.get("reference_url") is not None:
            url = _validate_local_image_url(args["reference_url"], base_url=base_url)
            refs = metadata.get("referenceUrls") if isinstance(metadata.get("referenceUrls"), list) else []
            if url not in refs:
                if len(refs) >= MAX_REFERENCE_URLS:
                    raise CanvasMcpError("参考图已达到 10 张上限", "too_many_references")
                refs.append(url)
                metadata["referenceUrls"] = refs
                changed = True
        if not changed:
            raise CanvasMcpError("没有可更新的字段", "invalid_arguments")
        canvas["updatedAt"] = _now_iso()
        saved_revision = self._save(uid, state, revision)
        return {"revision": saved_revision, "canvas_id": str(canvas.get("id") or ""), "node": node}

    def connect_nodes(self, uid: str, args: dict[str, Any]) -> dict[str, Any]:
        _reject_unknown_args(args, {"canvas_id", "from_node_id", "to_node_id"})
        state, revision = self._load(uid)
        canvas = self._canvas(state, args.get("canvas_id"))
        from_id = _text(args.get("from_node_id"), "from_node_id", max_length=200, required=True)
        to_id = _text(args.get("to_node_id"), "to_node_id", max_length=200, required=True)
        if from_id == to_id:
            raise CanvasMcpError("不能把节点连接到自己", "invalid_arguments")
        self._node(canvas, from_id)
        self._node(canvas, to_id)
        connections = canvas["connections"]
        existing = next(
            (edge for edge in connections if isinstance(edge, dict) and str(edge.get("fromNodeId")) == from_id and str(edge.get("toNodeId")) == to_id),
            None,
        )
        if existing is not None:
            return {"revision": revision, "connection": existing, "created": False}
        edge = {"id": _new_id("edge"), "fromNodeId": from_id, "toNodeId": to_id}
        connections.append(edge)
        canvas["updatedAt"] = _now_iso()
        saved_revision = self._save(uid, state, revision)
        return {"revision": saved_revision, "connection": edge, "created": True}

    def delete_node(self, uid: str, args: dict[str, Any]) -> dict[str, Any]:
        _reject_unknown_args(args, {"canvas_id", "node_id"})
        state, revision = self._load(uid)
        canvas = self._canvas(state, args.get("canvas_id"))
        node = self._node(canvas, args.get("node_id"))
        node_id = str(node.get("id") or "")
        canvas["nodes"] = [item for item in canvas["nodes"] if not (isinstance(item, dict) and str(item.get("id")) == node_id)]
        before = len(canvas["connections"])
        canvas["connections"] = [
            edge
            for edge in canvas["connections"]
            if not (isinstance(edge, dict) and (str(edge.get("fromNodeId")) == node_id or str(edge.get("toNodeId")) == node_id))
        ]
        if str(node.get("type")) == "group":
            for child in canvas["nodes"]:
                if isinstance(child, dict) and isinstance(child.get("metadata"), dict) and child["metadata"].get("groupId") == node_id:
                    child["metadata"].pop("groupId", None)
        canvas["updatedAt"] = _now_iso()
        saved_revision = self._save(uid, state, revision)
        return {"revision": saved_revision, "deleted_node_id": node_id, "removed_connections": before - len(canvas["connections"])}

    def upload_reference(self, uid: str, args: dict[str, Any], *, base_url: str = "") -> dict[str, Any]:
        _reject_unknown_args(args, {"filename", "data_base64"})
        data = _validate_upload_data(args)
        filename = _text(args.get("filename"), "filename", max_length=160, default="mcp-reference.png") or "mcp-reference.png"
        from api.user_workshop import _run_user_upload

        try:
            result = _run_user_upload(owner_uid=uid, image_data=data, filename=filename, base_url=base_url or "")
        except ValueError as exc:
            raise CanvasMcpError(str(exc), "invalid_image") from exc
        return {
            "url": result.get("url"),
            "width": int(result.get("width") or 0),
            "height": int(result.get("height") or 0),
            "mime_type": str(result.get("mime_type") or ""),
        }

    # ---------------------------------------------------------------- dispatch
    def call_tool(self, uid: str, name: object, arguments: object, *, base_url: str = "") -> dict[str, Any]:
        if not isinstance(name, str) or name not in {item["name"] for item in TOOL_DEFINITIONS}:
            raise CanvasMcpError(f"未知工具：{name}", "unknown_tool", 404)
        if arguments is None:
            args: dict[str, Any] = {}
        elif isinstance(arguments, dict):
            args = arguments
        else:
            raise CanvasMcpError("arguments 必须是对象", "invalid_arguments")
        if name == "list_canvases":
            return self.list_canvases(uid, args)
        if name == "read_canvas":
            return self.read_canvas(uid, args)
        if name == "create_canvas":
            return self.create_canvas(uid, args)
        if name == "create_node":
            return self.create_node(uid, args, base_url=base_url)
        if name == "update_node":
            return self.update_node(uid, args, base_url=base_url)
        if name == "connect_nodes":
            return self.connect_nodes(uid, args)
        if name == "delete_node":
            return self.delete_node(uid, args)
        if name == "upload_reference":
            return self.upload_reference(uid, args, base_url=base_url)
        raise CanvasMcpError(f"未知工具：{name}", "unknown_tool", 404)


canvas_mcp_service = UserCanvasMcpService()

__all__ = [
    "CANVAS_MCP_NAMESPACE",
    "CanvasMcpError",
    "TOOL_DEFINITIONS",
    "UserCanvasMcpService",
    "canvas_mcp_service",
]
