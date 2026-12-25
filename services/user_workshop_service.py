"""User creative workshop (2.0.1).

A thin showcase layer over the existing prompt library and image gateway:
admin-curated ``workshop_item`` rows carry a prompt snapshot plus cover and
model hints; the user portal can browse/search/copy and prefill a simple
creation flow.  No second prompt store, no external workflow engine.
"""
from __future__ import annotations

import json
import threading
from typing import Any

from sqlalchemy import select

from services.storage.user_center_models import WorkshopItemModel
from services.user_billing_service import user_billing_service
from utils.timezone import beijing_now_str


class WorkshopError(ValueError):
    pass


_STATUSES = {"draft", "published", "hidden"}
_TYPES = {"image", "video"}
_DEFAULT_MODEL = "gpt-image-2"


def _clean(value: object, *, limit: int = 20000) -> str:
    return str(value or "").strip()[:limit]


def _json_list(value: object) -> list[str]:
    if isinstance(value, (list, tuple, set)):
        raw = list(value)
    elif isinstance(value, str):
        raw = [part.strip() for part in value.replace("，", ",").split(",")]
    else:
        raw = []
    out: list[str] = []
    for item in raw:
        text = _clean(item, limit=120)
        if text and text not in out:
            out.append(text)
    return out[:50]


def _json_dict(value: object) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except Exception:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _model_values(data: dict[str, Any]) -> dict[str, Any]:
    """Convert API-shaped list/dict fields into their JSON column names."""
    payload = dict(data)
    for key in ("reference_image_urls", "tags"):
        payload[key + "_json"] = json.dumps(payload.pop(key, []), ensure_ascii=False)
    payload["params_json"] = json.dumps(payload.pop("params", {}), ensure_ascii=False)
    return payload


def _load_list(value: object) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    try:
        parsed = json.loads(str(value or "[]"))
    except Exception:
        return []
    return [str(item) for item in parsed if str(item).strip()] if isinstance(parsed, list) else []


