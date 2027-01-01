"""Owner-scoped Canvas MCP tools (Streamable HTTP transport is in the API layer).

The MCP bridge deliberately reuses the existing ``canvas_documents`` creative
state instead of introducing a second canvas database.  It never accepts a
caller-supplied owner id: the API layer resolves the owner from a user-bound
API key and passes that id in here.

Writes use the state service's revision guard.  If the browser saved the
canvas between our load and save, the tool call fails with ``state_conflict``
instead of overwriting the user's edits.

The image-generation tools only expose the existing creative task queue:
``generate_image`` calls ``prepare_workshop_generate_request`` and
``creative_task_service.create_task`` after an explicit ``confirm=true``.  The
task worker reuses ``run_workshop_generate_core`` (LoggedCall billing, content
review, channel dispatch); this module never charges the wallet itself.
``apply_generation_result`` writes one successful, owner-scoped task result
back into an existing image node (revision-guarded, deduplicated by URL).
``get_wallet`` is a read-only projection of that same user's wallet snapshot.
"""
from __future__ import annotations

import base64
import binascii
import copy
import json
import math
import uuid
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

from fastapi import HTTPException

from services import user_billing_service as billing_module
from services.creative_catalog_service import IMAGE_GENERATE, creative_catalog_service
from services.creative_task_service import (
    TASK_STATUSES,
    TASK_SUMMARY_PROMPT_CHARS,
    CreativeTaskError,
    creative_task_service,
    is_public_task_result_url,
    task_result_image_urls,
    validate_client_request_id,
)
from services.user_billing_service import BillingError, NotFoundError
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
MAX_GROUP_IDS = 500
# Mirrors web-vue/src/user/canvas/viewport.ts (MIN_SCALE / MAX_SCALE).
MIN_VIEWPORT_K = 0.05
MAX_VIEWPORT_K = 5
CANVAS_BACKGROUND_MODES = ("dots", "lines", "blank")
IMAGE_MODEL_DEFAULT = "gpt-image-2"
MAX_MODEL_NAME = 200
MAX_IMAGE_SIZE_ARG = 64
MAX_IMAGE_QUALITY_ARG = 16
MAX_IMAGES_PER_TASK = 4
MAX_TASK_ID = 64
MAX_APPLIED_TASK_IDS = 50
WALLET_RECENT_USAGE_LIMIT = 5
DEFAULT_TASK_LIST_LIMIT = 20
MAX_TASK_LIST_LIMIT = 20
CLIENT_REQUEST_ID_PATTERN = r"^[A-Za-z0-9._:-]{8,128}$"
_BASE64_RESULT_KEYS = {"b64_json", "b64", "base64", "data_base64"}
DUPLICATE_DEFAULT_OFFSET = 60
MAX_DUPLICATE_OFFSET = 10_000
MAX_DUPLICATE_COORD = 1_000_000
DUPLICATE_TITLE_SUFFIX = "（副本）"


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


def _non_negative_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise CanvasMcpError(f"{name} 必须是非负整数", "invalid_arguments")
    return value


def _base_revision_arg(args: dict[str, Any]) -> int:
    """Read the mandatory optimistic-lock revision shared by the new write tools."""
    if "base_revision" not in args or args.get("base_revision") is None:
        raise CanvasMcpError(
            "缺少参数 base_revision（先用 read_canvas 获取 revision）", "invalid_arguments"
        )
    return _non_negative_int(args["base_revision"], "base_revision")


def _state_conflict(base_revision: int, revision: int) -> CanvasMcpError:
    return CanvasMcpError(
        f"画布版本不一致（state_conflict）：base_revision={base_revision}，"
        f"当前 revision={revision}；请先重新 read_canvas，再重试本次修改",
        "state_conflict",
        409,
    )


def _id_list(value: object, name: str, *, min_items: int, max_items: int) -> list[str]:
    if not isinstance(value, list):
        raise CanvasMcpError(f"{name} 必须是字符串数组", "invalid_arguments")
    if len(value) < min_items:
        raise CanvasMcpError(f"{name} 至少需要 {min_items} 个 id", "invalid_arguments")
    if len(value) > max_items:
        raise CanvasMcpError(f"{name} 最多 {max_items} 个 id", "invalid_arguments")
    ids: list[str] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise CanvasMcpError(f"{name} 的每一项都必须是非空字符串", "invalid_arguments")
        item_id = item.strip()
        if len(item_id) > 200:
            raise CanvasMcpError(f"{name} 的 id 过长（最多 200 字符）", "invalid_arguments")
        if item_id in seen:
            raise CanvasMcpError(f"{name} 不能包含重复的 id：{item_id}", "invalid_arguments")
        seen.add(item_id)
        ids.append(item_id)
    return ids


def _node_box(node: dict[str, Any]) -> tuple[float, float, float, float]:
    """Return the browser's group bounding-box inputs for one node."""
    position = node.get("position") if isinstance(node.get("position"), dict) else {}
    x, y = position.get("x"), position.get("y")
    width, height = node.get("width"), node.get("height")
    if (
        not (_is_number(x) and _is_number(y) and _is_number(width) and _is_number(height))
        or float(width) <= 0
        or float(height) <= 0
    ):
        raise CanvasMcpError(
            f"节点 {node.get('id')} 的几何数据异常，无法计算分组包围盒",
            "invalid_canvas_state",
            409,
        )
    return float(x), float(y), float(width), float(height)


def _compact_number(value: float) -> int | float:
    """Keep integer coordinates as ints, like the browser's JSON output."""
    return int(value) if float(value).is_integer() else value


def _duplicate_title(value: object) -> str:
    """Return a readable copy title that always ends with the copy suffix."""
    base = value.strip() if isinstance(value, str) else ""
    base = base or "未命名节点"
    if base.endswith(DUPLICATE_TITLE_SUFFIX):
        base = base[: -len(DUPLICATE_TITLE_SUFFIX)].rstrip() or "未命名节点"
    return f"{base[: MAX_TITLE - len(DUPLICATE_TITLE_SUFFIX)]}{DUPLICATE_TITLE_SUFFIX}"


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


def _strip_base64_result(value: Any) -> Any:
    """Recursively drop redundant base64 payloads from a task result."""
    if isinstance(value, dict):
        return {
            key: _strip_base64_result(item)
            for key, item in value.items()
            if str(key).lower() not in _BASE64_RESULT_KEYS
        }
    if isinstance(value, list):
        return [_strip_base64_result(item) for item in value]
    if isinstance(value, str) and value[:5].lower() == "data:" and len(value) > 128:
        return ""
    return value


def _is_public_result_url(value: object) -> bool:
    return is_public_task_result_url(value)


def _image_dimension(value: object) -> int | None:
    """Keep a positive, bounded pixel size from an upstream result, else None."""
    if isinstance(value, bool):
        return None
    try:
        number = float(value)  # providers sometimes encode 16 as "16"
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number <= 0 or number > 1_000_000:
        return None
    return int(number)


def _image_result_items(result: object) -> list[dict[str, Any]]:
    """Extract ordered image entries from the shapes generate handlers return."""
    if not isinstance(result, dict):
        return []
    raw_items: list[object] = []
    data = result.get("data")
    if isinstance(data, dict):
        raw_items.append(data)
    elif isinstance(data, list):
        raw_items.extend(data)
    for key in ("images", "urls"):
        value = result.get(key)
        if isinstance(value, (str, dict)):
            raw_items.append(value)
        elif isinstance(value, list):
            raw_items.extend(value)
    if isinstance(result.get("url"), str):
        raw_items.append(result["url"])

    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw_items:
        raw_width = raw_height = None
        if isinstance(item, str):
            raw = item
        elif isinstance(item, dict):
            raw = item.get("url")
            raw_width, raw_height = item.get("width"), item.get("height")
        else:
            continue
        if not isinstance(raw, str):
            continue
        candidate = raw.strip()
        if candidate in seen or not _is_public_result_url(candidate):
            continue
        seen.add(candidate)
        entry: dict[str, Any] = {"url": candidate}
        width = _image_dimension(raw_width)
        height = _image_dimension(raw_height)
        if width is not None:
            entry["width"] = width
        if height is not None:
            entry["height"] = height
        items.append(entry)
    return items


