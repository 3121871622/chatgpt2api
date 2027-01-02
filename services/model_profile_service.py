"""Editable model catalog presentation data (1.9.93).

Built-in model descriptions from ``model_detail_service`` remain fallbacks;
admins can override any field, including display name, tags, endpoints,
automatic kind and the API request example shown in the user model plaza.
"""
from __future__ import annotations

import json
from typing import Any, Iterable

from sqlalchemy import func, select

from services import user_portal_service as portal
from services.model_detail_service import model_detail
from services.storage.user_center_models import (
    ModelCapabilitiesModel,
    ModelProfileModel,
    ModelProfileParametersModel,
)
from utils.timezone import beijing_now_str

KINDS = {"chat", "image", "video", "embedding", "audio", "other"}
TEXT_FIELDS = (
    "display_name", "vendor", "description", "context_length", "kind",
    "request_example", "request_example_endpoint",
)

CAPABILITY_FIELDS = (
    "size_options",
    "max_n",
    "supports_mask",
    "supports_stream",
    "output_formats",
)

# Candidate names are queried in bounded IN lists so large model catalogues
# never exceed a backend's bind-parameter limit.
_CAPABILITY_LOOKUP_CHUNK = 500


class ModelProfileError(ValueError):
    pass


def default_model_capabilities() -> dict[str, Any]:
    """Default structured capabilities returned when a model has no override row."""
    return {
        "size_options": [
            {"value": "", "label": "自动"},
            {"value": "1024x1024", "label": "1024 × 1024"},
            {"value": "1024x1536", "label": "1024 × 1536"},
            {"value": "1536x1024", "label": "1536 × 1024"},
        ],
        "max_n": 4,
        "supports_mask": True,
        "supports_stream": False,
        "output_formats": ["png"],
    }


def capability_candidates(model: object) -> tuple[str, ...]:
    """Model names whose capability override rows apply to *model*.

    Mirrors the image-routing aliases used by the mask gates: the requested
    spelling, the plan-prefixed codex base model (``plus-codex-gpt-image-2`` ->
    ``codex-gpt-image-2``) and ``auto`` -> ``gpt-image-2``.  Callers match the
    candidates against override rows case-insensitively; the first candidate
    with rows supplies the non-mask fields and any explicit
    ``supports_mask=False`` on any candidate wins.
    """
    from utils.helper import split_image_model

    raw = str(model or "").strip()
    if not raw:
        return ()
    candidates: list[str] = [raw]
    seen = {raw.casefold()}
    _, base_model = split_image_model(raw)
    if base_model and base_model.casefold() not in seen:
        candidates.append(base_model)
        seen.add(base_model.casefold())
    if raw.casefold() == "auto" and "gpt-image-2" not in seen:
        candidates.append("gpt-image-2")
    return tuple(candidates)


def _capability_int(value: object, *, label: str, low: int, high: int) -> int:
    if isinstance(value, bool):
        raise ModelProfileError(f"{label} 必须是 {low}–{high} 的整数")
    if isinstance(value, int):
        number = value
    elif isinstance(value, str) and value.strip().lstrip("+-").isdigit():
        number = int(value.strip())
    else:
        raise ModelProfileError(f"{label} 必须是 {low}–{high} 的整数")
    if number < low or number > high:
        raise ModelProfileError(f"{label} 必须在 {low} 到 {high} 之间")
    return number