class UserWorkshopService:
    def __init__(self) -> None:
        self._lock = threading.RLock()

    @staticmethod
    def _session():
        return user_billing_service.Session()

    def _dict(self, row: WorkshopItemModel) -> dict[str, Any]:
        params = _json_dict(row.params_json)
        return {
            "id": int(row.id),
            "prompt_item_id": str(row.prompt_item_id or ""),
            "prompt_revision": str(row.prompt_revision or ""),
            "source_id": str(row.source_id or ""),
            "source_name": str(row.source_name or ""),
            "title": str(row.title or ""),
            "type": str(row.type or "image"),
            "prompt": str(row.prompt or ""),
            "description": str(row.description or ""),
            "cover_url": str(row.cover_url or ""),
            "reference_image_urls": _load_list(row.reference_image_urls_json),
            "author": str(row.author or ""),
            "tags": _load_list(row.tags_json),
            "category": str(row.category or ""),
            "model": str(row.model or ""),
            "size": str(row.size or ""),
            "params": params,
            "image_mode": str(params.get("image_mode") or ""),
            "credit_url": str(row.credit_url or ""),
            "status": str(row.status or "draft"),
            "sort_weight": int(row.sort_weight or 0),
            "created_at": str(row.created_at or ""),
            "updated_at": str(row.updated_at or ""),
            "published_at": str(row.published_at or ""),
        }

    def _from_prompt_item(self, item: Any, *, revision: str, sort_weight: int) -> dict[str, Any] | None:
        prompt = _clean(getattr(item, "prompt", ""), limit=50000)
        preview = _clean(getattr(item, "preview", ""), limit=4000)
        if not prompt or not preview:
            return None
        prompt_id = _clean(getattr(item, "id", ""), limit=160)
        title = _clean(getattr(item, "title", ""), limit=200) or "未命名作品"
        tags = list(getattr(item, "tags", ()) or ())
        return {
            "prompt_item_id": prompt_id,
            "prompt_revision": revision,
            "source_id": _clean(getattr(item, "source_id", ""), limit=80),
            "source_name": _clean(getattr(item, "source_name", ""), limit=120),
            "title": title,
            "type": "image",
            "prompt": prompt,
            "description": _clean(getattr(item, "description", ""), limit=5000),
            "cover_url": preview,
            "reference_image_urls": list(getattr(item, "reference_image_urls", ()) or ()),
            "author": _clean(getattr(item, "author", ""), limit=120),
            "tags": tags,
            "category": _clean(getattr(item, "category", ""), limit=120),
            "model": _clean(getattr(item, "image_model", ""), limit=200) or _DEFAULT_MODEL,
            "size": "",
            "params": {
                "size": _clean(getattr(item, "image_size", ""), limit=64),
                "n": int(getattr(item, "image_count", None) or 1),
                "image_mode": _clean(getattr(item, "image_mode", ""), limit=16),
            },
            "credit_url": _clean(getattr(item, "link", ""), limit=4000),
            "status": "published",
            "sort_weight": sort_weight,
        }

    def import_from_prompt_library(self, *, limit: int = 12) -> dict[str, Any]:
        """Copy preview-bearing prompt-library entries into curated workshop rows."""
        from services.prompt_library_service import prompt_library_service

        try:
            view = prompt_library_service.view()
        except Exception as exc:
            raise WorkshopError("无法读取提示词库，请稍后再试") from exc
        wanted = max(1, min(int(limit or 12), 100))
        imported = 0
        skipped = 0
        with self._lock:
            with self._session() as db:
                existing = {
                    str(value or "")
                    for value in db.execute(select(WorkshopItemModel.prompt_item_id)).scalars().all()
                }
                revision = str(getattr(view, "revision", "") or "")
                for item in list(getattr(view, "items", ()) or ()):
                    if imported >= wanted:
                        break
                    prompt_id = str(getattr(item, "id", "") or "")
                    if not prompt_id or prompt_id in existing:
                        continue
                    data = self._from_prompt_item(item, revision=revision, sort_weight=0)
                    if data is None:
                        skipped += 1
                        continue
                    row = WorkshopItemModel(**_model_values({
                        **data,
                        "created_at": beijing_now_str(),
                        "updated_at": beijing_now_str(),
                        "published_at": beijing_now_str(),
                    }))
                    db.add(row)
                    existing.add(prompt_id)
                    imported += 1
                if imported:
                    db.commit()
            return {"imported": imported, "skipped": skipped, "total_prompts": len(getattr(view, "items", ()) or ())}

    def backfill_prompt_modes(self) -> dict[str, Any]:
        """Copy the Prompt Library image_mode into existing workshop params.

        Imported rows existed before the workshop started exposing edit-mode
        upload support, so their params_json lacked ``image_mode``.  This
        one-shot helper backfills from the still-present prompt snapshot.
        """
        from services.prompt_library_service import prompt_library_service

        view = prompt_library_service.view()
        by_id = {
            str(getattr(item, "id", "") or ""): _clean(getattr(item, "image_mode", ""), limit=16)
            for item in list(getattr(view, "items", ()) or ())
        }
        checked = 0
        updated = 0
        with self._lock:
            with self._session() as db:
                rows = db.execute(select(WorkshopItemModel).where(WorkshopItemModel.prompt_item_id != "")).scalars().all()
                for row in rows:
                    checked += 1
                    mode = by_id.get(str(row.prompt_item_id or ""), "")
                    if mode not in {"generate", "edit"}:
                        continue
                    params = _json_dict(row.params_json)
                    if params.get("image_mode") == mode:
                        continue
                    params["image_mode"] = mode
                    row.params_json = json.dumps(params, ensure_ascii=False)
                    row.updated_at = beijing_now_str()
                    updated += 1
                if updated:
                    db.commit()
        return {"checked": checked, "updated": updated}

    def list_items(self, *, published_only: bool = False) -> list[dict[str, Any]]:
        with self._session() as db:
            query = select(WorkshopItemModel).order_by(
                WorkshopItemModel.sort_weight.asc(), WorkshopItemModel.id.asc()
            )
            rows = db.execute(query).scalars().all()
            if not rows:
                self._ensure_seeded(db, has_rows=False)
                rows = db.execute(query).scalars().all()
            if published_only:
                rows = [row for row in rows if str(row.status or "") == "published"]
            return [self._dict(row) for row in rows]

    def _ensure_seeded(self, db: Any, *, has_rows: bool) -> None:
        if has_rows:
            return
        # No rows yet: use the existing prompt library's preview-bearing items as
        # an initial curated set so the workshop is not empty on first visit.
        try:
            from services.prompt_library_service import prompt_library_service

            view = prompt_library_service.view()
        except Exception:
            return
        revision = str(getattr(view, "revision", "") or "")
        now = beijing_now_str()
        for index, item in enumerate(list(getattr(view, "items", ()) or ())):
            if index >= 12:
                break
            data = self._from_prompt_item(item, revision=revision, sort_weight=index)
            if data is None:
                continue
            try:
                db.add(WorkshopItemModel(**_model_values({
                    **data,
                    "created_at": now, "updated_at": now, "published_at": now,
                })))
            except Exception:
                db.rollback()
                return
        try:
            db.commit()
        except Exception:
            db.rollback()

    def get_item(self, item_id: int, *, published_only: bool = True) -> dict[str, Any] | None:
        with self._session() as db:
            row = db.get(WorkshopItemModel, int(item_id))
            if row is None:
                return None
            if published_only and str(row.status or "") != "published":
                return None
            return self._dict(row)

    @staticmethod
    def _validate(data: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if "title" in data:
            out["title"] = _clean(data.get("title"), limit=200)
            if not out["title"]:
                raise WorkshopError("标题不能为空")
        if "prompt" in data:
            out["prompt"] = _clean(data.get("prompt"), limit=50000)
            if not out["prompt"]:
                raise WorkshopError("提示词不能为空")
        if "type" in data:
            type_value = _clean(data.get("type"), limit=16).lower()
            if type_value not in _TYPES:
                raise WorkshopError("类型只能是 image 或 video")
            out["type"] = type_value
        if "status" in data:
            status_value = _clean(data.get("status"), limit=16).lower()
            if status_value not in _STATUSES:
                raise WorkshopError("状态只能是 draft / published / hidden")
            out["status"] = status_value
        for key in ("description", "cover_url", "author", "category", "model", "size", "credit_url",
                    "prompt_item_id", "prompt_revision", "source_id", "source_name"):
            if key in data:
                out[key] = _clean(data.get(key), limit=5000 if key in ("cover_url", "credit_url") else 300)
        for key in ("tags", "reference_image_urls"):
            if key in data:
                out[key + "_json"] = json.dumps(_json_list(data.get(key)), ensure_ascii=False)
        if "params" in data:
            out["params_json"] = json.dumps(_json_dict(data.get("params")), ensure_ascii=False)[:20000]
        if "image_mode" in data:
            mode = _clean(data.get("image_mode"), limit=16).lower()
            if mode not in {"generate", "edit"}:
                raise WorkshopError("创作模式只能是 generate 或 edit")
            # Kept outside params_json for the caller to merge (updates must
            # preserve existing size/n values from the current row).
            out["_image_mode"] = mode
        if "sort_weight" in data:
            try:
                out["sort_weight"] = int(data.get("sort_weight") or 0)
            except (TypeError, ValueError):
                raise WorkshopError("排序值必须是整数") from None
        return out

    def create_item(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = {"type": "image", "status": "draft", "model": _DEFAULT_MODEL, **payload}
        values = self._validate(data)
        if not values.get("title") or not values.get("prompt"):
            raise WorkshopError("标题和提示词不能为空")
        mode = values.pop("_image_mode", None)
        if mode is not None:
            params = _json_dict(values.get("params_json"))
            params["image_mode"] = mode
            values["params_json"] = json.dumps(params, ensure_ascii=False)
        now = beijing_now_str()
        row = WorkshopItemModel(
            **values, created_at=now, updated_at=now,
            published_at=now if values.get("status") == "published" else "",
        )
        with self._lock:
            with self._session() as db:
                db.add(row)
                db.commit()
                db.refresh(row)
                return self._dict(row)

    def update_item(self, item_id: int, payload: dict[str, Any]) -> dict[str, Any] | None:
        values = self._validate(payload)
        with self._lock:
            with self._session() as db:
                row = db.get(WorkshopItemModel, int(item_id))
                if row is None:
                    return None
                mode = values.pop("_image_mode", None)
                if mode is not None:
                    params = _json_dict(values.get("params_json")) if "params_json" in values else _json_dict(row.params_json)
                    params["image_mode"] = mode
                    values["params_json"] = json.dumps(params, ensure_ascii=False)
                if "status" in values and values["status"] == "published" and not row.published_at:
                    values["published_at"] = beijing_now_str()
                for key, value in values.items():
                    setattr(row, key, value)
                row.updated_at = beijing_now_str()
                db.commit()
                db.refresh(row)
                return self._dict(row)

    def delete_item(self, item_id: int) -> bool:
        with self._lock:
            with self._session() as db:
                row = db.get(WorkshopItemModel, int(item_id))
                if row is None:
                    return False
                db.delete(row)
                db.commit()
                return True


user_workshop_service = UserWorkshopService()
