"""1.9.80: admin API reference built from the live FastAPI OpenAPI schema.

The reference page is generated from the same route/schema declarations that
serve the API, so it cannot silently drift from the implementation.  Curated
overrides below add what OpenAPI cannot know for a few raw-body endpoints
(multipart image edits), Chinese titles/examples for the public API, and
auth-mode hints.  Everything is admin-only and cached per app instance.

Placeholders used in generated curl examples:
``{{BASE_URL}}``, ``{{ADMIN_TOKEN}}``, ``{{API_KEY}}``.
"""

from __future__ import annotations

import copy
import json
import re
import time
from typing import Any

from fastapi import APIRouter, Header, Request

from api.support import require_admin

_HTTP_METHODS = ("get", "post", "put", "patch", "delete")
_METHOD_SORT = {"GET": 0, "POST": 1, "PUT": 2, "PATCH": 3, "DELETE": 4}
_MAX_FIELDS = 80
_MAX_EXAMPLE_DEPTH = 4

_GROUPS: tuple[dict[str, str], ...] = (
    {
        "key": "external",
        "label": "对外 API",
        "description": "OpenAI / Anthropic 兼容调用入口（用户 API Key 鉴权）；支持 JSON、multipart 与 SSE 流式响应。",
    },
    {
        "key": "auth",
        "label": "登录与用户密钥",
        "description": "管理员登录、会话状态、密码重置与用户密钥管理。",
    },
    {
        "key": "accounts",
        "label": "账号与号池",
        "description": "账号列表/筛选/排序、分组、导入导出、凭据修复、内存禁言与治理。",
    },
    {
        "key": "images",
        "label": "图片任务、图库与存储",
        "description": "图片任务（含图生图）、图库查询/清理、本地/R2/图床存储与备份。",
    },
    {
        "key": "network",
        "label": "代理与外部服务",
        "description": "出口代理节点/分组、CPA、Sub2API、第三方画布与模型目录。",
    },
    {
        "key": "observability",
        "label": "日志、监控与概览",
        "description": "调用日志、实时监控快照与 Dashboard 聚合。",
    },
    {
        "key": "system",
        "label": "系统设置与运维",
        "description": "配置读写、调度/队列/数据库维护、备份、升级、调试日志与提示词源。",
    },
    {
        "key": "other",
        "label": "公共资源与其他",
        "description": "版本、公开文件与 OpenAPI 未声明的静态资源读取接口。",
    },
)

_PUBLIC_AUTH = {
    "type": "public",
    "label": "无需认证",
    "header": "",
    "description": "公开接口，不需要 Authorization 请求头。",
}
_ADMIN_AUTH = {
    "type": "admin",
    "label": "管理员密钥",
    "header": "Authorization: Bearer {{ADMIN_TOKEN}}",
    "description": "使用控制台管理密钥（或管理员登录会话）调用：Authorization: Bearer <管理员密钥>。",
}
_API_KEY_AUTH = {
    "type": "api_key",
    "label": "API Key",
    "header": "Authorization: Bearer {{API_KEY}}",
    "description": "使用「用户密钥与额度」中创建的 API Key：Authorization: Bearer <API Key>。",
}
_OPTIONAL_AUTH = {
    "type": "optional",
    "label": "可选认证",
    "header": "Authorization: Bearer {{ADMIN_TOKEN}}",
    "description": "可匿名调用；携带管理员密钥时返回已登录身份信息。",
}
_CONDITIONAL_AUTH = {
    "type": "conditional",
    "label": "取决于登录模式",
    "header": "Authorization: Bearer {{ADMIN_TOKEN}}",
    "description": "账号密码模式：JSON body 提交 username/password，无需 Authorization；密钥模式：Authorization: Bearer <管理员密钥>。",
}
_IDENTITY_AUTH = {
    "type": "identity",
    "label": "用户 API Key / 管理员密钥",
    "header": "Authorization: Bearer {{API_KEY}}",
    "description": "允许用户 API Key 或管理员密钥（require_identity）：Authorization: Bearer <key>。",
}

_PARAM_DESCRIPTIONS = {
    "page": "页码，从 1 开始。",
    "page_size": "每页返回条数。",
    "keyword": "关键字搜索；短字段（邮箱/ID/来源/状态/分组等）默认参与匹配。",
    "search_token": "为 true 时额外扫描 access_token（更慢，默认 false）。",
    "status": "状态筛选；all 表示不过滤。",
    "group_id": "账号组 ID；all 表示全部账号组。",
    "credential": "凭据筛选：all/usable/recoverable/unavailable/rt_missing/rt_invalid/at_expiring。",
    "sort": "排序方式：default/quota_asc/quota_desc/last_used_desc/last_used_asc/failures_desc/created_desc/created_asc/expires_asc。",
    "limit": "返回条数上限。",
    "compact": "传 1 返回紧凑列表视图（减少监控载荷）。",
    "start_date": "开始日期（含），YYYY-MM-DD。",
    "end_date": "结束日期（含），YYYY-MM-DD。",
}

