"""Admin audit trail for the user-center domain (1.9.92)."""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import or_, select

from services import user_portal_service as portal
from services.storage.user_center_models import UserAuditLogModel
from utils.log import logger
from utils.timezone import beijing_now_str


class UserAuditService:
    @staticmethod
    def _dict(row: UserAuditLogModel) -> dict[str, Any]:
        detail: Any = {}
        try:
            detail = json.loads(row.detail or "{}")
        except (TypeError, ValueError):
            detail = {}
        return {
            "id": int(row.id or 0),
            "actor_id": str(row.actor_id or ""),
            "actor_label": str(row.actor_label or ""),
            "action": str(row.action or ""),
            "target_type": str(row.target_type or ""),
            "target_id": str(row.target_id or ""),
            "summary": str(row.summary or ""),
            "detail": detail,
            "ip": str(row.ip or ""),
            "created_at": str(row.created_at or ""),
        }

    def record(
        self,
        actor: dict[str, Any] | None,
        action: str,
        *,
        target_type: str = "",
        target_id: str = "",
        summary: str = "",
        detail: Any = None,
        ip: str = "",
    ) -> None:
        """Best-effort audit write; an audit failure must never break the action."""
        try:
            actor = actor if isinstance(actor, dict) else {}
            label = str(
                actor.get("email")
                or actor.get("name")
                or actor.get("username")
                or actor.get("role")
                or "admin"
            )
            try:
                encoded_detail = json.dumps(detail or {}, ensure_ascii=False, default=str)[:10000]
            except Exception:
                encoded_detail = "{}"
            with portal.user_portal_service.Session() as session:
                session.add(
                    UserAuditLogModel(
                        actor_id=str(actor.get("id") or "")[:64],
                        actor_label=label[:160],
                        action=str(action or "")[:80],
                        target_type=str(target_type or "")[:64],
                        target_id=str(target_id or "")[:160],
                        summary=str(summary or "")[:500],
                        detail=encoded_detail,
                        ip=str(ip or "")[:80],
                        created_at=beijing_now_str(),
                    )
                )
                session.commit()
        except Exception as exc:  # pragma: no cover - defensive path
            try:
                logger.warning(
                    {"event": "user_audit_write_failed", "action": action, "error": str(exc)[:200]}
                )
            except Exception:
                pass

    def list_logs(
        self,
        *,
        query: str = "",
        action: str = "",
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit or 200), 500))
        with portal.user_portal_service.Session() as session:
            stmt = select(UserAuditLogModel)
            if query:
                pattern = f"%{str(query).strip()}%"
                stmt = stmt.where(
                    or_(
                        UserAuditLogModel.summary.ilike(pattern),
                        UserAuditLogModel.action.ilike(pattern),
                        UserAuditLogModel.actor_label.ilike(pattern),
                        UserAuditLogModel.target_id.ilike(pattern),
                    )
                )
            if action:
                stmt = stmt.where(UserAuditLogModel.action == str(action))
            rows = session.execute(
                stmt.order_by(UserAuditLogModel.id.desc()).limit(safe_limit)
            ).scalars().all()
            return [self._dict(row) for row in rows]

    def list_user_logs(self, user_id: object, *, limit: int = 100) -> list[dict[str, Any]]:
        """Audit trail visible to a portal user: own actions and actions targeting them."""
        key = str(user_id or "").strip()
        safe_limit = max(1, min(int(limit or 100), 200))
        if not key:
            return []
        with portal.user_portal_service.Session() as session:
            rows = session.execute(
                select(UserAuditLogModel)
                .where(
                    or_(
                        UserAuditLogModel.actor_id == key,
                        UserAuditLogModel.target_id == key,
                    )
                )
                .order_by(UserAuditLogModel.id.desc())
                .limit(safe_limit)
            ).scalars().all()
            return [self._dict(row) for row in rows]


user_audit_service = UserAuditService()
