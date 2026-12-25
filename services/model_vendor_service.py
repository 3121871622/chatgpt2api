"""Admin-managed model vendor metadata and local brand icons (1.9.100).

Vendor assignment stays on the existing ``ModelProfileModel.vendor`` string.
This service stores display metadata for those names (local icon key, brand
colour, ordering) and seeds a broad set of common AI providers so an admin can
assign models to them from the model profile editor.  The user plaza only
renders vendor choices derived from current models, so providers with no
models never appear to users.
"""
from __future__ import annotations

import re
import threading
from typing import Any
from uuid import uuid4

from sqlalchemy import select

from services.storage.user_center_models import ModelProfileModel, ModelVendorModel
from services.user_billing_service import user_billing_service
from utils.timezone import beijing_now_str


class ModelVendorError(ValueError):
    pass


# Icon keys correspond one-to-one with the local SVG files in
# web-vue/src/user/assets/provider-icons/.  New custom vendors can leave the
# icon blank and get a deterministic local monogram fallback.
DEFAULT_VENDORS: list[dict[str, Any]] = [
    {"name": "OpenAI", "slug": "openai", "icon": "openai", "color": "#10a37f", "sort_order": 10, "description": "OpenAI / ChatGPT 系列模型"},
    {"name": "Anthropic", "slug": "anthropic", "icon": "anthropic", "color": "#d97757", "sort_order": 20, "description": "Claude 系列模型"},
    {"name": "Google", "slug": "google", "icon": "google", "color": "#4285f4", "sort_order": 30, "description": "Google Gemini / Imagen 系列模型"},
    {"name": "DeepSeek", "slug": "deepseek", "icon": "deepseek", "color": "#4d6bfe", "sort_order": 40, "description": "DeepSeek 系列模型"},
    {"name": "DeepSeek Harness", "slug": "deepseek-harness", "icon": "deepseek", "color": "#4d6bfe", "sort_order": 41, "description": "DeepSeek Harness 路由与模型"},
    {"name": "xAI", "slug": "xai", "icon": "xai", "color": "#111827", "sort_order": 50, "description": "Grok 系列模型"},
    {"name": "Meta", "slug": "meta", "icon": "meta", "color": "#0866ff", "sort_order": 60, "description": "Llama 系列模型"},
    {"name": "Mistral AI", "slug": "mistral", "icon": "mistral", "color": "#f97316", "sort_order": 70, "description": "Mistral / Codestral 系列模型"},
    {"name": "通义千问", "slug": "qwen", "icon": "qwen", "color": "#623ae7", "sort_order": 80, "description": "阿里通义千问 Qwen 系列模型"},
    {"name": "阿里云", "slug": "alibaba", "icon": "alibaba", "color": "#ff6a00", "sort_order": 81, "description": "阿里云百炼与 DashScope 模型服务"},
    {"name": "Moonshot AI", "slug": "moonshot", "icon": "moonshot", "color": "#111827", "sort_order": 90, "description": "月之暗面 Kimi 系列模型"},
    {"name": "Kimi", "slug": "kimi", "icon": "kimi", "color": "#5b46d6", "sort_order": 91, "description": "Kimi 智能助手与模型"},
    {"name": "MiniMax", "slug": "minimax", "icon": "minimax", "color": "#e73562", "sort_order": 100, "description": "MiniMax 海螺系列模型"},
    {"name": "百度", "slug": "baidu", "icon": "baidu", "color": "#2932e1", "sort_order": 110, "description": "文心一言 / ERNIE 系列模型"},
    {"name": "字节跳动", "slug": "bytedance", "icon": "bytedance", "color": "#325ab4", "sort_order": 120, "description": "豆包 / 火山引擎系列模型"},
    {"name": "Coze", "slug": "coze", "icon": "coze", "color": "#4f46e5", "sort_order": 121, "description": "扣子 Coze 智能体与模型"},
    {"name": "腾讯混元", "slug": "tencent", "icon": "tencent", "color": "#0052d9", "sort_order": 130, "description": "腾讯混元系列模型"},
    {"name": "智谱 AI", "slug": "zhipu", "icon": "", "color": "#3859ff", "sort_order": 140, "description": "智谱 GLM 系列模型"},
    {"name": "阶跃星辰", "slug": "stepfun", "icon": "", "color": "#111827", "sort_order": 150, "description": "阶跃星辰 Step 系列模型"},
    {"name": "讯飞星火", "slug": "iflytek", "icon": "", "color": "#1677ff", "sort_order": 160, "description": "科大讯飞星火系列模型"},
    {"name": "百川智能", "slug": "baichuan", "icon": "", "color": "#ff6b00", "sort_order": 170, "description": "百川大模型系列"},
    {"name": "零一万物", "slug": "01ai", "icon": "", "color": "#0f766e", "sort_order": 180, "description": "Yi 系列模型"},
    {"name": "硅基流动", "slug": "siliconflow", "icon": "", "color": "#3b82f6", "sort_order": 190, "description": "SiliconFlow 模型聚合与推理平台"},
    {"name": "Cohere", "slug": "cohere", "icon": "cohere", "color": "#39594d", "sort_order": 200, "description": "Command / Embed 系列模型"},
    {"name": "Perplexity", "slug": "perplexity", "icon": "perplexity", "color": "#20808d", "sort_order": 210, "description": "Perplexity 搜索与 Sonar 模型"},
    {"name": "Groq", "slug": "groq", "icon": "groq", "color": "#f55036", "sort_order": 220, "description": "Groq 高速推理模型服务"},
    {"name": "Together AI", "slug": "together", "icon": "together", "color": "#5b5bd6", "sort_order": 230, "description": "Together AI 开源模型服务"},
    {"name": "Fireworks AI", "slug": "fireworks", "icon": "fireworks", "color": "#f97316", "sort_order": 240, "description": "Fireworks AI 推理服务"},
    {"name": "OpenRouter", "slug": "openrouter", "icon": "openrouter", "color": "#7624f4", "sort_order": 250, "description": "OpenRouter 聚合 API"},
    {"name": "Azure OpenAI", "slug": "azure", "icon": "azure", "color": "#0078d4", "sort_order": 260, "description": "Microsoft Azure OpenAI 服务"},
    {"name": "AWS Bedrock", "slug": "aws", "icon": "aws", "color": "#ff9900", "sort_order": 270, "description": "Amazon Bedrock 模型服务"},
    {"name": "NVIDIA", "slug": "nvidia", "icon": "nvidia", "color": "#76b900", "sort_order": 280, "description": "NVIDIA NIM 与 NGC 模型"},
    {"name": "Microsoft", "slug": "microsoft", "icon": "microsoft", "color": "#00a4ef", "sort_order": 290, "description": "Microsoft 系列模型与服务"},
    {"name": "Stability AI", "slug": "stability", "icon": "stability", "color": "#7c3aed", "sort_order": 300, "description": "Stable Diffusion / Stable Image 模型"},
    {"name": "Midjourney", "slug": "midjourney", "icon": "midjourney", "color": "#111827", "sort_order": 310, "description": "Midjourney 图像生成模型"},
    {"name": "Hugging Face", "slug": "huggingface", "icon": "huggingface", "color": "#ffd21e", "sort_order": 320, "description": "Hugging Face 模型与推理端点"},
    {"name": "Ollama", "slug": "ollama", "icon": "ollama", "color": "#111827", "sort_order": 330, "description": "Ollama 本地模型运行服务"},
    {"name": "DeepInfra", "slug": "deepinfra", "icon": "deepinfra", "color": "#5a67d8", "sort_order": 340, "description": "DeepInfra 模型推理服务"},
    {"name": "Cloudflare Workers AI", "slug": "cloudflare", "icon": "cloudflare", "color": "#f38020", "sort_order": 350, "description": "Cloudflare Workers AI 推理平台"},
    {"name": "Jina AI", "slug": "jina", "icon": "jina", "color": "#ff5a1f", "sort_order": 360, "description": "Jina AI Embedding / Reranker 模型"},
    {"name": "ModelScope", "slug": "modelscope", "icon": "modelscope", "color": "#624aff", "sort_order": 370, "description": "魔搭社区 ModelScope 模型"},
    {"name": "Replicate", "slug": "replicate", "icon": "replicate", "color": "#111827", "sort_order": 380, "description": "Replicate 模型推理平台"},
]