_FIELD_DESCRIPTIONS = {
    "prompt": "提示词 / 指令文本。",
    "model": "模型名称；可用模型见 GET /v1/models 或 GET /api/model-catalog。",
    "n": "生成数量。",
    "size": "输出尺寸（如 1024x1024）；不传由模型决定。",
    "quality": "生成质量（常见值 auto / low / medium / high，以模型支持为准）。",
    "response_format": "返回格式，常见 b64_json 或 url。",
    "output_format": "输出文件格式（取决于模型/接口）。",
    "output_compression": "输出压缩率（取决于模型/格式）。",
    "history_disabled": "是否不把本次请求写入对话历史。",
    "stream": "是否流式返回（通常为 SSE / text/event-stream）。",
    "messages": "对话消息数组（role / content）。",
    "role": "消息角色（user / assistant / system）。",
    "content": "消息内容（文本或内容片段数组）。",
    "input": "Responses API 的输入内容。",
    "max_tokens": "最大输出 token 数。",
    "username": "管理员用户名。",
    "password": "管理员密码。",
    "new_password": "新密码。",
    "client_task_id": "客户端任务 ID（幂等与任务查询用）。",
    "ids": "任务 ID 列表；多个值用逗号分隔。",
    "kind": "任务类型：ppt 或 psd。",
}

_PUBLIC_AUTH_PATHS = {"/version", "/auth/config", "/files/{file_path}"}


def _group_for(path: str) -> str:
    if path.startswith("/v1/"):
        return "external"
    if path.startswith("/auth/") or path.startswith("/api/auth/"):
        return "auth"
    if path.startswith("/api/accounts") or path.startswith("/api/account-groups"):
        return "accounts"
    if path.startswith((
        "/api/image-tasks",
        "/api/images",
        "/api/image-storage",
        "/api/backups",
        "/api/backup",
    )):
        return "images"
    if path.startswith((
        "/api/proxy",
        "/api/cpa",
        "/api/sub2api",
        "/api/third-party-apps",
        "/api/model-catalog",
    )):
        return "network"
    if path.startswith(("/api/logs", "/api/monitor", "/api/dashboard")):
        return "observability"
    if path.startswith((
        "/api/system",
        "/api/settings",
        "/api/prompts",
        "/api/admin/prompt-sources",
        "/metrics",
    )):
        return "system"
    return "other"


def _auth_for(method: str, path: str) -> dict[str, str]:
    if path in _PUBLIC_AUTH_PATHS:
        return dict(_PUBLIC_AUTH)
    if path == "/auth/login":
        return dict(_CONDITIONAL_AUTH)
    if path == "/auth/status":
        return dict(_OPTIONAL_AUTH)
    if path.startswith("/v1/"):
        if path == "/v1/messages":
            return {
                "type": "api_key",
                "label": "API Key（Bearer 或 x-api-key）",
                "header": "Authorization: Bearer {{API_KEY}} / x-api-key: {{API_KEY}}",
                "description": "Anthropic 兼容：可传 Authorization: Bearer <API Key> 或 x-api-key: <API Key>；可选请求头 anthropic-version。",
            }
        return dict(_API_KEY_AUTH)
    # These handlers call require_identity(), not require_admin(): user API
    # Keys and admin keys are both accepted.
    if (
        path == "/api/prompts"
        or path.startswith("/api/image-tasks")
        or path in {"/api/third-party-apps", "/api/model-catalog"}
    ):
        return dict(_IDENTITY_AUTH)
    if path.startswith("/api/") or path == "/metrics":
        return dict(_ADMIN_AUTH)
    if path == "/auth/password/reset":
        return {
            "type": "admin",
            "label": "管理员 / 恢复密钥",
            "header": "Authorization: Bearer {{ADMIN_TOKEN}}",
            "description": "需要管理员密钥或恢复密钥：Authorization: Bearer <key>。",
        }
    return dict(_PUBLIC_AUTH)


def _clean_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _resolve_schema(spec: dict[str, Any], schema: Any) -> dict[str, Any]:
    """Resolve $ref chains (and pick the first non-null anyOf branch)."""
    seen: set[str] = set()
    current = schema if isinstance(schema, dict) else {}
    while isinstance(current, dict) and "$ref" in current:
        ref = str(current.get("$ref") or "")
        if not ref.startswith("#/components/schemas/") or ref in seen:
            return {}
        seen.add(ref)
        current = spec.get("components", {}).get("schemas", {}).get(ref.rsplit("/", 1)[-1], {})
    if isinstance(current, dict):
        for union_key in ("anyOf", "oneOf"):
            options = current.get(union_key)
            if isinstance(options, list):
                for option in options:
                    resolved = _resolve_schema(spec, option)
                    if resolved.get("type") == "null":
                        continue
                    if resolved:
                        return resolved
    return current if isinstance(current, dict) else {}