def normalize_model_capabilities(
    value: object,
    current: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate a (possibly partial) capabilities payload and merge it on *current*.

    Unknown keys are rejected rather than silently dropped so a misspelled
    capability cannot appear saved but have no effect.
    """
    if not isinstance(value, dict):
        raise ModelProfileError("capabilities 必须是对象")
    unknown = sorted(key for key in value if key not in CAPABILITY_FIELDS)
    if unknown:
        raise ModelProfileError("capabilities 包含不支持的字段：" + ", ".join(str(key) for key in unknown))

    base = default_model_capabilities()
    if isinstance(current, dict):
        for key in CAPABILITY_FIELDS:
            if key in current:
                base[key] = current[key]
    # Deep copy: callers must not mutate a previous detail/default list.
    result = json.loads(json.dumps(base, ensure_ascii=False))

    if "size_options" in value:
        raw = value["size_options"]
        if not isinstance(raw, list):
            raise ModelProfileError("capabilities.size_options 必须是数组")
        if len(raw) > 12:
            raise ModelProfileError("capabilities.size_options 最多 12 项")
        options: list[dict[str, str]] = []
        for index, item in enumerate(raw, 1):
            if not isinstance(item, dict) or set(item) != {"value", "label"}:
                raise ModelProfileError(f"capabilities.size_options 第 {index} 项必须是 {{value, label}}")
            option_value = item.get("value")
            option_label = item.get("label")
            if not isinstance(option_value, str) or not isinstance(option_label, str):
                raise ModelProfileError(f"capabilities.size_options 第 {index} 项的 value/label 必须是字符串")
            option_value = option_value.strip()
            option_label = option_label.strip()
            if len(option_value) > 60 or len(option_label) > 60:
                raise ModelProfileError(f"capabilities.size_options 第 {index} 项的 value/label 不能超过 60 个字符")
            options.append({"value": option_value, "label": option_label})
        result["size_options"] = options

    if "max_n" in value:
        result["max_n"] = _capability_int(value["max_n"], label="capabilities.max_n", low=1, high=8)

    for key in ("supports_mask", "supports_stream"):
        if key in value:
            if not isinstance(value[key], bool):
                raise ModelProfileError(f"capabilities.{key} 必须是布尔值")
            result[key] = value[key]

    if "output_formats" in value:
        raw = value["output_formats"]
        if not isinstance(raw, list):
            raise ModelProfileError("capabilities.output_formats 必须是数组")
        if len(raw) > 8:
            raise ModelProfileError("capabilities.output_formats 最多 8 项")
        formats: list[str] = []
        for index, item in enumerate(raw, 1):
            if not isinstance(item, str):
                raise ModelProfileError(f"capabilities.output_formats 第 {index} 项必须是字符串")
            text = item.strip()
            if len(text) > 32:
                raise ModelProfileError(f"capabilities.output_formats 第 {index} 项不能超过 32 个字符")
            formats.append(text)
        result["output_formats"] = formats

    return result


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

    @staticmethod
    def _capabilities_from_row(row: ModelCapabilitiesModel) -> dict[str, Any]:
        defaults = default_model_capabilities()

        def _list_json(raw: object, fallback: list[Any]) -> list[Any]:
            try:
                parsed = json.loads(str(raw or "[]"))
            except (TypeError, ValueError):
                return fallback
            return parsed if isinstance(parsed, list) else fallback

        return {
            "size_options": _list_json(row.size_options_json, defaults["size_options"]),
            "max_n": int(row.max_n) if row.max_n is not None else defaults["max_n"],
            "supports_mask": bool(row.supports_mask),
            "supports_stream": bool(row.supports_stream),
            "output_formats": _list_json(row.output_formats_json, defaults["output_formats"]),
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
            "capabilities": default_model_capabilities(),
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
            capabilities_row = db.get(ModelCapabilitiesModel, key)
            if capabilities_row is not None:
                detail["capabilities"] = self._capabilities_from_row(capabilities_row)
        if not detail["request_example"]:
            detail["request_example"] = _default_request_example(key, detail)
        if not detail["request_example_endpoint"]:
            detail["request_example_endpoint"] = _default_request_endpoint(detail)
        if not detail["request_parameters"]:
            detail["request_parameters"] = _default_request_parameters(detail)
        return detail

    @classmethod
    def effective_capabilities_from_rows(
        cls,
        model: object,
        rows_by_folded: dict[str, list[ModelCapabilitiesModel]],
    ) -> dict[str, Any]:
        """Resolve effective capabilities for *model* from preloaded rows.

        Alias candidates come from :func:`capability_candidates`.  The most
        specific candidate with override rows supplies the non-mask fields;
        an explicit ``supports_mask=False`` on any candidate (or on any
        case-variant duplicate row) wins, so a plan-prefixed alias, ``auto`` or
        a differently-cased spelling can never present mask support that the
        mask gates would reject.  Missing metadata keeps the permissive default.
        """
        chosen: dict[str, Any] | None = None
        explicit_false = False
        for candidate in capability_candidates(model):
            matches = rows_by_folded.get(candidate.casefold()) or []
            if not matches:
                continue
            if chosen is None:
                chosen = cls._capabilities_from_row(matches[0])
            if any(not bool(row.supports_mask) for row in matches):
                explicit_false = True
        if chosen is None:
            return default_model_capabilities()
        if explicit_false:
            chosen["supports_mask"] = False
        return chosen

    def get_capabilities_map(self, models: Iterable[object]) -> dict[str, dict[str, Any]]:
        """Effective capabilities for each model name with targeted row reads.

        Keys are the caller's stripped model names.  Only override rows whose
        casefolded name matches one of the requested models' candidates (raw
        spelling, plan-prefixed codex base model, ``auto`` -> gpt-image-2) are
        fetched through ``lower(trim(model)) IN (...)`` instead of reading the
        whole override table into Python.  Rows are read fresh on every call
        (no cache), so an admin's capability change applies immediately.
        """
        keys = [str(model or "").strip() for model in models]
        if not any(keys):
            return {key: default_model_capabilities() for key in keys}
        folded_candidates = sorted(
            {
                candidate.casefold()
                for key in keys
                for candidate in capability_candidates(key)
            }
        )
        if not folded_candidates:
            return {key: default_model_capabilities() for key in keys}
        rows_by_folded: dict[str, list[ModelCapabilitiesModel]] = {}
        with portal.user_portal_service.Session() as db:
            for start in range(0, len(folded_candidates), _CAPABILITY_LOOKUP_CHUNK):
                chunk = folded_candidates[start:start + _CAPABILITY_LOOKUP_CHUNK]
                rows = db.execute(
                    select(ModelCapabilitiesModel).where(
                        func.lower(func.trim(ModelCapabilitiesModel.model)).in_(chunk)
                    )
                ).scalars().all()
                for row in rows:
                    folded = str(row.model or "").strip().casefold()
                    if folded:
                        rows_by_folded.setdefault(folded, []).append(row)
        return {
            key: self.effective_capabilities_from_rows(key, rows_by_folded)
            for key in keys
        }

    def get_capabilities_case_insensitive(self, model: object) -> dict[str, Any]:
        """Resolve effective capability metadata for a model name.

        Image routes normalise model names case-insensitively before dispatch
        (``split_image_model`` / ``_image_model_slug``), so an override stored
        under the canonical spelling must also apply to a request that uses a
        different case.  The exact primary-key lookup in ``get_detail`` alone
        would miss that row and silently fall back to the permissive default.
        The lookup also follows the canonical image-model aliases
        (``auto`` -> gpt-image-2, plan-prefixed codex models -> their base
        model) so the catalog and the mask gates share one candidate set.

        Returns default capabilities when no candidate has a row.  If several
        matching rows differ only by case, any explicit ``supports_mask=False``
        wins so a duplicate spelling can never make a masked edit allowed.
        """
        key = str(model or "").strip()
        if not key:
            return default_model_capabilities()
        resolved = self.get_capabilities_map([key]).get(key)
        return resolved if isinstance(resolved, dict) else default_model_capabilities()

    def list_overrides(self) -> list[dict[str, Any]]:
        with portal.user_portal_service.Session() as db:
            rows = db.execute(select(ModelProfileModel)).scalars().all()
            capability_rows = {
                str(row.model): row
                for row in db.execute(select(ModelCapabilitiesModel)).scalars().all()
            }
            items: list[dict[str, Any]] = []
            for row in rows:
                item = self._row_dict(row)
                capability_row = capability_rows.get(str(row.model))
                item["capabilities"] = (
                    self._capabilities_from_row(capability_row)
                    if capability_row is not None
                    else default_model_capabilities()
                )
                items.append(item)
            return items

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
        capabilities_to_save: dict[str, Any] | None = None
        if "capabilities" in payload and payload.get("capabilities") is not None:
            capabilities_to_save = normalize_model_capabilities(
                payload.get("capabilities"), current.get("capabilities")
            )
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
            if capabilities_to_save is not None:
                capabilities_row = db.get(ModelCapabilitiesModel, key)
                if capabilities_row is None:
                    capabilities_row = ModelCapabilitiesModel(model=key)
                    db.add(capabilities_row)
                capabilities_row.size_options_json = json.dumps(
                    capabilities_to_save["size_options"], ensure_ascii=False
                )
                capabilities_row.max_n = int(capabilities_to_save["max_n"])
                capabilities_row.supports_mask = bool(capabilities_to_save["supports_mask"])
                capabilities_row.supports_stream = bool(capabilities_to_save["supports_stream"])
                capabilities_row.output_formats_json = json.dumps(
                    capabilities_to_save["output_formats"], ensure_ascii=False
                )
                capabilities_row.updated_at = now
            db.commit()
        return self.get_detail(key)

    def delete_profile(self, model: object) -> dict[str, Any]:
        key = str(model or "").strip()
        with portal.user_portal_service.Session() as db:
            row = db.get(ModelProfileModel, key)
            params_row = db.get(ModelProfileParametersModel, key)
            capabilities_row = db.get(ModelCapabilitiesModel, key)
            if row is None and params_row is None and capabilities_row is None:
                raise ModelProfileError("模型资料不存在")
            if row is not None:
                db.delete(row)
            if params_row is not None:
                db.delete(params_row)
            if capabilities_row is not None:
                db.delete(capabilities_row)
            db.commit()
        return {"deleted": True, "model": key}


model_profile_service = ModelProfileService()
