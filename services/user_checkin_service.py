"""Daily check-in rewards for the user portal (new-api parity, 1.9.96).

A single wallet-ledger idempotency key per user and Beijing calendar day makes
the reward exactly-once, while the existing ``kind=checkin`` ledger entry
documents it in the user's normal balance history.
"""
from __future__ import annotations

import secrets
import threading
from typing import Any

from sqlalchemy import select

from services import user_portal_service as portal
from services.storage.user_center_models import UserWalletLedgerModel
from services.user_billing_service import BillingError, user_billing_service
from utils.timezone import beijing_now


class CheckinError(ValueError):
    pass


class UserCheckinService:
    def __init__(self) -> None:
        self._lock = threading.RLock()

    @staticmethod
    def _today() -> str:
        return beijing_now().strftime("%Y-%m-%d")

    @staticmethod
    def _key(user_id: str, day: str) -> str:
        return f"checkin:{user_id}:{day}"

    def _existing(self, user_id: str, day: str) -> UserWalletLedgerModel | None:
        with user_billing_service.Session() as db:
            return db.execute(
                select(UserWalletLedgerModel)
                .where(UserWalletLedgerModel.idempotency_key == self._key(user_id, day))
                .limit(1)
            ).scalars().first()

    def status(self, user_id: object) -> dict[str, Any]:
        settings = portal.user_portal_service.settings()
        day = self._today()
        existing = self._existing(str(user_id), day)
        return {
            "enabled": bool(settings.get("checkin_enabled")),
            "checked_in": existing is not None,
            "reward_cents": int(existing.amount_cents or 0) if existing is not None else 0,
            "reward_min_cents": int(settings.get("checkin_reward_min_cents") or 0),
            "reward_max_cents": int(settings.get("checkin_reward_max_cents") or 0),
            "date": day,
        }

    def checkin(self, user_id: object) -> dict[str, Any]:
        settings = portal.user_portal_service.settings()
        if not settings.get("checkin_enabled"):
            raise CheckinError("每日签到暂未开启")
        low = int(settings.get("checkin_reward_min_cents") or 0)
        high = int(settings.get("checkin_reward_max_cents") or 0)
        if high <= 0 or low > high:
            raise CheckinError("每日签到奖励范围未正确配置")
        uid = str(user_id or "").strip()
        if not uid:
            raise CheckinError("用户不存在")
        day = self._today()
        with self._lock:
            existing = self._existing(uid, day)
            if existing is not None:
                return {**self.status(uid), "already_checked_in": True}
            reward = low if low == high else secrets.randbelow(high - low + 1) + low
            try:
                result = user_billing_service.adjust_balance(
                    uid,
                    reward,
                    note=f"每日签到奖励（{day}）",
                    idempotency_key=self._key(uid, day),
                    kind="checkin",
                    ref_type="checkin",
                    ref_id=day,
                )
            except BillingError as exc:
                raise CheckinError(str(exc)) from exc
        return {
            **self.status(uid),
            "checked_in": True,
            "reward_cents": int(result.get("amount_cents") or 0),
            "balance_cents": int(result.get("balance_cents") or 0),
            "already_checked_in": False,
        }


user_checkin_service = UserCheckinService()
