"""Upstream channel records for the model gateway (1.9.93).

The admin console can register providers for text / drawing / video models.
This version manages routing configuration (protocol, endpoint, key, model
bindings, priority, weight, concurrency) and exposes a masked key view; the
existing request gateway remains the sole request executor.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from typing import Any

from sqlalchemy import delete, select

from services import user_portal_service as portal
from services.storage.user_center_models import ModelChannelGroupModel, ModelChannelModel
from services.user_key_secret import seal_user_key, unseal_user_key
from utils.timezone import beijing_now_str

PROTOCOLS: dict[str, dict[str, str]] = {
    "openai": {"label": "OpenAI 兼容", "base": "https://api.openai.com/v1"},
    "gemini": {"label": "Google Gemini", "base": "https://generativelanguage.googleapis.com"},
    "anthropic": {"label": "Anthropic", "base": "https://api.anthropic.com"},
    "flux": {"label": "FLUX", "base": "https://api.bfl.ai"},
    "seedream": {"label": "Seedream / 火山方舟", "base": "https://ark.cn-beijing.volces.com/api/v3"},
    "jimeng": {"label": "即梦", "base": ""},
    "qwen": {"label": "通义千问 / 万相", "base": "https://dashscope.aliyuncs.com/api/v1"},
    "doubao": {"label": "豆包", "base": "https://ark.cn-beijing.volces.com/api/v3"},
    "grok": {"label": "Grok / xAI", "base": "https://api.x.ai/v1"},
    "ideogram": {"label": "Ideogram", "base": "https://api.ideogram.ai"},
    "recraft": {"label": "Recraft", "base": "https://external.api.recraft.ai"},
    "official": {"label": "官方号池（本地模型）", "base": ""},
    "custom": {"label": "自定义协议", "base": ""},
}
CAPABILITIES = ("text", "image", "image_edit", "video")


class ChannelError(ValueError):
    pass


def _clean(value: object) -> str:
    return str(value or "").strip()


def _groups_by_channel(db, channel_ids: list[int]) -> dict[int, list[str]]:
    if not channel_ids:
        return {}
    rows = db.execute(
        select(ModelChannelGroupModel).where(ModelChannelGroupModel.channel_id.in_(channel_ids))
    ).scalars().all()
    result: dict[int, list[str]] = {}
    for row in rows:
        result.setdefault(int(row.channel_id), []).append(str(row.group_code))
    return result


def _list(value: object, *, max_items: int = 300) -> list[str]:
    if isinstance(value, str):
        raw: list[object] = value.replace("\n", ",").split(",")
    elif isinstance(value, (list, tuple, set)):
        raw = list(value)
    else:
        raw = []
    out: list[str] = []
    for item in raw:
        text = str(item or "").strip()[:200]
        if text and text not in out:
            out.append(text)
    return out[:max_items]


def _infer_model_vendor(name: str) -> str:
    """Infer a provider from a model name when an upstream has no vendor metadata."""
    lower = name.lower()
    rules: tuple[tuple[tuple[str, ...], str], ...] = (
        (("gpt", "sora", "dall-e", "dalle"), "OpenAI"),
        (("claude",), "Anthropic"),
        (("gemini", "gemma", "nano-banana", "imagen", "lyria", "veo"), "Google"),
        (("deepseek",), "DeepSeek"),
        (("qwen", "qwq", "wanx", "wan-"), "阿里巴巴"),
        (("seedream", "seedance", "doubao", "bytedance"), "字节跳动"),
        (("minimax", "hailuo"), "MiniMax"),
        (("moonshot", "kimi"), "Moonshot"),
        (("mistral", "mixtral", "codestral", "pixtral"), "Mistral"),
        (("llama",), "Meta"),
        (("grok",), "xAI"),
        (("midjourney", "mj-"), "Midjourney"),
        (("kling",), "快手"),
        (("glm", "cogview", "cogvideo"), "智谱"),
        (("hunyuan",), "腾讯"),
        (("ernie",), "百度"),
        (("spark",), "讯飞"),
        (("step-", "stepfun"), "阶跃星辰"),
        (("flux", "bfl"), "FLUX"),
        (("ideogram",), "Ideogram"),
        (("recraft",), "Recraft"),
        (("pixverse",), "PixVerse"),
    )
    for tokens, vendor in rules:
        if any(token in lower for token in tokens):
            return vendor
    return ""


def _int(value: object, default: int, *, low: int, high: int, label: str) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ChannelError(f"{label}必须是整数") from None
    if number < low or number > high:
        raise ChannelError(f"{label}必须在 {low} 到 {high} 之间")
    return number


class ModelChannelService:
    @staticmethod
    def _dict(row: ModelChannelModel, groups: list[str] | None = None) -> dict[str, Any]:
        sealed = str(row.api_key_sealed or "")
        preview = ""
        if sealed:
            raw = unseal_user_key(sealed) or ""
            if raw:
                preview = f"{raw[:4]}…{raw[-4:]}" if len(raw) > 9 else "已配置"
            else:
                preview = "已配置"
        try:
            models = json.loads(str(row.models_json or "[]"))
        except (TypeError, ValueError):
            models = []
        caps = [item for item in _clean(row.capabilities).split(",") if item]
        return {
            "id": int(row.id or 0),
            "name": str(row.name or ""),
            "protocol": str(row.protocol or "openai"),
            "protocol_label": PROTOCOLS.get(str(row.protocol or ""), {}).get("label", str(row.protocol or "")),
            "capabilities": caps,
            "groups": groups if groups is not None else ["default"],
            "base_url": str(row.base_url or ""),
            "api_key_configured": bool(sealed),
            "api_key_preview": preview,
            "models": models if isinstance(models, list) else [],
            "priority": int(row.priority or 0),
            "weight": int(row.weight or 1),
            "concurrency_limit": int(row.concurrency_limit or 0),
            "timeout_seconds": int(row.timeout_seconds or 120),
            "enabled": bool(row.enabled),
            "remark": str(row.remark or ""),
            "created_at": str(row.created_at or ""),
            "updated_at": str(row.updated_at or ""),
        }

    def list_channels(self) -> list[dict[str, Any]]:
        with portal.user_portal_service.Session() as db:
            rows = db.execute(
                select(ModelChannelModel).order_by(
                    ModelChannelModel.enabled.desc(),
                    ModelChannelModel.priority.asc(),
                    ModelChannelModel.id.desc(),
                )
            ).scalars().all()
            groups = _groups_by_channel(db, [int(row.id) for row in rows])
            return [self._dict(row, groups.get(int(row.id))) for row in rows]

    def get_channel(self, channel_id: int) -> dict[str, Any]:
        with portal.user_portal_service.Session() as db:
            row = db.get(ModelChannelModel, int(channel_id))
            if row is None:
                raise ChannelError("渠道不存在")
            groups = _groups_by_channel(db, [int(row.id)])
            return self._dict(row, groups.get(int(row.id)))

    def get_channel_execution_config(self, channel_id: int) -> dict[str, Any] | None:
        """Server-side-only channel record for an adapter, including raw API key.

        This payload must never be serialized into an HTTP response or written
        to logs/call records.  The normal admin list view continues to expose
        only the masked ``api_key_preview`` from :meth:`get_channel`.
        """
        with portal.user_portal_service.Session() as db:
            row = db.get(ModelChannelModel, int(channel_id))
            if row is None:
                return None
            groups = _groups_by_channel(db, [int(row.id)]).get(int(row.id)) or ["default"]
            data = self._dict(row, groups)
            data["api_key"] = unseal_user_key(str(row.api_key_sealed or "")) or ""
            return data

    def enabled_model_counts(self, group_code: str | None = None) -> dict[str, int]:
        counts: dict[str, int] = {}
        with portal.user_portal_service.Session() as db:
            rows = db.execute(
                select(ModelChannelModel).where(ModelChannelModel.enabled.is_(True))
            ).scalars().all()
            groups = _groups_by_channel(db, [int(row.id) for row in rows]) if group_code else {}
            for row in rows:
                if group_code and group_code not in (groups.get(int(row.id)) or ["default"]):
                    continue
                try:
                    models = json.loads(str(row.models_json or "[]"))
                except (TypeError, ValueError):
                    models = []
                for model in _list(models):
                    counts[model] = counts.get(model, 0) + 1
        return counts

    def ensure_official_channel(self) -> dict[str, Any] | None:
        """Create the built-in official-pool channel once and migrate local models to it."""
        from services.model_catalog_service import get_model_catalog
        from services.storage.user_center_models import (
            UserGroupModel,
            UserModelPriceModel,
        )

        with portal.user_portal_service.Session() as db:
            existing_rows = db.execute(
                select(ModelChannelModel).where(ModelChannelModel.protocol == "official")
            ).scalars().all()
            if existing_rows:
                # Idempotent capability backfill: 2.8.17 created the official
                # channel with only text,image.  Editing the built-in pool is
                # not a reason to rebuild the channel (its id is stable and
                # referenced by admins/tests).
                required = ("text", "image", "image_edit")
                changed = False
                for row in existing_rows:
                    caps = [item.strip() for item in str(row.capabilities or "").split(",") if item.strip()]
                    missing = [cap for cap in required if cap not in caps]
                    if missing:
                        row.capabilities = ",".join([*caps, *missing])
                        row.updated_at = beijing_now_str()
                        changed = True
                if changed:
                    db.commit()
                    for row in existing_rows:
                        db.refresh(row)
                existing = existing_rows[0]
                groups = _groups_by_channel(db, [int(existing.id)]).get(int(existing.id))
                return self._dict(existing, groups)

            channel_models: set[str] = set()
            for row in db.execute(select(ModelChannelModel)).scalars().all():
                try:
                    channel_models.update(_list(json.loads(str(row.models_json or "[]"))))
                except (TypeError, ValueError):
                    continue

            catalog = get_model_catalog()
            candidates = [*catalog.chat_models, *catalog.image_models]
            for name in db.execute(select(UserModelPriceModel.model)).scalars().all():
                candidates.append(str(name or ""))
            local_models: list[str] = []
            for name in candidates:
                name = _clean(name)
                if name and name not in channel_models and name not in local_models:
                    local_models.append(name)
            if not local_models:
                return None

            group_codes = [
                str(group.code)
                for group in db.execute(
                    select(UserGroupModel)
                    .where(UserGroupModel.enabled.is_(True))
                    .order_by(UserGroupModel.id.asc())
                ).scalars().all()
                if str(group.code or "").strip()
            ] or ["default"]
            now = beijing_now_str()
            row = ModelChannelModel(
                name="官方渠道",
                protocol="official",
                capabilities="text,image,image_edit",
                base_url="",
                models_json=json.dumps(local_models, ensure_ascii=False),
                priority=10,
                weight=1,
                concurrency_limit=0,
                timeout_seconds=120,
                enabled=True,
                remark="号池内置本地模型统一由官方渠道管理；渠道启停、模型绑定和分组决定模型是否可用/上架。",
                api_key_sealed="",
                created_at=now,
                updated_at=now,
            )
            db.add(row)
            db.flush()
            for code in group_codes:
                db.add(ModelChannelGroupModel(channel_id=int(row.id), group_code=code, created_at=now))
            db.commit()
            db.refresh(row)
            return self._dict(row, group_codes)

    def fetch_models(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Ask an upstream channel for its model list (admin-only helper).

        Uses the standard model-list endpoint for the selected protocol;
        credentials are read from the supplied field or (when editing) from
        the encrypted existing channel record and are never returned.
        """
        if not isinstance(payload, dict):
            raise ChannelError("获取模型参数无效")
        protocol = _clean(payload.get("protocol") or "openai").lower()
        if protocol not in PROTOCOLS:
            raise ChannelError("不支持的渠道协议")
        if protocol == "official":
            raise ChannelError("官方渠道使用号池本地模型，无需从上游获取模型")
        base_url = _clean(payload.get("base_url") or "").rstrip("/")
        if not base_url:
            base_url = PROTOCOLS[protocol]["base"].rstrip("/")
        if not base_url:
            raise ChannelError("请先填写上游地址")
        parsed = urlsplit(base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ChannelError("上游地址格式无效")
        mode = _clean(payload.get("mode") or "auto").lower()
        if mode not in {"auto", "openai", "gemini", "newapi"}:
            raise ChannelError("获取模型方式无效，可选 auto / openai / gemini / newapi")

        api_key = _clean(payload.get("api_key"))
        channel_id = payload.get("channel_id")
        if not api_key and channel_id not in (None, ""):
            try:
                with portal.user_portal_service.Session() as db:
                    row = db.get(ModelChannelModel, int(channel_id))
                    if row is not None and row.api_key_sealed:
                        api_key = unseal_user_key(str(row.api_key_sealed)) or ""
            except Exception:
                api_key = ""

        root = base_url
        for suffix in ("/v1/models", "/v1beta/models", "/api/pricing", "/models", "/v1beta", "/v1"):
            if root.endswith(suffix):
                root = root[: -len(suffix)].rstrip("/")
                break

        base_headers = {"Accept": "application/json", "User-Agent": "QingMeng-Console/1.9.95"}

        def headers_for(style: str) -> dict[str, str]:
            headers = dict(base_headers)
            if api_key:
                if style == "gemini":
                    headers["x-goog-api-key"] = api_key
                elif style == "anthropic":
                    headers["x-api-key"] = api_key
                    headers["anthropic-version"] = "2023-06-01"
                    headers["Authorization"] = "Bearer " + api_key
                else:
                    headers["Authorization"] = "Bearer " + api_key
            return headers

        primary = "gemini" if protocol == "gemini" else ("anthropic" if protocol == "anthropic" else "openai")
        if mode == "auto":
            styles = [primary] + [style for style in ("openai", "gemini", "newapi", "anthropic") if style != primary]
        else:
            styles = [mode]
        candidates: list[tuple[str, dict[str, str], str]] = []

        def add(url: str, style: str) -> None:
            candidates.append((url, headers_for(style), style))

        for style in styles:
            if style == "gemini":
                add(root + "/v1beta/models", "gemini")
            elif style == "anthropic":
                add(root + "/v1/models", "anthropic")
            elif style == "newapi":
                add(root + "/api/pricing", "newapi")
            else:
                add(root + "/v1/models", "openai")
                if base_url.endswith("/models"):
                    add(base_url, "openai")
                if protocol not in {"openai", "gemini", "anthropic"} and root == base_url:
                    add(base_url + "/models", "openai")

        last_error = ""
        seen: set[tuple[str, tuple[tuple[str, str], ...]]] = set()
        for url, headers, style in candidates:
            dedupe = (url, tuple(sorted(headers.items())))
            if dedupe in seen:
                continue
            seen.add(dedupe)
            try:
                request = urllib.request.Request(url, headers=headers, method="GET")
                with urllib.request.urlopen(request, timeout=12) as response:
                    raw = response.read(4_000_000)
            except urllib.error.HTTPError as exc:
                last_error = f"上游返回 HTTP {exc.code}"
                continue
            except Exception as exc:
                last_error = f"连接上游失败：{type(exc).__name__}"
                continue
            try:
                data = json.loads(raw.decode("utf-8", "replace"))
            except Exception:
                last_error = "上游返回的不是有效 JSON"
                continue
            items: list[object] = []
            if isinstance(data, dict):
                for key in ("data", "models", "items"):
                    if isinstance(data.get(key), list):
                        items = data[key]
                        break
            elif isinstance(data, list):
                items = data
            vendor_names: dict[str, str] = {}
            raw_vendors = data.get("vendors") if isinstance(data, dict) else None
            if isinstance(raw_vendors, list):
                for vendor in raw_vendors:
                    if not isinstance(vendor, dict):
                        continue
                    raw_id = vendor.get("id") if vendor.get("id") is not None else vendor.get("vendor_id")
                    vendor_name = _clean(vendor.get("name") or vendor.get("vendor") or "")
                    if raw_id is not None and vendor_name:
                        vendor_names[str(raw_id)] = vendor_name
            elif isinstance(raw_vendors, dict):
                for raw_id, vendor in raw_vendors.items():
                    if isinstance(vendor, str):
                        vendor_names[str(raw_id)] = _clean(vendor)
                    elif isinstance(vendor, dict):
                        vendor_name = _clean(vendor.get("name") or vendor.get("vendor") or "")
                        if vendor_name:
                            vendor_names[str(raw_id)] = vendor_name
            models: list[str] = []
            model_details: list[dict[str, Any]] = []
            for item in items:
                vendor = ""
                vendor_id: object = None
                if isinstance(item, str):
                    name = item
                elif isinstance(item, dict):
                    name = _clean(item.get("id") or item.get("name") or item.get("model") or item.get("model_name") or "")
                    vendor_id = item.get("vendor_id")
                    vendor = _clean(item.get("vendor") or item.get("vendor_name") or "")
                    if not vendor and vendor_id is not None:
                        vendor = vendor_names.get(str(vendor_id), "")
                else:
                    name = ""
                if style == "gemini" and name.startswith("models/"):
                    name = name.split("/", 1)[1]
                if name and not vendor:
                    vendor = _infer_model_vendor(name)
                if name and name not in models:
                    name = name[:200]
                    models.append(name)
                    model_details.append({"name": name, "vendor": vendor[:80] or "未标注", "vendor_id": vendor_id})
            if models:
                result: dict[str, Any] = {"models": models, "count": len(models), "source": style, "model_details": model_details}
                if style == "newapi" and last_error:
                    result["warning"] = f"API Key 鉴权接口上一次失败（{last_error}）；已从 NewAPI 公开目录获取，调用前请确认 Key 有效。"
                return result
            last_error = "上游没有返回可用模型（请确认地址和 API Key）"
        raise ChannelError(last_error or "获取模型失败")

    def _validated(
        self,
        payload: dict[str, Any],
        existing: ModelChannelModel | None = None,
        existing_groups: list[str] | None = None,
    ) -> tuple[dict[str, Any], str | None, list[str]]:
        if not isinstance(payload, dict):
            raise ChannelError("渠道数据格式无效")
        base = self._dict(existing, existing_groups) if existing is not None else {
            "name": "", "protocol": "openai", "capabilities": ["text"],
            "base_url": "", "models": [], "priority": 100, "weight": 1,
            "concurrency_limit": 0, "timeout_seconds": 120, "enabled": True, "remark": "", "groups": ["default"],
        }
        name = _clean(payload.get("name", base["name"]))[:120]
        if not name:
            raise ChannelError("渠道名称不能为空")
        protocol = _clean(payload.get("protocol", base["protocol"])).lower()
        if protocol not in PROTOCOLS:
            raise ChannelError("不支持的渠道协议")
        caps = [item for item in _list(payload.get("capabilities", base.get("capabilities", []))) if item in CAPABILITIES]
        models = _list(payload.get("models", base.get("models", [])), max_items=300)
        groups = _list(payload.get("groups", base.get("groups", ["default"])), max_items=100)
        if not groups:
            raise ChannelError("渠道分组至少选择一个")
        base_url = _clean(payload.get("base_url", base.get("base_url", "")))[:500]
        if base_url and not (base_url.startswith("http://") or base_url.startswith("https://")):
            raise ChannelError("上游地址必须以 http:// 或 https:// 开头")
        priority = _int(payload.get("priority", base.get("priority", 100)), 100, low=0, high=1000000, label="优先级")
        weight = _int(payload.get("weight", base.get("weight", 1)), 1, low=1, high=1000000, label="权重")
        concurrency = _int(payload.get("concurrency_limit", base.get("concurrency_limit", 0)), 0, low=0, high=1000000, label="并发上限")
        timeout = _int(payload.get("timeout_seconds", base.get("timeout_seconds", 120)), 120, low=1, high=3600, label="超时时间")
        values = {
            "name": name,
            "protocol": protocol,
            "capabilities": ",".join(caps),
            "base_url": base_url,
            "models_json": json.dumps(models, ensure_ascii=False),
            "priority": priority,
            "weight": weight,
            "concurrency_limit": concurrency,
            "timeout_seconds": timeout,
            "enabled": bool(payload.get("enabled", base.get("enabled", True))),
            "remark": _clean(payload.get("remark", base.get("remark", "")))[:2000],
        }
        new_key: str | None = None
        if "api_key" in payload:
            raw_key = _clean(payload.get("api_key"))
            if raw_key:
                new_key = seal_user_key(raw_key)
        return values, new_key, groups

    def create(self, payload: dict[str, Any]) -> dict[str, Any]:
        values, new_key, groups = self._validated(payload)
        now = beijing_now_str()
        with portal.user_portal_service.Session() as db:
            row = ModelChannelModel(
                **values, api_key_sealed=new_key or "", created_at=now, updated_at=now
            )
            db.add(row)
            db.flush()
            for code in groups:
                db.add(ModelChannelGroupModel(channel_id=int(row.id), group_code=code, created_at=now))
            db.commit()
            db.refresh(row)
            return self._dict(row, groups)

    def update(self, channel_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        with portal.user_portal_service.Session() as db:
            row = db.get(ModelChannelModel, int(channel_id))
            if row is None:
                raise ChannelError("渠道不存在")
            current_groups = _groups_by_channel(db, [int(row.id)]).get(int(row.id)) or ["default"]
            values, new_key, groups = self._validated(payload, row, current_groups)
            for key, value in values.items():
                setattr(row, key, value)
            if new_key:
                row.api_key_sealed = new_key
            db.execute(delete(ModelChannelGroupModel).where(ModelChannelGroupModel.channel_id == int(row.id)))
            for code in groups:
                db.add(ModelChannelGroupModel(channel_id=int(row.id), group_code=code, created_at=beijing_now_str()))
            row.updated_at = beijing_now_str()
            db.commit()
            db.refresh(row)
            return self._dict(row, groups)

    def delete(self, channel_id: int) -> dict[str, Any]:
        with portal.user_portal_service.Session() as db:
            row = db.get(ModelChannelModel, int(channel_id))
            if row is None:
                raise ChannelError("渠道不存在")
            db.execute(delete(ModelChannelGroupModel).where(ModelChannelGroupModel.channel_id == int(row.id)))
            db.delete(row)
            db.commit()
        return {"deleted": True, "id": int(channel_id)}


model_channel_service = ModelChannelService()
