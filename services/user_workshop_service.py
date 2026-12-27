"""User creative workshop (2.0.1).

A thin showcase layer over the existing prompt library and image gateway:
admin-curated ``workshop_item`` rows carry a prompt snapshot plus cover and
model hints; the user portal can browse/search/copy and prefill a simple
creation flow.  No second prompt store, no external workflow engine.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select

from services.storage.user_center_models import WorkshopItemModel
from services.user_billing_service import user_billing_service
from utils.timezone import beijing_now_str


class WorkshopError(ValueError):
    pass


_STATUSES = {"draft", "published", "hidden"}
_TYPES = {"image", "video"}
_DEFAULT_MODEL = "gpt-image-2"
_VANE_SKILLS_FILE = Path(__file__).with_name("vane_workshop_skills.json")
_VANE_SOURCE_ID = "vane-gpt-image-skills"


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


def load_vane_workshop_catalog() -> dict[str, Any]:
    """Read the offline Vane template data bundled with the application."""
    try:
        payload = json.loads(_VANE_SKILLS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise WorkshopError("Vane 模板数据不可读取：" + str(exc)) from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list) or not payload["items"]:
        raise WorkshopError("Vane 模板数据格式无效")
    return payload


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

    def _vane_import_values(self, item: dict[str, Any], *, index: int) -> dict[str, Any]:
        """Turn one Vane JSON item into validated workshop column values."""
        prompt_item_id = _clean(item.get("prompt_item_id"), limit=200)
        if not prompt_item_id.startswith("vane:"):
            raise WorkshopError(f"Vane 模板的 prompt_item_id 必须使用 vane:<skill>:<slug>：{prompt_item_id}")
        params = _json_dict(item.get("params"))
        # Keep provenance inside params_json (no schema change to old tables).
        for key in ("source", "source_commit", "source_url", "original_path",
                    "doc_path", "license", "license_url", "style_catalog_path"):
            if key in item and key not in params:
                params[key] = item[key]
        mode = _clean(item.get("image_mode") or params.get("image_mode") or "generate", limit=16).lower()
        if "image_mode" not in params:
            params["image_mode"] = mode
        data = {
            "prompt_item_id": prompt_item_id,
            "prompt_revision": item.get("prompt_revision"),
            "source_id": item.get("source_id") or _VANE_SOURCE_ID,
            "source_name": item.get("source_name"),
            "title": item.get("title"),
            "type": item.get("type") or "image",
            "prompt": item.get("prompt"),
            "description": item.get("description"),
            "cover_url": item.get("cover_url"),
            "reference_image_urls": item.get("reference_image_urls") or [],
            "author": item.get("author"),
            "tags": item.get("tags") or [],
            "category": item.get("category"),
            "model": item.get("model") or _DEFAULT_MODEL,
            "size": item.get("size"),
            "params": params,
            "credit_url": item.get("credit_url"),
            "status": item.get("status") or "published",
            "sort_weight": item.get("sort_weight") if item.get("sort_weight") is not None else index,
            "image_mode": mode,
        }
        values = self._validate(data)
        values.pop("_image_mode", None)
        # _validate() already serialized params; keep image_mode consistent.
        values["params_json"] = json.dumps(params, ensure_ascii=False)[:20000]
        return values

    def import_vane_workshop_skills(self, *, replace: bool = False) -> dict[str, Any]:
        """Idempotently upsert the offline Vane Chinese templates by prompt_item_id.

        With ``replace=True`` the import also removes every row that is not in
        the template set (the old 2536 entries and any stale Vane entries) in
        the same transaction as the upserts.
        """
        payload = load_vane_workshop_catalog()
        source = payload.get("source") if isinstance(payload.get("source"), dict) else {}
        source_commit = _clean(source.get("commit"), limit=80)
        raw_items = payload.get("items") or []
        now = beijing_now_str()
        prepared: list[dict[str, Any]] = []
        seen: set[str] = set()
        for index, item in enumerate(raw_items):
            if not isinstance(item, dict):
                raise WorkshopError("Vane 模板条目格式无效")
            prompt_item_id = _clean(item.get("prompt_item_id"), limit=200)
            if prompt_item_id in seen:
                raise WorkshopError(f"Vane 模板 prompt_item_id 重复：{prompt_item_id}")
            seen.add(prompt_item_id)
            prepared.append(self._vane_import_values(item, index=index))
        if not prepared:
            raise WorkshopError("Vane 模板列表为空")

        inserted = updated = unchanged = deleted = 0
        with self._lock:
            with self._session() as db:
                existing = {
                    str(row.prompt_item_id or ""): row
                    for row in db.execute(select(WorkshopItemModel)).scalars().all()
                }
                keep_ids = {str(values["prompt_item_id"]) for values in prepared}
                if replace:
                    for prompt_item_id, row in list(existing.items()):
                        if prompt_item_id in keep_ids:
                            continue
                        db.delete(row)
                        deleted += 1
                for values in prepared:
                    prompt_item_id = str(values["prompt_item_id"])
                    row = existing.get(prompt_item_id)
                    if row is None:
                        db.add(WorkshopItemModel(
                            **values,
                            created_at=now,
                            updated_at=now,
                            published_at=now if values.get("status") == "published" else "",
                        ))
                        inserted += 1
                        continue
                    changed = False
                    for key, value in values.items():
                        if getattr(row, key) != value:
                            setattr(row, key, value)
                            changed = True
                    if changed:
                        row.updated_at = now
                        if str(row.status or "") == "published" and not row.published_at:
                            row.published_at = now
                        updated += 1
                    else:
                        unchanged += 1
                db.commit()
                total = len(db.execute(select(WorkshopItemModel)).scalars().all())
        return {
            "source_id": _VANE_SOURCE_ID,
            "source_commit": source_commit,
            "checked": len(prepared),
            "imported": inserted,
            "inserted": inserted,
            "updated": updated,
            "unchanged": unchanged,
            "deleted": deleted,
            "total": total,
            "replace": replace,
        }

    def export_snapshot(self) -> dict[str, Any]:
        """Return every workshop row in API shape, with ids and timestamps."""
        with self._session() as db:
            rows = db.execute(
                select(WorkshopItemModel).order_by(
                    WorkshopItemModel.sort_weight.asc(), WorkshopItemModel.id.asc()
                )
            ).scalars().all()
            items = [self._dict(row) for row in rows]
        return {
            "schema_version": 1,
            "exported_at": beijing_now_str(),
            "count": len(items),
            "items": items,
        }

    def restore_snapshot(
        self,
        payload: dict[str, Any] | list[dict[str, Any]],
        *,
        replace: bool = True,
    ) -> dict[str, Any]:
        """Restore a previously exported workshop snapshot, preserving row ids/timestamps."""
        raw_items = payload.get("items") if isinstance(payload, dict) else payload
        if not isinstance(raw_items, list):
            raise WorkshopError("工坊备份格式无效：缺少 items 列表")
        prepared: list[dict[str, Any]] = []
        for index, item in enumerate(raw_items):
            if not isinstance(item, dict):
                raise WorkshopError("工坊备份条目格式无效")
            # Restore is intentionally lossless: unlike the editing endpoint it
            # does not truncate old titles/descriptions or rewrite params.
            values: dict[str, Any] = {}
            for key in (
                "prompt_item_id", "prompt_revision", "source_id", "source_name",
                "title", "type", "prompt", "description", "cover_url", "author",
                "category", "model", "size", "credit_url", "status",
                "created_at", "updated_at", "published_at",
            ):
                raw = item.get(key)
                values[key] = raw if isinstance(raw, str) else ("" if raw is None else str(raw))
            tags = item.get("tags")
            if not isinstance(tags, list):
                tags = _json_list(item.get("tags_json") if "tags" not in item else tags)
            values["tags_json"] = json.dumps(tags, ensure_ascii=False)
            refs = item.get("reference_image_urls")
            if not isinstance(refs, list):
                refs = _json_list(item.get("reference_image_urls_json") if "reference_image_urls" not in item else refs)
            values["reference_image_urls_json"] = json.dumps(refs, ensure_ascii=False)
            params = item.get("params")
            if not isinstance(params, dict):
                params = _json_dict(item.get("params_json") if "params" not in item else params)
            values["params_json"] = json.dumps(params, ensure_ascii=False)
            try:
                values["sort_weight"] = int(item.get("sort_weight") or 0)
            except (TypeError, ValueError):
                values["sort_weight"] = 0
            raw_id = item.get("id")
            if raw_id is not None:
                try:
                    values["id"] = int(raw_id)
                except (TypeError, ValueError) as exc:
                    raise WorkshopError(f"工坊备份第 {index + 1} 条 id 无效") from exc
            prepared.append(values)

        with self._lock:
            with self._session() as db:
                deleted = 0
                if replace:
                    result = db.execute(delete(WorkshopItemModel))
                    deleted = int(result.rowcount or 0)
                for values in prepared:
                    db.add(WorkshopItemModel(
                        **{
                            "created_at": "", "updated_at": "", "published_at": "",
                            **values,
                        }
                    ))
                db.commit()
                total = len(db.execute(select(WorkshopItemModel)).scalars().all())
        return {"restored": len(prepared), "deleted": deleted, "total": total, "replaced": replace}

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


def import_vane_workshop_skills(*, replace: bool = False) -> dict[str, Any]:
    """Module-level convenience wrapper for the Vane import."""
    return user_workshop_service.import_vane_workshop_skills(replace=replace)
