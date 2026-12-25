"""Time-boxed free model promotions (1.9.93).

A promotion either covers one model (all users) or a user group (all models
visible to users in that group while the window is active). Permanent model
free is simply a model price of 0.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select

from services import user_portal_service as portal
from services.storage.user_center_models import (
    ModelPromotionModel,
    UserGroupModel,
)
from utils.timezone import beijing_now, beijing_now_str, parse_to_beijing_naive


class ModelPromotionError(ValueError):
    pass


def _clean(value: object) -> str:
    return str(value or "").strip()


def _now_naive():
    return beijing_now().replace(tzinfo=None)


def _active(row: ModelPromotionModel, now: Any = None) -> bool:
    if not bool(row.enabled):
        return False
    moment = now or _now_naive()
    for raw, is_end in ((row.starts_at, False), (row.ends_at, True)):
        value = _clean(raw)
        if not value:
            continue
        parsed = parse_to_beijing_naive(value)
        if parsed is None:
            continue
        if is_end and parsed <= moment:
            return False
        if not is_end and parsed > moment:
            return False
    return True


def active_promotion_for(session: Any, group_id: int | None, model: str) -> ModelPromotionModel | None:
    """Return the best matching active promotion for one user-group/model pair.

    Model-specific promotions win over group-wide promotions; a newer row wins
    within the same scope.
    """
    now = _now_naive()
    rows = session.execute(
        select(ModelPromotionModel)
        .where(ModelPromotionModel.enabled.is_(True))
        .order_by(ModelPromotionModel.id.desc())
    ).scalars().all()
    model_name = _clean(model)
    best: ModelPromotionModel | None = None
    for row in rows:
        if not _active(row, now):
            continue
        scope = _clean(row.scope_type)
        if scope == "model" and _clean(row.model) == model_name:
            if best is None or _clean(best.scope_type) != "model":
                best = row
        elif scope == "group" and group_id is not None and row.group_id == int(group_id):
            if best is None:
                best = row
    return best


class ModelPromotionService:
    @staticmethod
    def _dict(row: ModelPromotionModel) -> dict[str, Any]:
        return {
            "id": int(row.id or 0),
            "name": str(row.name or ""),
            "description": str(row.description or ""),
            "scope_type": str(row.scope_type or "model"),
            "model": str(row.model or ""),
            "group_id": int(row.group_id) if row.group_id is not None else None,
            "enabled": bool(row.enabled),
            "starts_at": str(row.starts_at or ""),
            "ends_at": str(row.ends_at or ""),
            "active": _active(row),
            "created_at": str(row.created_at or ""),
            "updated_at": str(row.updated_at or ""),
        }

    def list_all(self) -> list[dict[str, Any]]:
        with portal.user_portal_service.Session() as db:
            rows = db.execute(
                select(ModelPromotionModel).order_by(
                    ModelPromotionModel.enabled.desc(), ModelPromotionModel.id.desc()
                )
            ).scalars().all()
            items = []
            groups = {
                int(g.id): g
                for g in db.execute(select(UserGroupModel)).scalars().all()
            }
            for row in rows:
                item = self._dict(row)
                group = groups.get(int(row.group_id)) if row.group_id is not None else None
                item["group_name"] = group.name if group is not None else ""
                item["group_code"] = group.code if group is not None else ""
                items.append(item)
            return items

    def _validated(self, payload: dict[str, Any], existing: ModelPromotionModel | None = None) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ModelPromotionError("活动内容格式无效")
        base = self._dict(existing) if existing is not None else {
            "name": "", "description": "", "scope_type": "model", "model": "",
            "group_id": None, "enabled": True, "starts_at": "", "ends_at": "",
        }
        name = _clean(payload.get("name", base["name"]))[:120]
        if not name:
            raise ModelPromotionError("活动名称不能为空")
        scope = _clean(payload.get("scope_type", base["scope_type"])) or "model"
        if scope not in {"model", "group"}:
            raise ModelPromotionError("活动范围只能是单个模型或整分组")
        model = _clean(payload.get("model", base["model"]))[:200] if scope == "model" else ""
        group_id = payload.get("group_id", base.get("group_id")) if scope == "group" else None
        if scope == "model" and not model:
            raise ModelPromotionError("单个模型活动必须填写模型名")
        if scope == "group" and (group_id in (None, "")):
            raise ModelPromotionError("整分组活动必须选择用户分组")
        if group_id not in (None, ""):
            try:
                group_id = int(group_id)
            except (TypeError, ValueError):
                raise ModelPromotionError("分组无效") from None
        else:
            group_id = None
        start = _clean(payload.get("starts_at", base.get("starts_at", "")))[:40]
        end = _clean(payload.get("ends_at", base.get("ends_at", "")))[:40]
        start_dt = parse_to_beijing_naive(start) if start else None
        end_dt = parse_to_beijing_naive(end) if end else None
        if start and start_dt is None:
            raise ModelPromotionError("开始时间格式无效")
        if end and end_dt is None:
            raise ModelPromotionError("结束时间格式无效")
        if start_dt and end_dt and end_dt <= start_dt:
            raise ModelPromotionError("结束时间必须晚于开始时间")
        return {
            "name": name,
            "description": _clean(payload.get("description", base.get("description", "")))[:2000],
            "scope_type": scope,
            "model": model,
            "group_id": group_id,
            "enabled": bool(payload.get("enabled", base.get("enabled", True))),
            "starts_at": start,
            "ends_at": end,
        }

    def create(self, payload: dict[str, Any]) -> dict[str, Any]:
        values = self._validated(payload)
        now = beijing_now_str()
        with portal.user_portal_service.Session() as db:
            if values["group_id"] is not None and db.get(UserGroupModel, values["group_id"]) is None:
                raise ModelPromotionError("用户分组不存在")
            row = ModelPromotionModel(**values, created_at=now, updated_at=now)
            db.add(row)
            db.commit()
            db.refresh(row)
            return self._dict(row)

    def update(self, promotion_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        with portal.user_portal_service.Session() as db:
            row = db.get(ModelPromotionModel, int(promotion_id))
            if row is None:
                raise ModelPromotionError("活动不存在")
            values = self._validated(payload, row)
            if values["group_id"] is not None and db.get(UserGroupModel, values["group_id"]) is None:
                raise ModelPromotionError("用户分组不存在")
            for key, value in values.items():
                setattr(row, key, value)
            row.updated_at = beijing_now_str()
            db.commit()
            db.refresh(row)
            return self._dict(row)

    def delete(self, promotion_id: int) -> dict[str, Any]:
        with portal.user_portal_service.Session() as db:
            row = db.get(ModelPromotionModel, int(promotion_id))
            if row is None:
                raise ModelPromotionError("活动不存在")
            db.delete(row)
            db.commit()
        return {"deleted": True, "id": int(promotion_id)}


model_promotion_service = ModelPromotionService()
