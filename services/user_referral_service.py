"""User referral / invite rewards (1.9.100).

An invite code is a lazily-created short code bound to one portal user.  New
registrations may carry a referral code; when the account is active the
configured inviter and invitee rewards are written to the wallet through the
normal idempotent ledger.  All reward amounts are snapshotted on the referral
row so later admin setting changes never rewrite historical rewards.
"""
from __future__ import annotations

import secrets
import threading
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from services import user_portal_service as portal
from services.storage.user_center_models import (
    UserAccountModel,
    UserReferralCodeModel,
    UserReferralModel,
)
from services.user_billing_service import BillingError, user_billing_service
from utils.log import logger
from utils.timezone import beijing_now_str


class ReferralError(ValueError):
    """User-facing referral validation error."""


_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_CODE_LENGTH = 8


def _clean(value: object) -> str:
    return str(value or "").strip()


def normalize_referral_code(value: object) -> str:
    return "".join(str(value or "").split()).upper()[:64]


def mask_email(value: object) -> str:
    email = _clean(value)
    local, sep, domain = email.partition("@")
    if not sep:
        return "已注销用户"
    if not local:
        return f"***@{domain}"
    if len(local) == 1:
        return f"{local}***@{domain}"
    return f"{local[:2]}***@{domain}"


class UserReferralService:
    def __init__(self) -> None:
        self._lock = threading.RLock()

    @staticmethod
    def _session():
        return portal.user_portal_service.Session()

    def ensure_code(self, user_id: object) -> str:
        uid = _clean(user_id)
        if not uid:
            raise ReferralError("用户不存在")
        with self._lock:
            with self._session() as db:
                row = db.get(UserReferralCodeModel, uid)
                if row is not None:
                    return str(row.code)
                if db.get(UserAccountModel, uid) is None:
                    raise ReferralError("用户不存在")
                for _ in range(16):
                    code = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(_CODE_LENGTH))
                    exists = db.scalar(
                        select(UserReferralCodeModel.user_id).where(
                            UserReferralCodeModel.code == code
                        )
                    )
                    if exists is not None:
                        continue
                    db.add(UserReferralCodeModel(user_id=uid, code=code, created_at=beijing_now_str()))
                    try:
                        db.commit()
                        return code
                    except IntegrityError:
                        db.rollback()
                        continue
                raise ReferralError("邀请码生成失败，请稍后重试")

    def resolve_inviter(self, raw_code: object) -> dict[str, Any] | None:
        """Return the active inviter behind a code, or None."""
        settings = portal.user_portal_service.settings()
        if not settings.get("invite_enabled"):
            return None
        code = normalize_referral_code(raw_code)
        if not code:
            return None
        with self._session() as db:
            row = db.scalar(select(UserReferralCodeModel).where(UserReferralCodeModel.code == code))
            if row is None:
                return None
            inviter = db.get(UserAccountModel, str(row.user_id or ""))
            if inviter is None or str(inviter.status or "") != "active":
                return None
            return {
                "id": str(inviter.id),
                "email": str(inviter.email or ""),
                "display_name": str(inviter.display_name or ""),
            }

    def record_registration(
        self,
        inviter_user_id: object,
        invitee_user_id: object,
        *,
        invite_code: str = "",
    ) -> dict[str, Any] | None:
        """Persist the referral and, when the new account is active, reward it.

        Called once after account creation.  Safe to call twice: the unique
        invitee constraint returns the existing row instead of double paying.
        """
        inviter_id = _clean(inviter_user_id)
        invitee_id = _clean(invitee_user_id)
        if not inviter_id or not invitee_id or inviter_id == invitee_id:
            return None
        settings = portal.user_portal_service.settings()
        if not settings.get("invite_enabled"):
            return None
        with self._lock:
            with self._session() as db:
                existing = db.scalar(
                    select(UserReferralModel).where(UserReferralModel.invitee_user_id == invitee_id)
                )
                if existing is not None:
                    return self._row_dict(existing)
                inviter = db.get(UserAccountModel, inviter_id)
                invitee = db.get(UserAccountModel, invitee_id)
                if inviter is None or invitee is None:
                    return None
                inviter_reward = max(0, int(settings.get("invite_reward_inviter_cents") or 0))
                invitee_reward = max(0, int(settings.get("invite_reward_invitee_cents") or 0))
                active = str(invitee.status or "") == "active"
                row = UserReferralModel(
                    inviter_user_id=inviter_id,
                    invitee_user_id=invitee_id,
                    invite_code=normalize_referral_code(invite_code),
                    status="rewarded" if active and (inviter_reward or invitee_reward) else (
                        "registered" if active else "pending"
                    ),
                    reward_inviter_cents=inviter_reward,
                    reward_invitee_cents=invitee_reward,
                    created_at=beijing_now_str(),
                    rewarded_at="",
                )
                db.add(row)
                try:
                    db.commit()
                    db.refresh(row)
                except IntegrityError:
                    db.rollback()
                    existing = db.scalar(
                        select(UserReferralModel).where(UserReferralModel.invitee_user_id == invitee_id)
                    )
                    return self._row_dict(existing) if existing is not None else None
                result = self._row_dict(row)
            if result["status"] == "rewarded":
                self._issue_rewards(int(result["id"]))
                with self._session() as db:
                    fresh = db.get(UserReferralModel, int(result["id"]))
                    return self._row_dict(fresh) if fresh is not None else result
            return result

    @staticmethod
    def _row_dict(row: UserReferralModel) -> dict[str, Any]:
        return {
            "id": int(row.id),
            "inviter_user_id": str(row.inviter_user_id or ""),
            "invitee_user_id": str(row.invitee_user_id or ""),
            "invite_code": str(row.invite_code or ""),
            "status": str(row.status or ""),
            "reward_inviter_cents": int(row.reward_inviter_cents or 0),
            "reward_invitee_cents": int(row.reward_invitee_cents or 0),
            "created_at": str(row.created_at or ""),
            "rewarded_at": str(row.rewarded_at or ""),
        }

    def _issue_rewards(self, referral_id: int) -> None:
        """Issue idempotent wallet ledger credits for one active referral."""
        with self._lock:
            with self._session() as db:
                row = db.get(UserReferralModel, int(referral_id))
                if row is None or str(row.status or "") != "rewarded":
                    return
                inviter_id = str(row.inviter_user_id or "")
                invitee_id = str(row.invitee_user_id or "")
                inviter_reward = max(0, int(row.reward_inviter_cents or 0))
                invitee_reward = max(0, int(row.reward_invitee_cents or 0))
            if inviter_reward > 0:
                try:
                    user_billing_service.adjust_balance(
                        inviter_id,
                        inviter_reward,
                        note="邀请新用户注册奖励",
                        idempotency_key=f"referral:{invitee_id}:inviter",
                        kind="referral",
                        ref_type="referral",
                        ref_id=invitee_id,
                    )
                except Exception as exc:  # best effort; ledger retry is idempotent
                    logger.warning("user_referral_inviter_reward_failed: %s", str(exc)[:300])
            if invitee_reward > 0:
                try:
                    user_billing_service.adjust_balance(
                        invitee_id,
                        invitee_reward,
                        note="使用邀请码注册奖励",
                        idempotency_key=f"referral:{invitee_id}:invitee",
                        kind="referral",
                        ref_type="referral",
                        ref_id=invitee_id,
                    )
                except Exception as exc:
                    logger.warning("user_referral_invitee_reward_failed: %s", str(exc)[:300])
            with self._session() as db:
                fresh = db.get(UserReferralModel, int(referral_id))
                if fresh is not None and not fresh.rewarded_at:
                    fresh.rewarded_at = beijing_now_str()
                    try:
                        db.commit()
                    except Exception:
                        db.rollback()

    def user_center(self, user_id: object) -> dict[str, Any]:
        uid = _clean(user_id)
        settings = portal.user_portal_service.settings()
        code = self.ensure_code(uid)
        with self._session() as db:
            rows = db.execute(
                select(UserReferralModel)
                .where(UserReferralModel.inviter_user_id == uid)
                .order_by(UserReferralModel.id.desc())
            ).scalars().all()
            invitee_ids = [str(row.invitee_user_id or "") for row in rows]
            users: dict[str, UserAccountModel] = {}
            if invitee_ids:
                for account in db.execute(
                    select(UserAccountModel).where(UserAccountModel.id.in_(invitee_ids))
                ).scalars().all():
                    users[str(account.id)] = account
            items: list[dict[str, Any]] = []
            for row in rows[:100]:
                invitee = users.get(str(row.invitee_user_id or ""))
                items.append({
                    "id": int(row.id),
                    "invitee_label": mask_email(invitee.email if invitee is not None else ""),
                    "invitee_display_name": str(invitee.display_name or "") if invitee is not None else "",
                    "status": str(row.status or ""),
                    "reward_inviter_cents": int(row.reward_inviter_cents or 0),
                    "created_at": str(row.created_at or ""),
                    "rewarded_at": str(row.rewarded_at or ""),
                })
        rewarded_count = sum(1 for row in rows if str(row.status or "") == "rewarded")
        return {
            "enabled": bool(settings.get("invite_enabled")),
            "code": code,
            "reward_inviter_cents": int(settings.get("invite_reward_inviter_cents") or 0),
            "reward_invitee_cents": int(settings.get("invite_reward_invitee_cents") or 0),
            "invited_count": len(rows),
            "rewarded_count": rewarded_count,
            "pending_count": len(rows) - rewarded_count,
            "total_reward_cents": sum(
                int(row.reward_inviter_cents or 0) for row in rows
                if str(row.status or "") == "rewarded"
            ),
            "items": items,
        }

    def admin_overview(self, *, limit: int = 100, offset: int = 0, search: str = "") -> dict[str, Any]:
        safe_limit = max(1, min(int(limit), 200))
        safe_offset = max(0, int(offset))
        needle = _clean(search).lower()
        with self._session() as db:
            rows = db.execute(
                select(UserReferralModel).order_by(UserReferralModel.id.desc())
            ).scalars().all()
            user_ids = sorted((
                {str(row.inviter_user_id or "") for row in rows}
                | {str(row.invitee_user_id or "") for row in rows}
            ) - {""})
            accounts: dict[str, UserAccountModel] = {}
            if user_ids:
                for account in db.execute(
                    select(UserAccountModel).where(UserAccountModel.id.in_(user_ids))
                ).scalars().all():
                    accounts[str(account.id)] = account
            items: list[dict[str, Any]] = []
            for row in rows:
                inviter = accounts.get(str(row.inviter_user_id or ""))
                invitee = accounts.get(str(row.invitee_user_id or ""))
                item = {
                    "id": int(row.id),
                    "inviter": {
                        "id": str(row.inviter_user_id or ""),
                        "email": str(inviter.email or "") if inviter is not None else "",
                        "display_name": str(inviter.display_name or "") if inviter is not None else "",
                    },
                    "invitee": {
                        "id": str(row.invitee_user_id or ""),
                        "email": str(invitee.email or "") if invitee is not None else "",
                        "display_name": str(invitee.display_name or "") if invitee is not None else "",
                    },
                    "invite_code": str(row.invite_code or ""),
                    "status": str(row.status or ""),
                    "reward_inviter_cents": int(row.reward_inviter_cents or 0),
                    "reward_invitee_cents": int(row.reward_invitee_cents or 0),
                    "created_at": str(row.created_at or ""),
                    "rewarded_at": str(row.rewarded_at or ""),
                }
                if needle:
                    hay = " ".join((
                        item["inviter"]["email"], item["inviter"]["display_name"],
                        item["invitee"]["email"], item["invitee"]["display_name"], item["invite_code"],
                    )).lower()
                    if needle not in hay:
                        continue
                items.append(item)
        total = len(items)
        settings = portal.user_portal_service.settings()
        return {
            "items": items[safe_offset:safe_offset + safe_limit],
            "total": total,
            "limit": safe_limit,
            "offset": safe_offset,
            "stats": {
                "invite_enabled": bool(settings.get("invite_enabled")),
                "reward_inviter_cents": int(settings.get("invite_reward_inviter_cents") or 0),
                "reward_invitee_cents": int(settings.get("invite_reward_invitee_cents") or 0),
                "total": total,
                "rewarded": sum(1 for item in items if item["status"] == "rewarded"),
                "total_reward_inviter_cents": sum(
                    item["reward_inviter_cents"] for item in items if item["status"] == "rewarded"
                ),
            },
        }


user_referral_service = UserReferralService()
