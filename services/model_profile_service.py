"""Editable model catalog presentation data (1.9.93).

Built-in model descriptions from ``model_detail_service`` remain fallbacks;
admins can override any field, including display name, tags, endpoints,
automatic kind and the API request example shown in the user model plaza.
"""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select

from services import user_portal_service as portal
from services.model_detail_service import model_detail
from services.storage.user_center_models import (
    ModelProfileModel,
    ModelProfileParametersModel,
)
from utils.timezone import beijing_now_str

KINDS = {"chat", "image", "video", "embedding", "audio", "other"}
TEXT_FIELDS = (
    "display_name", "vendor", "description", "context_length", "kind",
    "request_example", "request_example_endpoint",
)


class ModelProfileError(ValueError):
    pass


def _list(value: object, *, max_items: int = 50) -> list[str]:
    if isinstance(value, str):
        raw: list[object] = value.replace("\n", ",").split(",")
    elif isinstance(value, (list, tuple, set)):
        raw = list(value)
    else:
        raw = []
    out: list[str] = []
    for item in raw:
        text = str(item or "").strip()
        if text and text not in out:
            out.append(text[:200])
    return out[:max_items]


def _json_list(value: object) -> list[str]:
    try:
        raw = json.loads(str(value or "[]"))
    except (TypeError, ValueError):
        return []
    return _list(raw)


def _site_origin() -> str:
    try:
        from services.config import config

        return (config.base_url or "https://free.317ak.cc").rstrip("/")
    except Exception:
        return "https://free.317ak.cc"


def _default_request_parameters(detail: dict[str, Any]) -> str:
    kind = str(detail.get("kind") or "chat")
    if kind == "image":
        return "\n".join([
            "- model：模型名称（必填），例如 " + str(detail.get("model") or ""),
            "- prompt：绘图提示词（必填）",
            "- n：生成图片数量，默认 1",
            "- size：图片尺寸，例如 1024x1024、1536x1024",
            "- response_format：url 或 b64_json（可选）",
        ])
    if kind == "video":
        return "\n".join([
            "- model：模型名称（必填）",
            "- prompt：视频提示词（必填）",
            "- duration：视频时长（秒，可选）",
            "- aspect_ratio：画幅比例，例如 16:9、9:16（可选）",
        ])
    if kind == "embedding":
        return "\n".join([
            "- model：模型名称（必填）",
            "- input：需要向量化的文本或文本数组（必填）",
            "- dimensions：输出向量维度（可选）",
        ])
    if kind == "audio":
        return "\n".join([
            "- model：模型名称（必填）",
            "- input：输入文本（必填）",
            "- voice：音色名称（可选）",
        ])
    return "\n".join([
        "- model：模型名称（必填），例如 " + str(detail.get("model") or ""),
        "- messages：对话消息数组（必填），如 [{\"role\":\"user\",\"content\":\"你好\"}]",
        "- stream：是否流式返回（可选，true / false）",
        "- temperature：采样温度，0–2（可选）",
        "- max_tokens：最大输出 token 数（可选）",
    ])


def _default_request_example(model: str, detail: dict[str, Any]) -> str:
    origin = _site_origin()
    kind = str(detail.get("kind") or "chat")
    if kind == "image":
        endpoint = "/v1/images/generations"
        body = (
            "{\n"
            f"    \"model\": \"{model}\",\n"
            "    \"prompt\": \"一只在阳光下打盹的橘猫，电影感光影\",\n"
            "    \"n\": 1,\n"
            "    \"size\": \"1024x1024\"\n"
            "  }"
        )
    elif kind == "video":
        endpoint = "/v1/video/generations"
        body = (
            "{\n"
            f"    \"model\": \"{model}\",\n"
            "    \"prompt\": \"雨夜霓虹下的未来城市，镜头缓慢推进\",\n"
            "    \"duration\": 5,\n"
            "    \"aspect_ratio\": \"16:9\"\n"
            "  }"
        )
    elif kind == "embedding":
        endpoint = "/v1/embeddings"
        body = (
            "{\n"
            f"    \"model\": \"{model}\",\n"
            "    \"input\": \"需要向量化的文本\"\n"
            "  }"
        )
    elif kind == "audio":
        endpoint = "/v1/audio/speech"
        body = (
            "{\n"
            f"    \"model\": \"{model}\",\n"
            "    \"input\": \"你好，欢迎使用语音合成。\",\n"
            "    \"voice\": \"alloy\"\n"
            "  }"
        )
    else:
        endpoint = "/v1/chat/completions"
        body = (
            "{\n"
            f"    \"model\": \"{model}\",\n"
            "    \"messages\": [{\"role\": \"user\", \"content\": \"你好，介绍一下你自己\"}],\n"
            "    \"stream\": false\n"
            "  }"
        )
    return (
        f"curl {origin}{endpoint} \\\n"
        "  -H \"Authorization: Bearer sk-...\" \\\n"
        "  -H \"Content-Type: application/json\" \\\n"
        f"  -d '{body}'"
    )


def _default_request_endpoint(detail: dict[str, Any]) -> str:
    kind = str(detail.get("kind") or "chat")
    return {
        "image": "/v1/images/generations",
        "video": "/v1/video/generations",
        "embedding": "/v1/embeddings",
        "audio": "/v1/audio/speech",
    }.get(kind, "/v1/chat/completions")