def _image_result_urls(result: object) -> list[str]:
    """URL list view used by task snapshots (order preserved, duplicates removed)."""
    return task_result_image_urls(result)


def _mcp_error_from_http(exc: HTTPException) -> CanvasMcpError:
    """Translate a catalog/task HTTPException into a safe MCP tool error."""
    detail = exc.detail
    code = "request_failed"
    message = "请求失败"
    if isinstance(detail, dict):
        raw_code = detail.get("code")
        if isinstance(raw_code, str) and raw_code:
            code = raw_code
        raw_message = detail.get("error")
        if isinstance(raw_message, dict):
            nested_code = raw_message.get("code")
            if isinstance(nested_code, str) and nested_code:
                code = nested_code
            nested_message = raw_message.get("message") or raw_message.get("error")
            if nested_message:
                message = str(nested_message)
        elif raw_message:
            message = str(raw_message)
        elif detail.get("message"):
            message = str(detail.get("message"))
    elif detail:
        message = str(detail)
    return CanvasMcpError(message[:500], code[:80], int(exc.status_code or 400))


def _mcp_error_from_task(exc: CreativeTaskError) -> CanvasMcpError:
    message = str(exc).strip() or "任务操作失败，请稍后重试"
    return CanvasMcpError(message[:500], str(exc.code or "task_error")[:80], int(exc.status_code or 400))


def _safe_price(value: object) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _int_value(value: object) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _capability_option_values(raw: object) -> list[str]:
    """String values from capabilities options ([str] or [{value,label}])."""
    values: list[str] = []
    if not isinstance(raw, list):
        return values
    for item in raw:
        value = item.get("value") if isinstance(item, dict) else item
        if not isinstance(value, str):
            continue
        value = value.strip()
        if value and value not in values:
            values.append(value)
    return values


def _capability_quality_values(capabilities: dict[str, Any]) -> list[str] | None:
    """Return enumerated quality values when the catalog publishes them.

    The model profile schema has no quality field today, so most (all current)
    capabilities return None and quality stays unconstrained.  If an admin
    catalog does expose one of these enumerations, generate_image enforces it.
    """
    for key in ("quality_options", "quality_values", "qualities"):
        if key not in capabilities:
            continue
        raw = capabilities.get(key)
        if isinstance(raw, list):
            return _capability_option_values(raw)
        if isinstance(raw, dict):
            for option_key in ("options", "values", "allowed"):
                if isinstance(raw.get(option_key), list):
                    return _capability_option_values(raw[option_key])
        if isinstance(raw, str) and raw.strip():
            return [raw.strip()]
    return None