_ICON_RE = re.compile(r"^[a-z0-9-]{0,64}$")
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{3,8}$")


def _clean(value: object, *, limit: int = 200) -> str:
    return str(value or "").strip()[:limit]


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:60]


class ModelVendorService:
    def __init__(self) -> None:
        self._lock = threading.RLock()

    @staticmethod
    def _session():
        return user_billing_service.Session()

    def _ensure_seeded(self, session) -> None:
        if session.scalar(select(ModelVendorModel.id).limit(1)) is not None:
            return
        now = beijing_now_str()
        for item in DEFAULT_VENDORS:
            session.add(ModelVendorModel(
                name=item["name"], slug=item["slug"], icon=item["icon"],
                color=item["color"], description=item.get("description", ""),
                enabled=True, sort_order=int(item.get("sort_order") or 0),
                created_at=now, updated_at=now,
            ))
        session.commit()

    @staticmethod
    def _dict(row: ModelVendorModel) -> dict[str, Any]:
        return {
            "id": int(row.id),
            "name": str(row.name or ""),
            "slug": str(row.slug or ""),
            "icon": str(row.icon or ""),
            "color": str(row.color or ""),
            "description": str(row.description or ""),
            "enabled": bool(row.enabled),
            "sort_order": int(row.sort_order or 0),
            "created_at": str(row.created_at or ""),
            "updated_at": str(row.updated_at or ""),
        }

    def _assignments(self) -> dict[str, list[str]]:
        """Return vendor-name -> model names using the same detail merge as the plaza."""
        model_names: set[str] = set()
        try:
            from services.model_catalog_service import get_model_catalog

            model_names.update(str(m) for m in get_model_catalog().all_models)
        except Exception:
            pass
        try:
            for row in user_billing_service.list_prices():
                if row.get("model"):
                    model_names.add(str(row["model"]))
        except Exception:
            pass
        try:
            from services.model_profile_service import model_profile_service

            model_names.update(str(row.get("model") or "") for row in model_profile_service.list_overrides())
            details = {
                model: model_profile_service.get_detail(model)
                for model in sorted(name for name in model_names if name)
            }
        except Exception:
            details = {}
        grouped: dict[str, list[str]] = {}
        for model, detail in details.items():
            vendor = _clean(detail.get("vendor")) or "站点模型"
            grouped.setdefault(vendor, []).append(model)
        return grouped

    def list_vendors(self, *, include_counts: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            with self._session() as db:
                self._ensure_seeded(db)
                rows = db.execute(
                    select(ModelVendorModel).order_by(
                        ModelVendorModel.sort_order.asc(), ModelVendorModel.name.asc()
                    )
                ).scalars().all()
                items = [self._dict(row) for row in rows]
        if include_counts:
            grouped = self._assignments()
            for item in items:
                models = grouped.get(item["name"], [])
                item["model_count"] = len(models)
                item["models"] = models
        return items

    def vendor_meta(self) -> dict[str, dict[str, Any]]:
        """Case-insensitive lookup map for pricing rows; no model counts needed."""
        return {
            str(item["name"] or "").strip().casefold(): item
            for item in self.list_vendors(include_counts=False)
            if item.get("name")
        }

    def _validate(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = {}
        if "name" in payload:
            name = _clean(payload.get("name"), limit=120)
            if not name:
                raise ModelVendorError("供应商名称不能为空")
            data["name"] = name
        if "icon" in payload:
            icon = _clean(payload.get("icon"), limit=64).lower()
            if not _ICON_RE.fullmatch(icon):
                raise ModelVendorError("图标标识只能包含小写字母、数字和连字符")
            data["icon"] = icon
        if "color" in payload:
            color = _clean(payload.get("color"), limit=16)
            if color and not _COLOR_RE.fullmatch(color):
                raise ModelVendorError("品牌颜色必须是 #RRGGBB 格式")
            data["color"] = color
        if "description" in payload:
            data["description"] = _clean(payload.get("description"), limit=2000)
        if "sort_order" in payload:
            try:
                data["sort_order"] = int(payload.get("sort_order") or 0)
            except (TypeError, ValueError):
                raise ModelVendorError("排序必须是整数") from None
        if "enabled" in payload:
            data["enabled"] = bool(payload.get("enabled"))
        if "slug" in payload:
            slug = _slugify(_clean(payload.get("slug"), limit=64)) or _slugify(data.get("name", ""))
            if not slug:
                slug = f"vendor-{uuid4().hex[:8]}"
            data["slug"] = slug
        return data

    def create_vendor(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = self._validate(payload)
        if not data.get("name"):
            raise ModelVendorError("供应商名称不能为空")
        if not data.get("slug"):
            data["slug"] = _slugify(data["name"]) or f"vendor-{uuid4().hex[:8]}"
        now = beijing_now_str()
        with self._lock:
            with self._session() as db:
                self._ensure_seeded(db)
                if db.scalar(select(ModelVendorModel.id).where(ModelVendorModel.name == data["name"])) is not None:
                    raise ModelVendorError("同名供应商已存在")
                if db.scalar(select(ModelVendorModel.id).where(ModelVendorModel.slug == data["slug"])) is not None:
                    data["slug"] = f"{data['slug']}-{uuid4().hex[:4]}"
                row = ModelVendorModel(
                    name=data["name"], slug=data["slug"], icon=data.get("icon", ""),
                    color=data.get("color", ""), description=data.get("description", ""),
                    enabled=bool(data.get("enabled", True)),
                    sort_order=int(data.get("sort_order") or 0),
                    created_at=now, updated_at=now,
                )
                db.add(row)
                db.commit()
                db.refresh(row)
                return self._dict(row)

    def update_vendor(self, vendor_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        data = self._validate(payload)
        with self._lock:
            with self._session() as db:
                row = db.get(ModelVendorModel, int(vendor_id))
                if row is None:
                    raise ModelVendorError("供应商不存在")
                if "name" in data and data["name"] != row.name:
                    if db.scalar(select(ModelVendorModel.id).where(
                        ModelVendorModel.name == data["name"], ModelVendorModel.id != row.id
                    )) is not None:
                        raise ModelVendorError("同名供应商已存在")
                    # Keep existing model profile assignments in sync with a rename.
                    old_name = str(row.name or "")
                    if old_name:
                        profiles = db.execute(
                            select(ModelProfileModel).where(ModelProfileModel.vendor == old_name)
                        ).scalars().all()
                        for profile in profiles:
                            profile.vendor = data["name"]
                for key, value in data.items():
                    setattr(row, key, value)
                row.updated_at = beijing_now_str()
                db.commit()
                db.refresh(row)
                return self._dict(row)

    def delete_vendor(self, vendor_id: int) -> dict[str, Any]:
        with self._lock:
            with self._session() as db:
                row = db.get(ModelVendorModel, int(vendor_id))
                if row is None:
                    raise ModelVendorError("供应商不存在")
                grouped = self._assignments()
                if grouped.get(str(row.name or "")):
                    raise ModelVendorError("该供应商下还有模型，请先将模型切换到其他供应商")
                db.delete(row)
                db.commit()
                return {"deleted": True, "id": int(vendor_id)}


model_vendor_service = ModelVendorService()