class ModelProfileService:
    @staticmethod
    def _row_dict(row: ModelProfileModel, *, has_profile: bool = True) -> dict[str, Any]:
        return {
            "model": str(row.model or ""),
            "display_name": str(row.display_name or ""),
            "vendor": str(row.vendor or ""),
            "description": str(row.description or ""),
            "tags": _json_list(row.tags_json),
            "endpoint_types": _json_list(row.endpoint_types_json),
            "context_length": str(row.context_length or ""),
            "kind": str(row.kind or "chat"),
            "request_example": str(row.request_example or ""),
            "request_example_endpoint": str(row.request_example_endpoint or ""),
            "sort_order": int(row.sort_order or 0),
            "has_profile": bool(has_profile),
            "updated_at": str(row.updated_at or ""),
        }

    def get_detail(self, model: object) -> dict[str, Any]:
        """Static defaults merged with an admin override row, if present."""
        key = str(model or "").strip()
        base = model_detail(key)
        detail: dict[str, Any] = {
            "model": key,
            **base,
            "request_example": "",
            "request_example_endpoint": "",
            "request_parameters": "",
            "sort_order": 0,
            "has_profile": False,
            "updated_at": "",
        }
        if not key:
            return detail
        with portal.user_portal_service.Session() as db:
            row = db.get(ModelProfileModel, key)
            if row is not None:
                detail.update(self._row_dict(row))
                for text in TEXT_FIELDS:
                    value = getattr(row, text, "")
                    detail[text] = str(value or "")
                detail["tags"] = _json_list(row.tags_json)
                detail["endpoint_types"] = _json_list(row.endpoint_types_json)
                detail["sort_order"] = int(row.sort_order or 0)
                detail["has_profile"] = True
            params_row = db.get(ModelProfileParametersModel, key)
            if params_row is not None:
                detail["request_parameters"] = str(params_row.parameters_text or "")
        if not detail["request_example"]:
            detail["request_example"] = _default_request_example(key, detail)
        if not detail["request_example_endpoint"]:
            detail["request_example_endpoint"] = _default_request_endpoint(detail)
        if not detail["request_parameters"]:
            detail["request_parameters"] = _default_request_parameters(detail)
        return detail

    def list_overrides(self) -> list[dict[str, Any]]:
        with portal.user_portal_service.Session() as db:
            rows = db.execute(select(ModelProfileModel)).scalars().all()
            return [self._row_dict(row) for row in rows]

    def save_profile(self, model: object, payload: dict[str, Any]) -> dict[str, Any]:
        key = str(model or "").strip()
        if not key or len(key) > 200:
            raise ModelProfileError("模型名称不能为空且不能超过 200 个字符")
        if not isinstance(payload, dict):
            raise ModelProfileError("模型资料格式无效")
        current = self.get_detail(key)
        detail = {
            "display_name": str(payload.get("display_name", current.get("display_name", "")) or "").strip()[:200],
            "vendor": str(payload.get("vendor", current.get("vendor", "")) or "").strip()[:120],
            "description": str(payload.get("description", current.get("description", "")) or "").strip()[:10000],
            "tags": _list(payload.get("tags", current.get("tags", []))),
            "endpoint_types": _list(payload.get("endpoint_types", current.get("endpoint_types", []))),
            "context_length": str(payload.get("context_length", current.get("context_length", "")) or "").strip()[:120],
            "kind": str(payload.get("kind", current.get("kind", "chat")) or "chat").strip().lower()[:32],
            "request_example": str(payload.get("request_example", current.get("request_example", "")) or "").strip()[:30000],
            "request_example_endpoint": str(payload.get("request_example_endpoint", current.get("request_example_endpoint", "")) or "").strip()[:120],
            "request_parameters": str(payload.get("request_parameters", current.get("request_parameters", "")) or "").strip()[:12000],
        }
        if not detail["display_name"]:
            detail["display_name"] = key
        if detail["kind"] not in KINDS:
            raise ModelProfileError("模型类型只能是 chat/image/video/embedding/audio/other")
        try:
            sort_order = int(payload.get("sort_order", current.get("sort_order", 0)) or 0)
        except (TypeError, ValueError):
            raise ModelProfileError("排序必须是整数") from None
        detail["sort_order"] = max(-100000, min(100000, sort_order))
        now = beijing_now_str()
        with portal.user_portal_service.Session() as db:
            row = db.get(ModelProfileModel, key)
            if row is None:
                row = ModelProfileModel(model=key, created_at=now)
                db.add(row)
            for field in TEXT_FIELDS:
                setattr(row, field, detail[field])
            row.tags_json = json.dumps(detail["tags"], ensure_ascii=False)
            row.endpoint_types_json = json.dumps(detail["endpoint_types"], ensure_ascii=False)
            row.sort_order = detail["sort_order"]
            row.updated_at = now
            params_row = db.get(ModelProfileParametersModel, key)
            if params_row is None:
                params_row = ModelProfileParametersModel(model=key)
                db.add(params_row)
            params_row.parameters_text = detail["request_parameters"]
            params_row.updated_at = now
            db.commit()
        return self.get_detail(key)

    def delete_profile(self, model: object) -> dict[str, Any]:
        key = str(model or "").strip()
        with portal.user_portal_service.Session() as db:
            row = db.get(ModelProfileModel, key)
            params_row = db.get(ModelProfileParametersModel, key)
            if row is None and params_row is None:
                raise ModelProfileError("模型资料不存在")
            if row is not None:
                db.delete(row)
            if params_row is not None:
                db.delete(params_row)
            db.commit()
        return {"deleted": True, "model": key}


model_profile_service = ModelProfileService()