def _validate_generation_capabilities(
    capabilities: object,
    *,
    model: str,
    n: int,
    size: str | None,
    quality: str,
    quality_given: bool,
) -> None:
    """Reject generation args the selected model's catalog entry forbids."""
    caps = capabilities if isinstance(capabilities, dict) else {}

    raw_max_n = caps.get("max_n")
    max_n: int | None = None
    if isinstance(raw_max_n, int) and not isinstance(raw_max_n, bool):
        max_n = raw_max_n
    elif isinstance(raw_max_n, str) and raw_max_n.strip().lstrip("+-").isdigit():
        max_n = int(raw_max_n.strip())
    if max_n is not None and max_n >= 1 and n > max_n:
        raise CanvasMcpError(
            f"n={n} 超过模型 {model} 的上限 max_n={max_n}；请把 n 调到 1..{max_n}，"
            "或换一个能力更大的模型（见 list_image_models 的 capabilities.max_n）",
            "invalid_arguments",
        )

    raw_sizes = caps.get("size_options")
    if size is not None and isinstance(raw_sizes, list):
        allowed_sizes = _capability_option_values(raw_sizes)
        if size not in allowed_sizes:
            listed = ", ".join(allowed_sizes) or "（无）"
            raise CanvasMcpError(
                f"size={size} 不在模型 {model} 支持的 size_options 中；可用选项：{listed}；"
                "也可先调用 list_image_models 查看 capabilities.size_options",
                "invalid_arguments",
            )

    if quality_given:
        allowed_quality = _capability_quality_values(caps)
        if allowed_quality is not None and quality not in allowed_quality:
            listed = ", ".join(allowed_quality) or "（无）"
            raise CanvasMcpError(
                f"quality={quality} 不在模型 {model} 支持的 quality 选项中；可用选项：{listed}；"
                "也可先调用 list_image_models 查看 capabilities",
                "invalid_arguments",
            )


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
        "name": "update_canvas",
        "description": (
            "按 canvas_id + base_revision 更新画布标题、背景模式或视口。base_revision 必须等于"
            "最近一次 read_canvas/list_canvases 返回的 revision；不一致返回 state_conflict，"
            "此时请重新 read_canvas 再试。至少给 title / background_mode / viewport 之一。"
            "viewport 可只给 x、y、k 中要改的项（k 0.05..5，x/y ±1000000）。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "canvas_id": {"type": "string"},
                "base_revision": {"type": "integer", "minimum": 0},
                "title": {"type": "string", "maxLength": MAX_TITLE},
                "background_mode": {"type": "string", "enum": list(CANVAS_BACKGROUND_MODES)},
                "viewport": {
                    "type": "object",
                    "properties": {
                        "x": {"type": "number", "minimum": -1_000_000, "maximum": 1_000_000},
                        "y": {"type": "number", "minimum": -1_000_000, "maximum": 1_000_000},
                        "k": {"type": "number", "minimum": MIN_VIEWPORT_K, "maximum": MAX_VIEWPORT_K},
                    },
                    "minProperties": 1,
                    "additionalProperties": False,
                },
            },
            "required": ["canvas_id", "base_revision"],
            "additionalProperties": False,
        },
    },
    {
        "name": "delete_canvas",
        "description": (
            "永久删除当前账号的一张画布（整份 CanvasDocument：节点、连线、标题、视口）。"
            "必须给 canvas_id、base_revision，并显式传入 confirm=true；confirm 缺失或不是 true 返回 "
            "confirmation_required 且不删除任何画布。base_revision 必须等于 read_canvas/list_canvases "
            "返回的当前 revision，不一致返回 state_conflict 且不删除。成功 revision+1，返回 "
            "{revision, deleted_canvas_id, remaining}（remaining 是删除后该账号剩余的画布数，删最后一张也合法）。"
            "只删 canvas_documents 里的这张画布，不删生图任务、图片资产或任何其他用户的数据；"
            "别人的 canvas_id 一律 canvas_not_found。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "canvas_id": {"type": "string"},
                "base_revision": {"type": "integer", "minimum": 0},
                "confirm": {
                    "type": "boolean",
                    "enum": [True],
                    "description": "必须为 true：表示已确认永久删除整张画布及其全部内容",
                },
            },
            "required": ["canvas_id", "base_revision", "confirm"],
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
        "name": "duplicate_node",
        "description": (
            "按 canvas_id + node_id + base_revision 复制一个非 group 节点：深拷贝 type、宽高与 metadata，"
            "生成新的 node id，title 追加「（副本）」，position 偏移（默认 offset_x=offset_y=60，"
            "各自范围 ±10000，结果坐标须在 ±1000000 内）。metadata.images 的每个图片项分配新 image id，"
            "primaryImageId 映射到新 id（映射不到时回退到第一张新图；没有图片则移除该字段），"
            "其余 metadata（prompt、appliedGenerationTaskIds、groupId 等）原样深拷贝："
            "只复制引用不复制图片文件，原节点的 metadata 与 image id 不变。"
            "不复制连线（原连线保持原样），不改变原节点。group 节点不支持复制（invalid_arguments）；"
            "base_revision 必须等于当前 revision，过期返回 state_conflict 且不写入；成功 revision+1。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "canvas_id": {"type": "string"},
                "node_id": {"type": "string"},
                "base_revision": {"type": "integer", "minimum": 0},
                "offset_x": {
                    "type": "number",
                    "minimum": -MAX_DUPLICATE_OFFSET,
                    "maximum": MAX_DUPLICATE_OFFSET,
                    "default": DUPLICATE_DEFAULT_OFFSET,
                },
                "offset_y": {
                    "type": "number",
                    "minimum": -MAX_DUPLICATE_OFFSET,
                    "maximum": MAX_DUPLICATE_OFFSET,
                    "default": DUPLICATE_DEFAULT_OFFSET,
                },
            },
            "required": ["canvas_id", "node_id", "base_revision"],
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
        "name": "delete_connection",
        "description": (
            "按 canvas_id + connection_id + base_revision 删除一条连线：只删这条 edge，不删两端节点、"
            "不清 groupId、不改其它连线。base_revision 必须等于当前 revision，不一致返回 state_conflict "
            "且不写入。连线不存在、属于别人的画布或不属于该画布统一返回 connection_not_found。"
            "成功 revision+1，返回 {revision, canvas_id, connection_id, deleted, remaining_connections}。"
            "成功后再用旧 base_revision 重试仍返回 state_conflict；重新 read_canvas 后同一 connection_id "
            "返回 connection_not_found（已删除，不会二次删除）。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "canvas_id": {"type": "string"},
                "connection_id": {"type": "string"},
                "base_revision": {"type": "integer", "minimum": 0},
            },
            "required": ["canvas_id", "connection_id", "base_revision"],
            "additionalProperties": False,
        },
    },
    {
        "name": "group_nodes",
        "description": (
            "把至少 2 个非 group、且尚未分组的节点组成 group 节点。几何与浏览器「分组」一致："
            "x=minX-20、y=minY-56、width=maxX-minX+40、height=maxY-minY+76；子节点"
            "metadata.groupId 写新 group id，group 插到 nodes 最前；默认标题「分组 N」。"
            "不移动子节点、不改连线。已在分组中的节点请先 ungroup_nodes。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "canvas_id": {"type": "string"},
                "node_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 2,
                    "maxItems": MAX_GROUP_IDS,
                },
                "title": {"type": "string", "maxLength": MAX_TITLE},
            },
            "required": ["canvas_id", "node_ids"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ungroup_nodes",
        "description": (
            "解散一个或多个 group 节点：清掉子节点 metadata.groupId（位置不变），移除 group "
            "节点并删除与这些 group 相连的连线，与浏览器「解组」一致。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "canvas_id": {"type": "string"},
                "group_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": MAX_GROUP_IDS,
                },
            },
            "required": ["canvas_id", "group_ids"],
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
    {
        "name": "list_image_models",
        "description": (
            "列出当前账号可用的 image.generate 模型及价格（复用页面同一份创作目录的权限/渠道/分组过滤）。"
            "只读、不扣费。price_cents/effective_price_cents 单位为人民币分（¥0.01），unit=image 表示按张计费，"
            "effective_price_cents 是当前分组/活动后的实际单价。调用 generate_image 前先看这里。"
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "generate_image",
        "description": (
            "提交一个真实的文生图任务到现有任务队列，按当前账号钱包计费（复用 LoggedCall 计费、内容审核、"
            "渠道与失败不扣费策略）。这是计费操作：必须先得到用户的明确同意，并传 confirm=true；"
            "confirm 不是 true 时直接报错、不会创建任务也不会扣费。提交前会按 list_catalog 校验所选模型的 "
            "capabilities：n 不得超过 capabilities.max_n，size 必须在 capabilities.size_options 中，"
            "quality 仅在目录给出枚举约束时校验；不通过返回 invalid_arguments 且不创建任务。"
            "提交后立即返回 task_id/status，用 get_generation_task 轮询或用 list_generation_tasks 列出；"
            "不自动重试，相同参数的在途任务会被合并并返回 created=false。"
            "可选 client_request_id（8-128 位字母/数字/. _ : -）是当前账号下的持久幂等键："
            "同 uid 同 id 无论原任务 queued/running/succeeded/failed，重放都返回同一 task"
            "（created=false, deduplicated=true）且绝不重复计费；换一个 id 才是新任务。"
            "model 省略时沿用页面默认 gpt-image-2。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "maxLength": MAX_TEXT, "description": "提示词，必填"},
                "model": {
                    "type": "string",
                    "maxLength": MAX_MODEL_NAME,
                    "description": "先用 list_image_models 查看；省略时沿用页面默认 gpt-image-2",
                },
                "n": {"type": "integer", "minimum": 1, "maximum": MAX_IMAGES_PER_TASK, "default": 1},
                "size": {"type": "string", "maxLength": MAX_IMAGE_SIZE_ARG, "description": "如 1024x1024；省略由模型默认"},
                "quality": {"type": "string", "maxLength": MAX_IMAGE_QUALITY_ARG, "default": "auto"},
                "client_request_id": {
                    "type": "string",
                    "minLength": 8,
                    "maxLength": 128,
                    "pattern": CLIENT_REQUEST_ID_PATTERN,
                    "description": (
                        "可选、持久的客户端幂等键（8-128 位，仅字母/数字/. _ : -）。同一账号下同一 id 的重放"
                        "返回同一个 task（created=false, deduplicated=true），终态后也不会再次计费；"
                        "换一个 id 才是新任务。"
                    ),
                },
                "confirm": {
                    "type": "boolean",
                    "enum": [True],
                    "description": "必须为 true：表示已知晓本次提交会通过当前账号钱包真实计费；false/缺失会拒绝且不创建任务",
                },
            },
            "required": ["prompt", "confirm"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_generation_task",
        "description": (
            "按 task_id 查询当前账号自己的生图任务，返回 status、image_urls/result 与 error；"
            "只读、不扣费、不自动重试。轮询直到 status 为 succeeded 或 failed；"
            "任务不存在或属于别的账号统一返回 task_not_found。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"task_id": {"type": "string", "maxLength": MAX_TASK_ID}},
            "required": ["task_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_generation_tasks",
        "description": (
            "只读列出当前账号自己的生图任务（轻量摘要），按创建时间从新到旧稳定排序，可按 status 过滤并分页。"
            "items 的每项含 task_id / kind / status / model / prompt / prompt_truncated / n / size / quality / "
            "image_urls / error / error_code / retryable / created_at / updated_at / started_at / finished_at；"
            f"prompt 在列表里最多前 {TASK_SUMMARY_PROMPT_CHARS} 个字符（prompt_truncated=true 时原文用 "
            "get_generation_task 获取），不含 result、base64 数据、call_id、request_json 或内部字段。"
            "返回 {items, total, limit, offset}；limit 1-20 默认 20，无任务时 items=[]、total=0。"
            "只读、不扣费、不创建任务。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "enum": [*TASK_STATUSES, ""],
                    "default": "",
                    "description": "queued / running / succeeded / failed；省略或空字符串表示不过滤",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MAX_TASK_LIST_LIMIT,
                    "default": DEFAULT_TASK_LIST_LIMIT,
                },
                "offset": {"type": "integer", "minimum": 0, "default": 0},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "apply_generation_result",
        "description": (
            "把一个已成功（status=succeeded）且属于当前账号的生图任务结果回填到一个已有的 image 节点："
            "把 task 的 image_urls 追加到 node.metadata.images（按 URL 去重，保留已有图片），把第一张设为主图，"
            "并从任务写入 prompt/model/size/quality/count、status=success、generationType=generation；"
            "清掉 generationStartedAt/errorDetails，保留 referenceUrls 等已有字段。"
            "必须给 base_revision（最近一次 read_canvas/list_canvases 或上次成功写入返回的 revision）；"
            "不一致返回 state_conflict，此时先 read_canvas 再试。"
            "只接受当前账号自己的画布/任务；非 image 节点、未成功或没有图片 URL 的任务都会被拒绝且不写入。"
            "重复调用同一个 task_id 不会重复加图；状态无变化时不会增加 revision。"
            "本工具只回填结果，不创建任务、不重试、不扣费。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "canvas_id": {"type": "string"},
                "node_id": {"type": "string"},
                "task_id": {"type": "string", "maxLength": MAX_TASK_ID},
                "base_revision": {"type": "integer", "minimum": 0},
            },
            "required": ["canvas_id", "node_id", "task_id", "base_revision"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_wallet",
        "description": (
            "只读查看当前账号自己的钱包摘要：balance_cents 可用余额、held_cents 冻结金额、币种 CNY、"
            "当前套餐/订阅、近 30 天调用/消费统计，以及最近 5 条消费记录摘要。"
            "所有 *_cents 字段单位均为人民币分（1 元 = 100 分）；不返回其他账号数据或内部字段。"
            "只读、不扣费，也不会修改余额；可在调用 generate_image 前先了解余额。"
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]

# MCP ToolAnnotations hints (all four standard hint fields on every tool).
# destructiveHint=true: the call can delete/overwrite existing state or spend
# balance (ordinary writes are still explicit tool calls; only generate_image
# has a confirm gate).  idempotentHint=true: retrying the same arguments has no
# additional environment effect (repeat calls may return a duplicate/no-op
# error or state_conflict instead of applying twice).
_TOOL_ANNOTATIONS: dict[str, dict[str, bool]] = {
    "list_canvases": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    "read_canvas": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    "create_canvas": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    "update_canvas": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True, "openWorldHint": False},
    "delete_canvas": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True, "openWorldHint": False},
    "create_node": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    "update_node": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": False},
    "duplicate_node": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    "connect_nodes": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    "delete_node": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True, "openWorldHint": False},
    "delete_connection": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True, "openWorldHint": False},
    "group_nodes": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    "ungroup_nodes": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True, "openWorldHint": False},
    "upload_reference": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    "list_image_models": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    "generate_image": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": True},
    "get_generation_task": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    "list_generation_tasks": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    "apply_generation_result": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True, "openWorldHint": False},
    "get_wallet": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
}

