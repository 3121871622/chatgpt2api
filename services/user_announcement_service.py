"""Portal announcements (1.9.92)."""
from __future__ import annotations

from typing import Any

from sqlalchemy import or_, select

from services import user_portal_service as portal
from services.storage.user_center_models import UserAnnouncementModel
from utils.timezone import beijing_now, beijing_now_str, parse_to_beijing_naive

TONES = ("info", "success", "warning")


class AnnouncementError(ValueError):
    pass


def _clean(value: object) -> str:
    return str(value or "").strip()


def _is_live(row: UserAnnouncementModel, now: Any) -> bool:
    for value, future_required in ((row.starts_at, False), (row.expires_at, True)):
        raw = _clean(value)
        if not raw:
            continue
        parsed = parse_to_beijing_naive(raw)
        if parsed is None:
            continue
        if future_required and parsed <= now:
            return False
        if not future_required and parsed > now:
            return False
    return True


class UserAnnouncementService:
    @staticmethod
    def _dict(row: UserAnnouncementModel) -> dict[str, Any]:
        return {
            "id": int(row.id or 0),
            "title": str(row.title or ""),
            "body": str(row.body or ""),
            "tone": str(row.tone or "info"),
            "enabled": bool(row.enabled),
            "pinned": bool(row.pinned),
            "starts_at": str(row.starts_at or ""),
            "expires_at": str(row.expires_at or ""),
            "created_at": str(row.created_at or ""),
            "updated_at": str(row.updated_at or ""),
        }

    def list_admin(self) -> list[dict[str, Any]]:
        with portal.user_portal_service.Session() as session:
            rows = session.execute(
                select(UserAnnouncementModel).order_by(
                    UserAnnouncementModel.pinned.desc(),
                    UserAnnouncementModel.updated_at.desc(),
                    UserAnnouncementModel.id.desc(),
                )
            ).scalars().all()
            return [self._dict(row) for row in rows]

    def list_public(self) -> list[dict[str, Any]]:
        now = beijing_now().replace(tzinfo=None)
        with portal.user_portal_service.Session() as session:
            rows = session.execute(
                select(UserAnnouncementModel).where(UserAnnouncementModel.enabled.is_(True))
                .order_by(
                    UserAnnouncementModel.pinned.desc(),
                    UserAnnouncementModel.updated_at.desc(),
                    UserAnnouncementModel.id.desc(),
                )
            ).scalars().all()
            return [self._dict(row) for row in rows if _is_live(row, now)]

    @staticmethod
    def _validate(data: Any) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise AnnouncementError("公告内容格式无效")
        title = _clean(data.get("title"))[:200]
        body = _clean(data.get("body"))[:10000]
        if not title:
            raise AnnouncementError("公告标题不能为空")
        if not body:
            raise AnnouncementError("公告正文不能为空")
        tone = _clean(data.get("tone") or "info").lower()
        if tone not in TONES:
            raise AnnouncementError("公告类型只能是 info / success / warning")
        out: dict[str, Any] = {"title": title, "body": body, "tone": tone}
        for key in ("enabled", "pinned"):
            if key in data:
                out[key] = bool(data[key])
        for key in ("starts_at", "expires_at"):
            if key in data:
                value = _clean(data[key])
                if value and parse_to_beijing_naive(value) is None:
                    raise AnnouncementError("公告时间格式无效")
                out[key] = value
        if out.get("starts_at") and out.get("expires_at"):
            start = parse_to_beijing_naive(out["starts_at"])
            end = parse_to_beijing_naive(out["expires_at"])
            if start and end and end <= start:
                raise AnnouncementError("公告结束时间必须晚于开始时间")
        return out

    def create(self, data: Any) -> dict[str, Any]:
        values = self._validate(data)
        now = beijing_now_str()
        with portal.user_portal_service.Session() as session:
            row = UserAnnouncementModel(
                title=values["title"],
                body=values["body"],
                tone=values["tone"],
                enabled=values.get("enabled", True),
                pinned=values.get("pinned", False),
                starts_at=values.get("starts_at", ""),
                expires_at=values.get("expires_at", ""),
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            session.commit()
            session.refresh(row)
            return self._dict(row)

    def update(self, announcement_id: int, data: Any) -> dict[str, Any]:
        patch = self._validate(data)
        with portal.user_portal_service.Session() as session:
            row = session.get(UserAnnouncementModel, int(announcement_id))
            if row is None:
                raise AnnouncementError("公告不存在")
            for key in ("title", "body", "tone", "enabled", "pinned", "starts_at", "expires_at"):
                if key in patch:
                    setattr(row, key, patch[key])
            if not row.title or not row.body:
                raise AnnouncementError("公告标题和正文不能为空")
            row.updated_at = beijing_now_str()
            session.commit()
            session.refresh(row)
            return self._dict(row)

    def delete(self, announcement_id: int) -> dict[str, Any]:
        with portal.user_portal_service.Session() as session:
            row = session.get(UserAnnouncementModel, int(announcement_id))
            if row is None:
                raise AnnouncementError("公告不存在")
            session.delete(row)
            session.commit()
            return {"deleted": True, "id": int(announcement_id)}


user_announcement_service = UserAnnouncementService()