def _schema_type_label(spec: dict[str, Any], schema: Any) -> str:
    raw = schema if isinstance(schema, dict) else {}
    ref = raw.get("$ref")
    resolved = _resolve_schema(spec, raw)
    if not resolved and ref:
        return str(ref).rsplit("/", 1)[-1]
    for union_key in ("anyOf", "oneOf"):
        options = raw.get(union_key) or resolved.get(union_key)
        if isinstance(options, list):
            labels: list[str] = []
            for option in options:
                label = _schema_type_label(spec, option)
                if label and label not in labels and label != "null":
                    labels.append(label)
            if labels:
                return " | ".join(labels)
    kind = resolved.get("type")
    if isinstance(kind, list):
        kind = next((item for item in kind if item != "null"), kind[0] if kind else None)
    if kind == "array":
        item_label = _schema_type_label(spec, resolved.get("items") or {})
        return f"{item_label}[]"
    if kind == "object":
        return "object"
    if resolved.get("enum"):
        return f"{kind or 'string'}（枚举：{' / '.join(str(v) for v in resolved['enum'])}）"
    if kind == "string" and resolved.get("format"):
        return f"string（{resolved['format']}）"
    if not kind and resolved.get("properties"):
        return "object"
    return _clean_text(kind) or "any"


def _schema_example(spec: dict[str, Any], schema: Any, *, depth: int = 0) -> Any:
    """Produce a small illustrative JSON value from a schema."""
    if depth > _MAX_EXAMPLE_DEPTH:
        return None
    raw = schema if isinstance(schema, dict) else {}
    resolved = _resolve_schema(spec, raw)
    if "example" in raw and raw["example"] is not None:
        return copy.deepcopy(raw["example"])
    if "example" in resolved and resolved["example"] is not None:
        return copy.deepcopy(resolved["example"])
    if "default" in resolved and resolved["default"] is not None:
        return copy.deepcopy(resolved["default"])
    if resolved.get("enum"):
        return copy.deepcopy(resolved["enum"][0])
    if isinstance(resolved.get("examples"), list) and resolved["examples"]:
        return copy.deepcopy(resolved["examples"][0])

    kind = resolved.get("type")
    if isinstance(kind, list):
        kind = next((item for item in kind if item != "null"), None)
    if kind == "object" or resolved.get("properties"):
        props = resolved.get("properties") or {}
        required = set(resolved.get("required") or [])
        result: dict[str, Any] = {}
        chosen: list[str] = []
        for name, prop in props.items():
            resolved_prop = _resolve_schema(spec, prop)
            if name in required or "example" in prop or "default" in prop or "example" in resolved_prop or "default" in resolved_prop:
                chosen.append(name)
        if not chosen:
            chosen = list(props.keys())[:3]
        for name in chosen[:12]:
            value = _schema_example(spec, props[name], depth=depth + 1)
            if value is not None:
                result[name] = value
        return result
    if kind == "array":
        item = _schema_example(spec, resolved.get("items") or {}, depth=depth + 1)
        return [item] if item is not None else []
    if kind == "integer":
        minimum = resolved.get("minimum")
        return int(minimum) if isinstance(minimum, (int, float)) else 1
    if kind == "number":
        return 1
    if kind == "boolean":
        return True
    if kind == "string":
        return "string"
    return None