for _tool_definition in TOOL_DEFINITIONS:
    _tool_definition["annotations"] = dict(_TOOL_ANNOTATIONS[_tool_definition["name"]])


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

    def update_canvas(self, uid: str, args: dict[str, Any]) -> dict[str, Any]:
        allowed = {"canvas_id", "base_revision", "title", "background_mode", "viewport"}
        _reject_unknown_args(args, allowed)
        if "base_revision" not in args or args.get("base_revision") is None:
            raise CanvasMcpError(
                "缺少参数 base_revision（先用 read_canvas 获取 revision）", "invalid_arguments"
            )
        base_revision = _non_negative_int(args["base_revision"], "base_revision")
        state, revision = self._load(uid)
        canvas = self._canvas(state, args.get("canvas_id"))
        if base_revision != revision:
            raise CanvasMcpError(
                f"画布版本不一致（state_conflict）：base_revision={base_revision}，"
                f"当前 revision={revision}；请先重新 read_canvas，再重试本次修改",
                "state_conflict",
                409,
            )
        changed = False
        if args.get("title") is not None:
            canvas["title"] = _text(args["title"], "title", max_length=MAX_TITLE, required=True)
            changed = True
        if args.get("background_mode") is not None:
            mode = _text(args["background_mode"], "background_mode", max_length=20, required=True)
            if mode not in CANVAS_BACKGROUND_MODES:
                raise CanvasMcpError(
                    "background_mode 只能是 dots、lines 或 blank", "invalid_arguments"
                )
            canvas["backgroundMode"] = mode
            changed = True
        if args.get("viewport") is not None:
            viewport_arg = args["viewport"]
            if not isinstance(viewport_arg, dict):
                raise CanvasMcpError("viewport 必须是 {x, y, k} 对象", "invalid_arguments")
            extra_viewport = sorted(set(viewport_arg) - {"x", "y", "k"})
            if extra_viewport:
                raise CanvasMcpError(
                    f"viewport 不支持的字段：{', '.join(extra_viewport)}", "invalid_arguments"
                )
            current_viewport = canvas.get("viewport") if isinstance(canvas.get("viewport"), dict) else {}
            next_viewport: dict[str, Any] = {
                "x": current_viewport["x"] if _is_number(current_viewport.get("x")) else 0,
                "y": current_viewport["y"] if _is_number(current_viewport.get("y")) else 0,
                "k": current_viewport["k"] if _is_number(current_viewport.get("k")) else 1,
            }
            touched = False
            for key, low, high in (
                ("x", -1_000_000, 1_000_000),
                ("y", -1_000_000, 1_000_000),
                ("k", MIN_VIEWPORT_K, MAX_VIEWPORT_K),
            ):
                if key in viewport_arg and viewport_arg[key] is not None:
                    next_viewport[key] = _number(
                        viewport_arg[key], f"viewport.{key}",
                        default=next_viewport[key], low=low, high=high,
                    )
                    touched = True
            if not touched:
                raise CanvasMcpError(
                    "viewport 至少要包含 x、y、k 中一个数值", "invalid_arguments"
                )
            canvas["viewport"] = next_viewport
            changed = True
        if not changed:
            raise CanvasMcpError("没有可更新的字段", "invalid_arguments")
        canvas["updatedAt"] = _now_iso()
        saved_revision = self._save(uid, state, revision)
        return {"revision": saved_revision, "canvas": canvas}

    def delete_canvas(self, uid: str, args: dict[str, Any]) -> dict[str, Any]:
        """Permanently remove one owner-scoped canvas document behind confirm + revision guards."""
        _reject_unknown_args(args, {"canvas_id", "base_revision", "confirm"})
        if args.get("confirm") is not True:
            raise CanvasMcpError(
                "delete_canvas 会永久删除整张画布及其全部节点、连线与视口：必须显式传入 confirm=true；"
                "本次未删除任何画布。",
                "confirmation_required",
            )
        base_revision = _base_revision_arg(args)
        state, revision = self._load(uid)
        canvas = self._canvas(state, args.get("canvas_id"))
        if base_revision != revision:
            raise _state_conflict(base_revision, revision)
        canvas_id = str(canvas.get("id") or "")
        state["projects"] = [
            item for item in state.get("projects") or [] if item is not canvas
        ]
        saved_revision = self._save(uid, state, revision)
        return {
            "revision": saved_revision,
            "deleted_canvas_id": canvas_id,
            "remaining": len(state["projects"]),
        }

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

    def duplicate_node(self, uid: str, args: dict[str, Any]) -> dict[str, Any]:
        """Deep-copy one non-group node with fresh node/image ids under a revision guard."""
        allowed = {"canvas_id", "node_id", "base_revision", "offset_x", "offset_y"}
        _reject_unknown_args(args, allowed)
        base_revision = _base_revision_arg(args)
        offset_x = _number(
            args.get("offset_x"), "offset_x",
            default=DUPLICATE_DEFAULT_OFFSET,
            low=-MAX_DUPLICATE_OFFSET, high=MAX_DUPLICATE_OFFSET,
        )
        offset_y = _number(
            args.get("offset_y"), "offset_y",
            default=DUPLICATE_DEFAULT_OFFSET,
            low=-MAX_DUPLICATE_OFFSET, high=MAX_DUPLICATE_OFFSET,
        )
        state, revision = self._load(uid)
        canvas = self._canvas(state, args.get("canvas_id"))
        source = self._node(canvas, args.get("node_id"))
        if base_revision != revision:
            raise _state_conflict(base_revision, revision)
        source_id = str(source.get("id") or "")
        if str(source.get("type") or "") == "group":
            raise CanvasMcpError(
                "duplicate_node 不支持 group 节点：分组由成员 metadata.groupId 与包围盒共同决定；"
                "请改为逐个复制组内成员后，再用 group_nodes 重新分组",
                "invalid_arguments",
            )
        source_position = source.get("position") if isinstance(source.get("position"), dict) else {}
        source_x, source_y = source_position.get("x"), source_position.get("y")
        if not (_is_number(source_x) and _is_number(source_y)):
            raise CanvasMcpError(
                f"节点 {source_id} 的坐标数据异常，无法复制", "invalid_canvas_state", 409
            )
        new_x = float(source_x) + float(offset_x)
        new_y = float(source_y) + float(offset_y)
        if abs(new_x) > MAX_DUPLICATE_COORD or abs(new_y) > MAX_DUPLICATE_COORD:
            raise CanvasMcpError(
                "副本坐标超出范围（±1000000）；请减小 offset_x / offset_y", "invalid_arguments"
            )
        existing_ids = {
            str(item.get("id") or "")
            for item in canvas.get("nodes") or []
            if isinstance(item, dict)
        }
        new_id = _new_id("node")
        while new_id in existing_ids:
            new_id = _new_id("node")
        duplicate = copy.deepcopy(source)
        duplicate["id"] = new_id
        duplicate["title"] = _duplicate_title(source.get("title"))
        position = duplicate.get("position")
        if not isinstance(position, dict):
            position = {}
            duplicate["position"] = position
        position["x"] = _compact_number(new_x)
        position["y"] = _compact_number(new_y)
        metadata = duplicate.get("metadata")
        if not isinstance(metadata, dict):
            metadata = {}
            duplicate["metadata"] = metadata
        image_id_map: dict[str, str] = {}
        new_image_ids: list[str] = []
        images = metadata.get("images")
        if isinstance(images, list):
            for image in images:
                if not isinstance(image, dict):
                    continue
                new_image_id = _new_id("img")
                old_image_id = image.get("id")
                if isinstance(old_image_id, str) and old_image_id:
                    image_id_map[old_image_id] = new_image_id
                image["id"] = new_image_id
                new_image_ids.append(new_image_id)
        if "primaryImageId" in metadata:
            old_primary = metadata.get("primaryImageId")
            mapped_primary = image_id_map.get(old_primary) if isinstance(old_primary, str) else None
            if mapped_primary:
                metadata["primaryImageId"] = mapped_primary
            elif new_image_ids:
                metadata["primaryImageId"] = new_image_ids[0]
            else:
                metadata.pop("primaryImageId", None)
        canvas["nodes"].append(duplicate)
        canvas["updatedAt"] = _now_iso()
        saved_revision = self._save(uid, state, revision)
        return {
            "revision": saved_revision,
            "canvas_id": str(canvas.get("id") or ""),
            "source_node_id": source_id,
            "new_node_id": new_id,
            "node": duplicate,
            "offset": {"x": offset_x, "y": offset_y},
        }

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

    def delete_connection(self, uid: str, args: dict[str, Any]) -> dict[str, Any]:
        """Delete exactly one edge; never touches nodes, groups or other edges."""
        _reject_unknown_args(args, {"canvas_id", "connection_id", "base_revision"})
        base_revision = _base_revision_arg(args)
        state, revision = self._load(uid)
        canvas = self._canvas(state, args.get("canvas_id"))
        connection_id = _text(
            args.get("connection_id"), "connection_id", max_length=200, required=True
        )
        if base_revision != revision:
            raise _state_conflict(base_revision, revision)
        connections = canvas["connections"]
        removed = next(
            (
                edge
                for edge in connections
                if isinstance(edge, dict) and str(edge.get("id") or "") == connection_id
            ),
            None,
        )
        if removed is None:
            raise CanvasMcpError(f"未找到连线：{connection_id}", "connection_not_found", 404)
        canvas["connections"] = [edge for edge in connections if edge is not removed]
        canvas["updatedAt"] = _now_iso()
        saved_revision = self._save(uid, state, revision)
        return {
            "revision": saved_revision,
            "canvas_id": str(canvas.get("id") or ""),
            "connection_id": connection_id,
            "deleted": True,
            "remaining_connections": len(canvas["connections"]),
        }

    def group_nodes(self, uid: str, args: dict[str, Any]) -> dict[str, Any]:
        _reject_unknown_args(args, {"canvas_id", "node_ids", "title"})
        state, revision = self._load(uid)
        canvas = self._canvas(state, args.get("canvas_id"))
        node_ids = _id_list(args.get("node_ids"), "node_ids", min_items=2, max_items=MAX_GROUP_IDS)
        by_id = {
            str(item.get("id") or ""): item
            for item in canvas.get("nodes") or []
            if isinstance(item, dict)
        }
        members: list[dict[str, Any]] = []
        for nid in node_ids:
            node = by_id.get(nid)
            if node is None:
                raise CanvasMcpError(f"未找到节点：{nid}", "node_not_found", 404)
            if str(node.get("type")) == "group":
                raise CanvasMcpError(f"节点 {nid} 已经是分组节点，不能再分组", "invalid_arguments")
            metadata = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}
            if metadata.get("groupId"):
                raise CanvasMcpError(
                    f"节点 {nid} 已在分组 {metadata.get('groupId')} 中；请先 ungroup_nodes 再重新分组",
                    "invalid_arguments",
                )
            members.append(node)

        boxes = [_node_box(node) for node in members]
        min_x = min(box[0] for box in boxes)
        min_y = min(box[1] for box in boxes)
        max_x = max(box[0] + box[2] for box in boxes)
        max_y = max(box[1] + box[3] for box in boxes)
        existing_groups = sum(
            1 for item in canvas.get("nodes") or [] if isinstance(item, dict) and str(item.get("type")) == "group"
        )
        default_title = f"分组 {existing_groups + 1}"
        title = _text(args.get("title"), "title", max_length=MAX_TITLE, default=default_title) or default_title
        group_id = _new_id("node")
        group = {
            "id": group_id,
            "type": "group",
            "title": title,
            "position": {
                "x": _compact_number(min_x - 20),
                "y": _compact_number(min_y - 56),
            },
            "width": _compact_number(max_x - min_x + 40),
            "height": _compact_number(max_y - min_y + 76),
            "metadata": {"status": "idle"},
        }
        for node in members:
            if not isinstance(node.get("metadata"), dict):
                node["metadata"] = {}
            node["metadata"]["groupId"] = group_id
        # The browser puts the group frame underneath its children (UI z-index 0).
        canvas["nodes"].insert(0, group)
        canvas["updatedAt"] = _now_iso()
        saved_revision = self._save(uid, state, revision)
        return {
            "revision": saved_revision,
            "canvas_id": str(canvas.get("id") or ""),
            "group": group,
            "member_ids": node_ids,
        }

    def ungroup_nodes(self, uid: str, args: dict[str, Any]) -> dict[str, Any]:
        _reject_unknown_args(args, {"canvas_id", "group_ids"})
        state, revision = self._load(uid)
        canvas = self._canvas(state, args.get("canvas_id"))
        group_ids = _id_list(args.get("group_ids"), "group_ids", min_items=1, max_items=MAX_GROUP_IDS)
        group_set = set(group_ids)
        for gid in group_ids:
            node = self._node(canvas, gid)
            if str(node.get("type")) != "group":
                raise CanvasMcpError(f"节点 {gid} 不是分组节点（type=group）", "invalid_arguments")
        released_ids: list[str] = []
        for node in canvas.get("nodes") or []:
            if not isinstance(node, dict):
                continue
            metadata = node.get("metadata")
            if isinstance(metadata, dict):
                group_ref = metadata.get("groupId")
                if isinstance(group_ref, str) and group_ref in group_set:
                    released_ids.append(str(node.get("id") or ""))
                    metadata.pop("groupId", None)
        canvas["nodes"] = [
            item
            for item in canvas.get("nodes") or []
            if not (isinstance(item, dict) and str(item.get("id") or "") in group_set)
        ]
        before = len(canvas["connections"])
        canvas["connections"] = [
            edge
            for edge in canvas["connections"]
            if not (
                isinstance(edge, dict)
                and (str(edge.get("fromNodeId") or "") in group_set or str(edge.get("toNodeId") or "") in group_set)
            )
        ]
        canvas["updatedAt"] = _now_iso()
        saved_revision = self._save(uid, state, revision)
        return {
            "revision": saved_revision,
            "canvas_id": str(canvas.get("id") or ""),
            "removed_group_ids": group_ids,
            "released_node_ids": released_ids,
            "removed_connections": before - len(canvas["connections"]),
        }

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

    # ------------------------------------------------- generation (billable)
    @staticmethod
    def _generation_task_view(
        task: dict[str, Any], *, include_result: bool = True
    ) -> dict[str, Any]:
        """Return one owner-visible task without base64 blobs or server fields."""
        request = task.get("request") if isinstance(task.get("request"), dict) else {}
        raw_result = task.get("result")
        result = (
            _strip_base64_result(raw_result)
            if include_result and raw_result is not None
            else None
        )
        try:
            n = int(request.get("n") or 1)
        except (TypeError, ValueError):
            n = 1
        return {
            "task_id": str(task.get("id") or ""),
            "kind": str(task.get("kind") or "image.generate"),
            "status": str(task.get("status") or ""),
            "model": str(task.get("model") or request.get("model") or ""),
            "prompt": str(task.get("prompt") or request.get("prompt") or ""),
            "n": n,
            "size": request.get("size") or None,
            "quality": str(request.get("quality") or "auto"),
            "image_urls": _image_result_urls(raw_result),
            "result": result,
            "error": str(task.get("error") or ""),
            "error_code": str(task.get("error_code") or ""),
            "retryable": bool(task.get("retryable")),
            "created_at": str(task.get("created_at") or ""),
            "updated_at": str(task.get("updated_at") or ""),
            "started_at": str(task.get("started_at") or ""),
            "finished_at": str(task.get("finished_at") or ""),
            "call_id": str(task.get("call_id") or ""),
        }

    @staticmethod
    def _generation_task_list_item(task: dict[str, Any]) -> dict[str, Any]:
        """Project a lightweight list summary; never exposes result/base64."""
        raw_urls = task.get("image_urls")
        image_urls = (
            [url for url in raw_urls if isinstance(url, str)]
            if isinstance(raw_urls, list)
            else []
        )
        return {
            "task_id": str(task.get("id") or task.get("task_id") or ""),
            "kind": str(task.get("kind") or "image.generate"),
            "status": str(task.get("status") or ""),
            "model": str(task.get("model") or ""),
            "prompt": str(task.get("prompt") or ""),
            "prompt_truncated": bool(task.get("prompt_truncated")),
            "n": _int_value(task.get("n")) or 1,
            "size": task.get("size") or None,
            "quality": str(task.get("quality") or "auto"),
            "image_urls": image_urls,
            "error": str(task.get("error") or ""),
            "error_code": str(task.get("error_code") or ""),
            "retryable": bool(task.get("retryable")),
            "created_at": str(task.get("created_at") or ""),
            "updated_at": str(task.get("updated_at") or ""),
            "started_at": str(task.get("started_at") or ""),
            "finished_at": str(task.get("finished_at") or ""),
        }

    def list_image_models(self, uid: str, args: dict[str, Any]) -> dict[str, Any]:
        """The same callable image.generate catalog the portal shows, read-only."""
        _reject_unknown_args(args, set())
        try:
            catalog = creative_catalog_service.list_catalog(uid, IMAGE_GENERATE)
        except HTTPException as exc:
            raise _mcp_error_from_http(exc) from exc
        if not isinstance(catalog, dict):
            catalog = {}
        items: list[dict[str, Any]] = []
        for raw_item in catalog.get("items") or []:
            if not isinstance(raw_item, dict):
                continue
            model = str(raw_item.get("model") or "").strip()
            if not model:
                continue
            price = _safe_price(raw_item.get("price_cents"))
            effective_raw = raw_item.get("effective_price_cents")
            effective = price if effective_raw is None else _safe_price(effective_raw)
            capabilities = raw_item.get("capabilities")
            if isinstance(capabilities, dict):
                capabilities_value: Any = capabilities
            elif isinstance(capabilities, list):
                capabilities_value = [str(cap) for cap in capabilities]
            else:
                capabilities_value = {}
            operations = raw_item.get("operations")
            items.append({
                "model": model,
                "display_name": str(raw_item.get("display_name") or model),
                "vendor": str(raw_item.get("vendor") or ""),
                "unit": str(raw_item.get("unit") or "image"),
                "price_cents": price,
                "effective_price_cents": effective,
                "free_active": bool(raw_item.get("free_active")),
                "promotion_name": str(raw_item.get("promotion_name") or ""),
                "capabilities": capabilities_value,
                "operations": [str(op) for op in operations] if isinstance(operations, list) else [],
                "callable": bool(raw_item.get("callable")),
            })
        return {
            "operation": IMAGE_GENERATE,
            "group_code": str(catalog.get("group_code") or ""),
            "group_id": catalog.get("group_id"),
            "revision": str(catalog.get("revision") or ""),
            "default_model": IMAGE_MODEL_DEFAULT,
            "currency": "CNY",
            "price_note": (
                "price_cents / effective_price_cents 单位为人民币分（¥0.01）；unit=image 表示按张计费；"
                "effective_price_cents 为当前分组/活动后的实际单价。"
            ),
            "items": items,
            "empty_reason": catalog.get("empty_reason"),
        }

    def generate_image(
        self, uid: str, args: dict[str, Any], *, base_url: str = ""
    ) -> dict[str, Any]:
        """Create one real generation task; only an explicit confirm=true opts in."""
        _reject_unknown_args(
            args,
            {"prompt", "model", "n", "size", "quality", "confirm", "client_request_id"},
        )
        if args.get("confirm") is not True:
            raise CanvasMcpError(
                "generate_image 会通过当前账号钱包真实计费：必须显式传入 confirm=true（表示用户已同意本次提交）；"
                "本次未创建任务、未扣费。",
                "confirmation_required",
            )
        prompt = _text(args.get("prompt"), "prompt", max_length=MAX_TEXT, required=True)
        model_arg: str | None = None
        if args.get("model") is not None:
            model_arg = _text(args["model"], "model", max_length=MAX_MODEL_NAME)
        n = args.get("n")
        n = 1 if n is None else n
        if isinstance(n, bool) or not isinstance(n, int) or n < 1 or n > MAX_IMAGES_PER_TASK:
            raise CanvasMcpError("n 必须是 1 到 4 的整数", "invalid_arguments")
        size = args.get("size")
        if size is not None:
            if not isinstance(size, str):
                raise CanvasMcpError("size 必须是字符串", "invalid_arguments")
            size = size.strip()
            if len(size) > MAX_IMAGE_SIZE_ARG:
                raise CanvasMcpError(
                    f"size 过长（最多 {MAX_IMAGE_SIZE_ARG} 字符）", "invalid_arguments"
                )
            size = size or None
        quality = args.get("quality")
        quality_given = quality is not None
        if quality is None:
            quality = "auto"
        elif not isinstance(quality, str):
            raise CanvasMcpError("quality 必须是字符串", "invalid_arguments")
        else:
            quality = quality.strip() or "auto"
        if len(quality) > MAX_IMAGE_QUALITY_ARG:
            raise CanvasMcpError(
                f"quality 过长（最多 {MAX_IMAGE_QUALITY_ARG} 字符）", "invalid_arguments"
            )
        try:
            client_request_id = validate_client_request_id(args.get("client_request_id"))
        except CreativeTaskError as exc:
            raise CanvasMcpError(str(exc), "invalid_arguments") from exc

        # A replay of an already accepted idempotency key must return the
        # original task even if the catalog/capabilities changed afterwards.
        if client_request_id:
            lookup = getattr(
                creative_task_service, "get_task_by_client_request_id", None
            )
            if callable(lookup):
                try:
                    existing = lookup(uid, client_request_id)
                except CreativeTaskError as exc:
                    raise _mcp_error_from_task(exc) from exc
                if isinstance(existing, dict):
                    result = self._generation_task_view(existing)
                    result["created"] = False
                    result["deduplicated"] = True
                    return result

        try:
            from api.user_workshop import prepare_workshop_generate_request

            model_value, prompt_value, _decision = prepare_workshop_generate_request(
                uid, model=model_arg, prompt=prompt
            )
        except HTTPException as exc:
            raise _mcp_error_from_http(exc) from exc

        # prepare_workshop_generate_request already validates model eligibility;
        # the catalog read here supplies the capability limits it does not
        # check (max_n / size_options / enumerated quality).
        try:
            catalog = creative_catalog_service.list_catalog(uid, IMAGE_GENERATE)
        except HTTPException as exc:
            raise _mcp_error_from_http(exc) from exc
        raw_items = catalog.get("items") if isinstance(catalog, dict) else None
        selected: dict[str, Any] | None = None
        if isinstance(raw_items, list):
            for raw_item in raw_items:
                if (
                    isinstance(raw_item, dict)
                    and str(raw_item.get("model") or "").strip() == model_value
                ):
                    selected = raw_item
                    break
        if selected is None:
            raise CanvasMcpError(
                f"模型 {model_value} 不在当前账号可用的 image.generate 目录中（模型不存在或已下架）；"
                "请先调用 list_image_models 查看可用模型",
                "model_not_found",
                404,
            )
        if not bool(selected.get("callable")):
            raise CanvasMcpError(
                f"模型 {model_value} 当前不可调用（callable=false）；"
                "请先调用 list_image_models 查看当前账号可用模型",
                "model_not_available",
                409,
            )
        _validate_generation_capabilities(
            selected.get("capabilities"),
            model=model_value,
            n=n,
            size=size,
            quality=quality,
            quality_given=quality_given,
        )

        task_request: dict[str, Any] = {
            "model": model_value,
            "prompt": prompt_value,
            "n": n,
            "size": size,
            "quality": quality,
            "base_url": str(base_url or ""),
        }
        if client_request_id is not None:
            task_request["client_request_id"] = client_request_id
        try:
            task, created = creative_task_service.create_task(uid, task_request)
        except CreativeTaskError as exc:
            raise _mcp_error_from_task(exc) from exc
        except HTTPException as exc:
            raise _mcp_error_from_http(exc) from exc
        if not isinstance(task, dict) or not str(task.get("id") or ""):
            raise CanvasMcpError(
                "任务提交返回结果异常，请用 get_generation_task 查询确认",
                "task_submission_failed",
                502,
            )
        result = self._generation_task_view(task)
        result["created"] = bool(created)
        result["deduplicated"] = not bool(created)
        return result

    def get_generation_task(self, uid: str, args: dict[str, Any]) -> dict[str, Any]:
        """Owner-scoped read of one generation task; another owner's id is a 404."""
        _reject_unknown_args(args, {"task_id"})
        task_id = _text(args.get("task_id"), "task_id", max_length=MAX_TASK_ID, required=True)
        try:
            task = creative_task_service.get_task(uid, task_id)
        except CreativeTaskError as exc:
            raise _mcp_error_from_task(exc) from exc
        if task is None:
            raise CanvasMcpError("任务不存在", "task_not_found", 404)
        return self._generation_task_view(task)

    def list_generation_tasks(self, uid: str, args: dict[str, Any]) -> dict[str, Any]:
        """Owner-scoped read-only lightweight page of this user's tasks."""
        _reject_unknown_args(args, {"status", "limit", "offset"})
        status_arg = args.get("status")
        if status_arg is None:
            status = ""
        elif isinstance(status_arg, str):
            status = status_arg.strip().lower()
        else:
            raise CanvasMcpError("status 必须是字符串", "invalid_arguments")
        if status and status not in TASK_STATUSES:
            raise CanvasMcpError(
                "status 必须是 queued / running / succeeded / failed 之一，或空字符串",
                "invalid_arguments",
            )
        limit = args.get("limit", DEFAULT_TASK_LIST_LIMIT)
        if (
            isinstance(limit, bool)
            or not isinstance(limit, int)
            or limit < 1
            or limit > MAX_TASK_LIST_LIMIT
        ):
            raise CanvasMcpError(
                f"limit 必须是 1 到 {MAX_TASK_LIST_LIMIT} 的整数", "invalid_arguments"
            )
        offset = args.get("offset", 0)
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise CanvasMcpError("offset 必须是非负整数", "invalid_arguments")
        try:
            page = creative_task_service.list_task_summaries(
                uid, limit=limit, offset=offset, status=status
            )
        except CreativeTaskError as exc:
            raise _mcp_error_from_task(exc) from exc
        except HTTPException as exc:
            raise _mcp_error_from_http(exc) from exc
        if not isinstance(page, dict):
            page = {}
        raw_items = page.get("items")
        items = [
            self._generation_task_list_item(task)
            for task in (raw_items if isinstance(raw_items, list) else [])
            if isinstance(task, dict)
        ]
        return {
            "items": items,
            "total": _int_value(page.get("total")),
            "limit": limit,
            "offset": offset,
        }

    def apply_generation_result(self, uid: str, args: dict[str, Any]) -> dict[str, Any]:
        """Append one successful owner-scoped generation task to an image node.

        The write is a real canvas save guarded by the caller's latest
        revision.  Re-applying the same task never duplicates its images and
        is a no-op (no revision bump) when the node already reflects it.
        """
        _reject_unknown_args(args, {"canvas_id", "node_id", "task_id", "base_revision"})
        if "base_revision" not in args or args.get("base_revision") is None:
            raise CanvasMcpError(
                "缺少参数 base_revision（先用 read_canvas 获取 revision）", "invalid_arguments"
            )
        base_revision = _non_negative_int(args["base_revision"], "base_revision")
        task_id = _text(args.get("task_id"), "task_id", max_length=MAX_TASK_ID, required=True)
        state, revision = self._load(uid)
        canvas = self._canvas(state, args.get("canvas_id"))
        node = self._node(canvas, args.get("node_id"))
        if base_revision != revision:
            raise CanvasMcpError(
                f"画布版本不一致（state_conflict）：base_revision={base_revision}，"
                f"当前 revision={revision}；请先重新 read_canvas，再重试本次修改",
                "state_conflict",
                409,
            )
        node_type = str(node.get("type") or "")
        if node_type != "image":
            raise CanvasMcpError(
                f"apply_generation_result 只能写入 image 节点（{node.get('id')} 的 type={node_type or 'unknown'}）",
                "node_not_image",
            )
        try:
            task = creative_task_service.get_task(uid, task_id)
        except CreativeTaskError as exc:
            raise _mcp_error_from_task(exc) from exc
        if task is None:
            raise CanvasMcpError("任务不存在", "task_not_found", 404)
        if str(task.get("kind") or "") != "image.generate":
            raise CanvasMcpError(
                "该任务不是 image.generate 生图任务，不能回填到画布", "unsupported_task_kind"
            )
        status = str(task.get("status") or "")
        if status != "succeeded":
            raise CanvasMcpError(
                f"只有 succeeded 的生图任务才能回填（当前 status={status or 'unknown'}）；"
                "请继续用 get_generation_task 轮询；失败或未完成的任务不会写入画布",
                "task_not_succeeded",
                409,
            )
        view = self._generation_task_view(task)
        items = _image_result_items(view.get("result"))
        if not items:
            items = [
                {"url": url}
                for url in (view.get("image_urls") or [])
                if isinstance(url, str) and url
            ]
        if not items:
            raise CanvasMcpError(
                "该任务没有可回填的图片 URL（image_urls 为空），未写入画布",
                "task_has_no_images",
                409,
            )

        metadata = node.get("metadata")
        if not isinstance(metadata, dict):
            metadata = {}
            node["metadata"] = metadata
        before = json.dumps(node, ensure_ascii=False, sort_keys=True, default=str)
        images = metadata.get("images") if isinstance(metadata.get("images"), list) else []
        by_url: dict[str, dict[str, Any]] = {}
        for raw_image in images:
            if isinstance(raw_image, dict):
                url_key = str(raw_image.get("url") or "")
                if url_key and url_key not in by_url:
                    by_url[url_key] = raw_image
        raw_applied = metadata.get("appliedGenerationTaskIds")
        applied_ids = (
            [item for item in raw_applied if isinstance(item, str)]
            if isinstance(raw_applied, list)
            else []
        )
        already_applied = task_id in applied_ids
        added_ids: list[str] = []
        added_urls: list[str] = []
        for item in items:
            url = item["url"]
            if url in by_url:
                continue
            image: dict[str, Any] = {"id": _new_id("img"), "url": url}
            # The browser's CanvasImageResult normalizer keeps naturalWidth /
            # naturalHeight (not width/height) on each image entry.
            width = item.get("width")
            height = item.get("height")
            if width is not None:
                image["naturalWidth"] = width
            if height is not None:
                image["naturalHeight"] = height
            images.append(image)
            by_url[url] = image
            added_ids.append(str(image["id"]))
            added_urls.append(url)

        # Like a browser generation result, the first image of this task
        # becomes the node's primary image.
        first_image = by_url.get(items[0]["url"])
        primary_id = ""
        if isinstance(first_image, dict):
            primary_id = str(first_image.get("id") or "")
            if not primary_id:
                primary_id = _new_id("img")
                first_image["id"] = primary_id
        metadata["images"] = images
        if primary_id:
            metadata["primaryImageId"] = primary_id
        # Only non-empty task fields overwrite node metadata: an unknown
        # upstream size must not downgrade what the node already knows.
        prompt_value = str(view.get("prompt") or "").strip()
        if prompt_value:
            metadata["prompt"] = prompt_value
        model_value = str(view.get("model") or "").strip()
        if model_value:
            metadata["model"] = model_value
        size_value = view.get("size")
        if isinstance(size_value, str) and size_value.strip():
            metadata["size"] = size_value.strip()
        quality_value = str(view.get("quality") or "").strip()
        if quality_value:
            metadata["quality"] = quality_value
        try:
            count_value = int(view.get("n") or 1)
        except (TypeError, ValueError):
            count_value = 1
        metadata["count"] = count_value if count_value > 0 else 1
        metadata["generationType"] = "generation"
        metadata["status"] = "success"
        metadata.pop("generationStartedAt", None)
        metadata.pop("errorDetails", None)
        applied_ids = [item for item in applied_ids if item != task_id]
        applied_ids.append(task_id)
        metadata["appliedGenerationTaskIds"] = applied_ids[-MAX_APPLIED_TASK_IDS:]

        after = json.dumps(node, ensure_ascii=False, sort_keys=True, default=str)
        changed = before != after
        saved_revision = revision
        if changed:
            canvas["updatedAt"] = _now_iso()
            saved_revision = self._save(uid, state, revision)
        return {
            "revision": saved_revision,
            "canvas_id": str(canvas.get("id") or ""),
            "task_id": task_id,
            "node": node,
            "applied": changed,
            "idempotent": not changed,
            "already_applied": already_applied,
            "added_image_ids": added_ids,
            "added_image_urls": added_urls,
            "primary_image_id": primary_id,
            "image_urls": [item["url"] for item in items],
        }

    # ----------------------------------------------------------- wallet (read-only)
    def get_wallet(self, uid: str, args: dict[str, Any]) -> dict[str, Any]:
        """Owner-scoped read-only wallet snapshot.  All amounts are CNY cents."""
        _reject_unknown_args(args, set())
        billing = billing_module.user_billing_service
        try:
            summary = billing.summary(uid)
            records = billing.billing_records(uid, limit=WALLET_RECENT_USAGE_LIMIT)
        except NotFoundError as exc:
            raise CanvasMcpError("钱包账号不存在", "wallet_not_found", 404) from exc
        except BillingError as exc:
            raise CanvasMcpError(
                str(exc).strip()[:500] or "钱包信息暂时不可用", "wallet_unavailable", 400
            ) from exc
        if not isinstance(summary, dict):
            summary = {}
        raw_wallet = summary.get("wallet") if isinstance(summary.get("wallet"), dict) else {}
        raw_plan = summary.get("plan") if isinstance(summary.get("plan"), dict) else None
        raw_subscription = (
            summary.get("subscription") if isinstance(summary.get("subscription"), dict) else None
        )
        raw_group = summary.get("group") if isinstance(summary.get("group"), dict) else None
        raw_usage = summary.get("usage") if isinstance(summary.get("usage"), dict) else {}

        plan = None
        if raw_plan is not None:
            plan = {
                "code": str(raw_plan.get("code") or ""),
                "name": str(raw_plan.get("name") or ""),
                "description": str(raw_plan.get("description") or ""),
                "price_cents": _int_value(raw_plan.get("price_cents")),
                "duration_days": _int_value(raw_plan.get("duration_days")),
                "discount_bp": _int_value(raw_plan.get("discount_bp")),
                "included_cents": _int_value(raw_plan.get("included_cents")),
            }
        subscription = None
        if raw_subscription is not None:
            subscription = {
                "plan_name": str(raw_subscription.get("plan_name") or ""),
                "status": str(raw_subscription.get("status") or ""),
                "started_at": str(raw_subscription.get("started_at") or ""),
                "expires_at": str(raw_subscription.get("expires_at") or ""),
            }
        group = None
        if raw_group is not None:
            group = {
                "code": str(raw_group.get("code") or ""),
                "name": str(raw_group.get("name") or ""),
                "multiplier_bp": _int_value(raw_group.get("multiplier_bp")),
            }
        recent_usage: list[dict[str, Any]] = []
        if isinstance(records, list):
            for row in records[:WALLET_RECENT_USAGE_LIMIT]:
                if not isinstance(row, dict):
                    continue
                # Explicit allow-list: never return user_id / call_id / internal ids.
                recent_usage.append({
                    "model": str(row.get("model") or ""),
                    "endpoint": str(row.get("endpoint") or ""),
                    "unit": str(row.get("unit") or ""),
                    "quantity": _int_value(row.get("quantity")),
                    "unit_price_cents": _int_value(row.get("unit_price_cents")),
                    "amount_cents": _int_value(row.get("amount_cents")),
                    "status": str(row.get("status") or ""),
                    "description": str(row.get("description") or ""),
                    "created_at": str(row.get("created_at") or ""),
                })
        return {
            "currency": "CNY",
            "unit": "cent",
            "unit_note": (
                "所有 *_cents 字段单位均为人民币分（1 元 = 100 分）；"
                "balance_cents 为可用余额，held_cents 为冻结金额。"
            ),
            "wallet": {
                "balance_cents": _int_value(raw_wallet.get("balance_cents")),
                "held_cents": _int_value(raw_wallet.get("held_cents")),
            },
            "plan": plan,
            "subscription": subscription,
            "group": group,
            "usage": {
                "calls_30d": _int_value(raw_usage.get("calls_30d")),
                "spent_cents_30d": _int_value(raw_usage.get("spent_cents_30d")),
            },
            "recent_usage": recent_usage,
            "recent_usage_limit": WALLET_RECENT_USAGE_LIMIT,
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
        if name == "update_canvas":
            return self.update_canvas(uid, args)
        if name == "delete_canvas":
            return self.delete_canvas(uid, args)
        if name == "create_node":
            return self.create_node(uid, args, base_url=base_url)
        if name == "update_node":
            return self.update_node(uid, args, base_url=base_url)
        if name == "duplicate_node":
            return self.duplicate_node(uid, args)
        if name == "connect_nodes":
            return self.connect_nodes(uid, args)
        if name == "delete_node":
            return self.delete_node(uid, args)
        if name == "delete_connection":
            return self.delete_connection(uid, args)
        if name == "group_nodes":
            return self.group_nodes(uid, args)
        if name == "ungroup_nodes":
            return self.ungroup_nodes(uid, args)
        if name == "upload_reference":
            return self.upload_reference(uid, args, base_url=base_url)
        if name == "list_image_models":
            return self.list_image_models(uid, args)
        if name == "generate_image":
            return self.generate_image(uid, args, base_url=base_url)
        if name == "get_generation_task":
            return self.get_generation_task(uid, args)
        if name == "list_generation_tasks":
            return self.list_generation_tasks(uid, args)
        if name == "apply_generation_result":
            return self.apply_generation_result(uid, args)
        if name == "get_wallet":
            return self.get_wallet(uid, args)
        raise CanvasMcpError(f"未知工具：{name}", "unknown_tool", 404)


canvas_mcp_service = UserCanvasMcpService()

__all__ = [
    "CANVAS_MCP_NAMESPACE",
    "CanvasMcpError",
    "TOOL_DEFINITIONS",
    "UserCanvasMcpService",
    "canvas_mcp_service",
]