def _field_rows(
    spec: dict[str, Any],
    schema: Any,
    *,
    prefix: str = "",
    depth: int = 0,
    rows: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """Flatten an object schema into display rows (nested up to 2 levels)."""
    if rows is None:
        rows = []
    truncated = False
    resolved = _resolve_schema(spec, schema)
    props = resolved.get("properties") or {}
    required = set(resolved.get("required") or [])
    for name, prop in props.items():
        if len(rows) >= _MAX_FIELDS:
            truncated = True
            break
        prop_resolved = _resolve_schema(spec, prop)
        row: dict[str, Any] = {
            "name": f"{prefix}{name}",
            "type": _schema_type_label(spec, prop),
            "required": name in required,
            "description": _clean_text(
                prop.get("description")
                or prop_resolved.get("description")
                or _FIELD_DESCRIPTIONS.get(name, "")
            ),
        }
        for key in ("default", "example"):
            if key in prop:
                row[key] = prop[key]
            elif key in prop_resolved:
                row[key] = prop_resolved[key]
        if prop_resolved.get("enum"):
            row["enum"] = list(prop_resolved["enum"])
        rows.append(row)
        if depth >= 2:
            continue
        kind = prop_resolved.get("type")
        child_schema = prop_resolved
        child_prefix = f"{prefix}{name}."
        if kind == "array":
            items = _resolve_schema(spec, prop_resolved.get("items") or {})
            if items.get("properties"):
                child_schema = items
                child_prefix = f"{prefix}{name}[]."
            else:
                continue
        if child_schema.get("properties"):
            nested, nested_truncated = _field_rows(
                spec, child_schema, prefix=child_prefix, depth=depth + 1, rows=rows
            )
            truncated = truncated or nested_truncated
    return rows, truncated


def _parameter_view(spec: dict[str, Any], param: dict[str, Any]) -> dict[str, Any]:
    raw_schema = param.get("schema") if isinstance(param.get("schema"), dict) else {}
    schema = _resolve_schema(spec, raw_schema)
    name = str(param.get("name") or "")
    row: dict[str, Any] = {
        "name": name,
        "in": str(param.get("in") or "query"),
        "required": bool(param.get("required")),
        "type": _schema_type_label(spec, raw_schema),
        "description": _clean_text(param.get("description") or schema.get("description") or _PARAM_DESCRIPTIONS.get(name)),
    }
    for key in ("default", "example"):
        if key in param:
            row[key] = param[key]
        elif key in schema:
            row[key] = schema[key]
    if schema.get("enum"):
        row["enum"] = list(schema["enum"])
    return row


def _requests_content(spec: dict[str, Any], operation: dict[str, Any]) -> dict[str, Any]:
    request_body = operation.get("requestBody") or {}
    if not isinstance(request_body, dict):
        return {}
    if "$ref" in request_body:
        ref = str(request_body.get("$ref") or "")
        if ref.startswith("#/components/requestBodies/"):
            request_body = spec.get("components", {}).get("requestBodies", {}).get(ref.rsplit("/", 1)[-1], {})
    content = request_body.get("content") or {}
    return content if isinstance(content, dict) else {}


def _build_endpoint(
    spec: dict[str, Any],
    method: str,
    path: str,
    operation: dict[str, Any],
    override: dict[str, Any],
) -> dict[str, Any]:
    group_key = str(override.get("group") or _group_for(path))
    summary = _clean_text(operation.get("summary")) or f"{method} {path}"
    description = _clean_text(operation.get("description"))
    description = _clean_text(override.get("description")) or description
    if not description:
        description = f"调用 {method} {path}。按下方参数、请求格式与鉴权说明发起请求；本说明由 OpenAPI 自动生成。"
    auth = dict(override.get("auth") or _auth_for(method, path))

    indexed_params = [
        (index, _parameter_view(spec, p))
        for index, p in enumerate(operation.get("parameters") or [])
        if isinstance(p, dict) and p.get("name")
    ]
    indexed_params.sort(
        key=lambda item: (
            {"path": 0, "query": 1, "header": 2, "cookie": 3}.get(item[1]["in"], 9),
            item[0],
        )
    )
    params = [item[1] for item in indexed_params]
    # Authorization / x-api-key are described by the auth block.  Keeping them
    # out of the parameter table avoids showing them as "optional" header rows
    # on endpoints where authentication is in fact mandatory.
    params = [
        param
        for param in params
        if not (
            param["in"] == "header"
            and param["name"].lower() in {"authorization", "x-api-key"}
        )
    ]

    content = _requests_content(spec, operation)
    content_types = list(content.keys())
    if override.get("content_types") is not None:
        content_types = list(override["content_types"])

    fields: list[dict[str, Any]] = list(override.get("fields") or [])
    fields_truncated = False
    body_example: Any = None
    if fields:
        body_example = copy.deepcopy(override.get("body_example"))
    elif content_types:
        preferred = (
            "application/json"
            if "application/json" in content_types
            else "multipart/form-data"
            if "multipart/form-data" in content_types
            else content_types[0]
        )
        media = content.get(preferred) or {}
        schema = _resolve_schema(spec, media.get("schema") or {})
        if schema.get("properties"):
            fields, fields_truncated = _field_rows(spec, schema)
        if override.get("body_example") is not None:
            body_example = copy.deepcopy(override["body_example"])
        elif media.get("example") is not None:
            body_example = copy.deepcopy(media["example"])
        elif schema.get("example") is not None:
            body_example = copy.deepcopy(schema["example"])
        elif schema:
            body_example = _schema_example(spec, schema)
    elif override.get("body_example") is not None:
        body_example = copy.deepcopy(override["body_example"])

    request_body: dict[str, Any] | None = None
    if content_types or fields or body_example is not None or override.get("fields"):
        request_body = {
            "required": bool(override.get("body_required", True)),
            "content_types": content_types,
            "fields": fields,
            "fields_truncated": fields_truncated,
            "example": body_example,
        }
        if override.get("body_notes"):
            request_body["notes"] = list(override["body_notes"])

    response_rows: list[dict[str, Any]] = []
    responses = override.get("responses") or operation.get("responses") or {}
    for status in sorted(responses.keys(), key=lambda s: str(s)):
        response = responses[status] if isinstance(responses[status], dict) else {}
        if "$ref" in response:
            ref = str(response.get("$ref") or "")
            if ref.startswith("#/components/responses/"):
                response = spec.get("components", {}).get("responses", {}).get(ref.rsplit("/", 1)[-1], {})
        row: dict[str, Any] = {
            "status": str(status),
            "description": _clean_text(response.get("description")) or "Response",
            "content_types": list((response.get("content") or {}).keys()),
        }
        response_rows.append(row)

    endpoint: dict[str, Any] = {
        "id": f"{method} {path}",
        "method": method,
        "path": path,
        "group": group_key,
        "summary": summary,
        "title": _clean_text(override.get("title")) or summary,
        "description": description,
        "auth": auth,
        "content_types": content_types,
        "parameters": params,
        "request_body": request_body,
        "responses": response_rows,
        "notes": [str(item) for item in (override.get("notes") or [])],
        "curl": _curl_example(
            method,
            path,
            auth,
            params,
            content_types,
            body_example,
            override,
        ),
    }
    return endpoint


def _shell_quote(value: str) -> str:
    return "'" + str(value).replace("'", "'\"'\"'") + "'"


def _curl_example(
    method: str,
    path: str,
    auth: dict[str, str],
    params: list[dict[str, Any]],
    content_types: list[str],
    body_example: Any,
    override: dict[str, Any],
) -> str:
    explicit = override.get("curl")
    if explicit:
        return str(explicit)

    url = "{{BASE_URL}}" + path
    for param in params:
        if param["in"] == "path":
            url = url.replace(
                "{" + param["name"] + "}",
                str(param.get("example") or f"<{param['name']}>"),
            )
    query_pairs: list[tuple[str, Any]] = []
    override_query = override.get("query_example")
    if isinstance(override_query, dict):
        query_pairs = list(override_query.items())
    else:
        for param in params:
            if param["in"] != "query":
                continue
            if param.get("required") or "example" in param:
                query_pairs.append((param["name"], param.get("example", f"<{param['name']}>")))
    if query_pairs:
        from urllib.parse import urlencode

        url += "?" + urlencode([(key, str(value)) for key, value in query_pairs])

    lines = [f'curl -X {method} "{url}"']
    auth_header = str(auth.get("header") or "")
    if auth_header:
        # Multiple alternatives are documented in auth.description; the curl
        # example uses the primary form.
        primary = auth_header.split(" / ")[0].replace("{{API_KEY}}", "{{API_KEY}}")
        lines.append(f'  -H "{primary}"')
    if content_types:
        if "multipart/form-data" in content_types and (override.get("prefer_multipart") or "application/json" not in content_types):
            # curl derives the boundary-bearing multipart Content-Type from -F;
            # a manual header without a boundary would break the request.
            form_fields = override.get("form_example")
            if isinstance(form_fields, dict):
                for key, value in form_fields.items():
                    lines.append(f'  -F "{key}={value}"')
            elif isinstance(body_example, dict):
                for key, value in body_example.items():
                    if isinstance(value, (dict, list)):
                        rendered = json.dumps(value, ensure_ascii=False)
                    else:
                        rendered = str(value)
                    lines.append(f'  -F "{key}={rendered}"')
        elif "application/json" in content_types:
            lines.append('  -H "Content-Type: application/json"')
            if body_example is not None:
                rendered = json.dumps(body_example, ensure_ascii=False, separators=(",", ":"))
                lines.append(f"  -d {_shell_quote(rendered)}")
        else:
            lines.append(f'  -H "Content-Type: {content_types[0]}"')
    return " \\\n".join(lines)


# ---------------------------------------------------------------------------
# Curated metadata for endpoints where OpenAPI alone is not enough: raw-body
# uploads (multipart + JSON), public API usage hints, and auth semantics.
# ---------------------------------------------------------------------------

_IMAGE_EDIT_FIELDS = [
    {"name": "prompt", "type": "string", "required": True, "description": "编辑指令，描述要如何修改参考图。"},
    {"name": "model", "type": "string", "required": False, "default": "gpt-image-2", "description": "图片模型，默认 gpt-image-2。"},
    {"name": "image / images / image[] / images[] / image_url / image_url[]", "type": "文件或 URL", "required": False, "description": "参考图。multipart 上传文件，或传图片 URL / data URL；至少提供一张。"},
    {"name": "mask / mask[]", "type": "文件或 URL", "required": False, "description": "可选蒙版图（与参考图同样支持文件/URL）。"},
    {"name": "n", "type": "integer", "required": False, "default": 1, "description": "生成数量，范围 1–4，默认 1。"},
    {"name": "size", "type": "string", "required": False, "description": "输出尺寸，例如 1024x1024；不传由模型决定。"},
    {"name": "quality", "type": "string", "required": False, "default": "auto", "description": "质量：auto / low / medium / high。"},
    {"name": "response_format", "type": "string", "required": False, "default": "b64_json", "description": "返回格式：b64_json 或 url。"},
    {"name": "output_format", "type": "string", "required": False, "description": "输出格式（如 png / jpeg / webp）。"},
    {"name": "output_compression", "type": "integer", "required": False, "description": "输出压缩率（取决于模型/格式）。"},
    {"name": "stream", "type": "boolean", "required": False, "description": "是否以 SSE 流式返回（multipart 表单传 true/false）。"},
]
_EDIT_TASK_FIELDS = [
    {"name": "client_task_id", "type": "string", "required": True, "description": "客户端任务 ID；用于幂等与任务查询，必填。"},
    *_IMAGE_EDIT_FIELDS,
]

_CURATED: dict[tuple[str, str], dict[str, Any]] = {
    ("GET", "/v1/models"): {
        "title": "模型列表（OpenAI 兼容）",
        "description": "返回当前可用的模型目录，结构与 OpenAI GET /v1/models 兼容。",
        "notes": ["响应为 JSON 对象（object=list，data 为模型数组）；模型目录还可在控制台 GET /api/model-catalog 查看。"],
    },
    ("POST", "/v1/images/generations"): {
        "title": "生成图片",
        "description": "OpenAI Images API 兼容的图片生成接口。JSON 请求，返回图片数据或 URL；模型与参数见请求体字段表。",
        "body_example": {"model": "gpt-image-2", "prompt": "一张极简产品海报", "n": 1, "size": "1024x1024"},
        "notes": ["请求体为 application/json。图片生成通常耗时 20–120 秒，客户端超时建议不低于 180 秒。", "响应为 JSON；具体字段以返回体为准。模型名可通过 GET /v1/models 获取。"],
    },
    ("POST", "/v1/images/edits"): {
        "title": "编辑图片（图生图）",
        "description": "OpenAI Images API 兼容的图片编辑接口，同时支持 multipart/form-data 文件上传与 application/json 图片引用两种请求格式。",
        "content_types": ["multipart/form-data", "application/json"],
        "fields": _IMAGE_EDIT_FIELDS,
        "body_example": {"model": "gpt-image-2", "prompt": "改成赛博朋克夜景", "images": ["https://example.com/input.png"], "n": 1},
        "prefer_multipart": True,
        "form_example": {"model": "gpt-image-2", "prompt": "改成赛博朋克夜景", "image": "@./input.png"},
        "body_notes": ["multipart 可重复 image/images/image[] 等字段上传多张图；JSON 模式用 image/images/image_url 传 URL 或 data URL（至少一张参考图）。"],
        "notes": ["支持 multipart/form-data 与 application/json 两种格式；示例为 multipart 文件上传，JSON 示例见请求体示例。"],
    },
    ("POST", "/v1/chat/completions"): {
        "title": "聊天补全（OpenAI 兼容）",
        "description": "OpenAI Chat Completions 兼容接口，支持文本与图片消息。stream=true 时返回 text/event-stream（SSE）。",
        "body_example": {"model": "gpt-5-mini", "messages": [{"role": "user", "content": "你好"}]},
        "notes": ["请求体为 application/json。stream=true 为 SSE；否则返回 JSON。", "具体可用模型以 GET /v1/models 为准。"],
    },
    ("POST", "/v1/responses"): {
        "title": "Responses API（OpenAI 兼容）",
        "description": "兼容 OpenAI Responses 输入结构，支持文本与工具调用场景；JSON 请求。",
        "body_example": {"model": "gpt-5-mini", "input": "生成一张未来城市图片"},
        "notes": ["请求体为 application/json；stream=true 时返回 SSE。"],
    },
    ("POST", "/v1/messages"): {
        "title": "Messages API（Anthropic 兼容）",
        "description": "Anthropic Messages 兼容入口，使用 JSON 请求；支持 Authorization Bearer 或 x-api-key 鉴权，并兼容可选 anthropic-version 请求头。",
        "body_example": {"model": "gpt-5-mini", "max_tokens": 1024, "messages": [{"role": "user", "content": "你好"}]},
        "notes": ["鉴权：Authorization: Bearer <API Key> 或 x-api-key: <API Key>；可选请求头 anthropic-version。", "stream=true 时返回 SSE（text/event-stream）。"],
    },
    ("POST", "/v1/search"): {
        "title": "联网搜索",
        "description": "本地搜索兼容入口，返回 answer 与 sources。JSON 请求。",
        "body_example": {"prompt": "今天的 OpenAI 新闻"},
    },
    ("GET", "/v1/editable-file-tasks"): {
        "title": "查询可编辑文件任务",
        "description": "按任务 ID 查询 PPT/PSD 可编辑文件任务的生成状态。",
        "query_example": {"ids": "task_1,task_2"},
        "notes": ["ids 支持逗号分隔；不传时按 limit 返回最近任务。成功后的文件可用 GET /files/{file_path} 下载。"],
    },
    ("POST", "/v1/editable-file-tasks"): {
        "title": "创建可编辑文件任务",
        "description": "统一创建 PPT/PSD 文件任务，kind 可填 ppt 或 psd。JSON 请求。",
        "body_example": {"kind": "ppt", "prompt": "做一份产品发布会 PPT"},
        "notes": ["返回任务 ID 后，用 GET /v1/editable-file-tasks?ids=... 查询状态。"],
    },
    ("DELETE", "/v1/editable-file-tasks/{task_id}"): {
        "title": "删除可编辑文件任务",
        "description": "删除一个可编辑文件任务及其产物（需 API Key）。",
    },
    ("POST", "/v1/ppt/generations"): {
        "title": "PPT 生成任务",
        "description": "直接创建 PPT 生成任务，返回任务 ID 后再查询状态。JSON 请求。",
        "body_example": {"prompt": "生成一份市场分析 PPT"},
    },
    ("POST", "/v1/psd/generations"): {
        "title": "PSD 生成任务",
        "description": "直接创建 PSD 生成任务，返回任务 ID 后再查询状态。JSON 请求。",
        "body_example": {"prompt": "生成一张电商海报 PSD"},
    },
    ("GET", "/files/{file_path}"): {
        "title": "下载生成的文件",
        "description": "公开下载 PPT/PSD 任务生成的文件或压缩包，无需认证。",
        "notes": ["file_path 为任务返回的文件相对路径；直接 GET 即可。"],
    },
    ("POST", "/api/image-tasks/edits"): {
        "title": "创建图生图任务（异步队列）",
        "description": "创建图生图图片任务（返回 ImageTaskRow）。同时支持 multipart/form-data 与 application/json；与 /v1/images/edits 不同，client_task_id 必填。",
        "content_types": ["multipart/form-data", "application/json"],
        "fields": _EDIT_TASK_FIELDS,
        "body_example": {"client_task_id": "task-001", "model": "gpt-image-2", "prompt": "改成赛博朋克夜景", "images": ["https://example.com/input.png"], "size": "1024x1024"},
        "prefer_multipart": True,
        "form_example": {"client_task_id": "task-001", "model": "gpt-image-2", "prompt": "改成赛博朋克夜景", "size": "1024x1024", "image": "@./input.png"},
        "body_notes": ["multipart 使用 image/images 等字段上传文件；JSON 使用 images/image_url 等字段。client_task_id 必填。"],
    },
    ("GET", "/api/accounts"): {
        "title": "账号列表（筛选 / 排序 / 分页）",
        "description": "分页查询账号列表，支持关键字、状态、账号组、凭据筛选，以及服务端排序（排序后分页）。",
        "query_example": {"page": 1, "page_size": 50, "sort": "quota_asc"},
        "notes": [
            "sort 取值：default（默认插入顺序）、quota_asc、quota_desc、last_used_desc、last_used_asc、failures_desc、created_desc、created_asc、expires_asc。",
            "credential 取值：all、usable、recoverable、unavailable、rt_missing、rt_invalid、at_expiring。",
            "keyword 默认搜索短字段；search_token=true 才扫描 access_token（较慢）。",
        ],
    },
    ("POST", "/auth/login"): {
        "title": "管理员登录",
        "description": "账号密码模式下提交 JSON 登录；密钥模式下使用 Authorization: Bearer <管理员密钥> 登录。",
        "body_example": {"username": "admin", "password": "<password>"},
        "curl": 'curl -X POST "{{BASE_URL}}/auth/login" \\\n  -H "Content-Type: application/json" \\\n  -d \'{"username":"admin","password":"<password>"}\'',
        "notes": ["账号密码模式返回会话 token；密钥模式不读取 body。当前登录模式可通过 GET /auth/config 查看。"],
    },
    ("GET", "/auth/status"): {
        "title": "登录状态",
        "description": "返回当前登录身份与鉴权配置；未认证时返回匿名视图。",
    },
    ("POST", "/auth/password/reset"): {
        "title": "重置管理员密码",
        "description": "使用管理员密钥或恢复密钥重置管理员密码。JSON 请求。",
        "body_example": {"new_password": "<new-password>"},
        "notes": ["密码至少 8 位。该接口同时适用于忘记管理路径时的恢复流程。"],
    },
    ("GET", "/metrics"): {
        "title": "Prometheus 指标",
        "description": "导出 Prometheus 文本格式指标（需管理员认证）。",
    },
    ("GET", "/api/api-docs"): {
        "title": "API 文档数据源",
        "description": "返回本页使用的规范化 OpenAPI 文档数据（_admin 鉴权）；缓存于当前 app 实例。",
    },
}

_EXTRA_ENDPOINTS: tuple[dict[str, Any], ...] = (
    {
        "method": "GET",
        "path": "/images/{image_path}",
        "group": "images",
        "title": "读取本地图库图片",
        "summary": "Read Local Gallery Image",
        "description": "读取本地图库中的原图文件（无需认证；由后台页面与公开图片 URL 使用）。",
        "parameters": [
            {"name": "image_path", "in": "path", "required": True, "type": "string", "description": "图片相对路径，例如 2026/12/18/xxx.png。"},
        ],
        "responses": [{"status": "200", "description": "图片文件流", "content_types": ["image/png", "image/jpeg", "image/webp"]}],
    },
    {
        "method": "GET",
        "path": "/image-thumbnails/{image_path}",
        "group": "images",
        "title": "读取图库缩略图",
        "summary": "Read Gallery Thumbnail",
        "description": "读取图库缩略图文件（无需认证；由后台页面使用）。",
        "parameters": [
            {"name": "image_path", "in": "path", "required": True, "type": "string", "description": "缩略图相对路径。"},
        ],
        "responses": [{"status": "200", "description": "缩略图文件流", "content_types": ["image/png", "image/webp"]}],
    },
)


def _build_extra_endpoint(entry: dict[str, Any]) -> dict[str, Any]:
    method = str(entry["method"])
    path = str(entry["path"])
    auth = dict(entry.get("auth") or _PUBLIC_AUTH)
    params = list(entry.get("parameters") or [])
    body_example = entry.get("body_example")
    content_types = list(entry.get("content_types") or [])
    fields = list(entry.get("fields") or [])
    request_body = None
    if content_types or fields:
        request_body = {
            "required": bool(entry.get("body_required", True)),
            "content_types": content_types,
            "fields": fields,
            "fields_truncated": False,
            "example": body_example,
        }
    return {
        "id": f"{method} {path}",
        "method": method,
        "path": path,
        "group": str(entry.get("group") or _group_for(path)),
        "summary": str(entry.get("summary") or f"{method} {path}"),
        "title": str(entry.get("title") or f"{method} {path}"),
        "description": str(entry.get("description") or ""),
        "auth": auth,
        "content_types": content_types,
        "parameters": params,
        "request_body": request_body,
        "responses": list(entry.get("responses") or []),
        "notes": [str(item) for item in (entry.get("notes") or [])],
        "curl": _curl_example(method, path, auth, params, content_types, body_example, entry),
    }


def build_api_reference(spec: dict[str, Any], version: str) -> dict[str, Any]:
    """Normalise an OpenAPI document into the admin API-reference payload."""
    endpoints: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    openapi_order: list[tuple[int, str, str]] = []
    for path, methods in (spec.get("paths") or {}).items():
        if not isinstance(methods, dict):
            continue
        for method, operation in methods.items():
            if method not in _HTTP_METHODS or not isinstance(operation, dict):
                continue
            upper = method.upper()
            if (upper, path) in seen:
                continue
            seen.add((upper, path))
            openapi_order.append((len(openapi_order), upper, path))
            endpoints.append(
                _build_endpoint(
                    spec,
                    upper,
                    path,
                    operation,
                    _CURATED.get((upper, path), {}),
                )
            )
    for entry in _EXTRA_ENDPOINTS:
        key = (str(entry["method"]), str(entry["path"]))
        if key in seen:
            continue
        seen.add(key)
        endpoints.append(_build_extra_endpoint(entry))

    group_index = {group["key"]: index for index, group in enumerate(_GROUPS)}
    order_index = {}
    for idx, upper, path in openapi_order:
        order_index[(upper, path)] = idx
    endpoints.sort(
        key=lambda item: (
            group_index.get(item["group"], len(_GROUPS)),
            order_index.get((item["method"], item["path"]), 10_000),
            _METHOD_SORT.get(item["method"], 9),
            item["path"],
        )
    )
    counts = {group["key"]: 0 for group in _GROUPS}
    method_counts: dict[str, int] = {}
    content_counts: dict[str, int] = {}
    for endpoint in endpoints:
        counts[endpoint["group"]] = counts.get(endpoint["group"], 0) + 1
        method_counts[endpoint["method"]] = method_counts.get(endpoint["method"], 0) + 1
        for content_type in endpoint["content_types"]:
            content_counts[content_type] = content_counts.get(content_type, 0) + 1
    groups = [
        {**group, "count": counts.get(group["key"], 0)}
        for group in _GROUPS
        if counts.get(group["key"], 0) > 0
    ]
    return {
        "version": version,
        "generated_at": int(time.time()),
        "total": len(endpoints),
        "groups": groups,
        "methods": method_counts,
        "content_types": content_counts,
        "endpoints": endpoints,
    }


def create_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/api-docs")
    def get_api_docs(
        request: Request,
        authorization: str | None = Header(default=None),
    ):
        """API 文档数据：由当前 app 的 OpenAPI 生成，管理员鉴权。"""
        require_admin(authorization)
        app = request.app
        version = str(getattr(app, "version", "") or "")
        cached = getattr(app.state, "_api_reference_cache", None)
        if cached is not None and cached.get("version") == version:
            return cached
        payload = build_api_reference(app.openapi(), version)
        app.state._api_reference_cache = payload
        return payload

    return router
