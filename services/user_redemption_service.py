"""Redemption codes for the user wallet (1.9.92)."""
from __future__ import annotations

import secrets
import threading
from typing import Any

from sqlalchemy import select

from services.storage.user_center_models import (
    UserAccountModel,
    UserRedemptionModel,
    UserWalletLedgerModel,
)
from services.user_billing_service import (
    BillingError,
    NotFoundError,
    UserBillingService,
    user_billing_service,
)
from utils.timezone import beijing_now, beijing_now_str, parse_to_beijing_naive


class RedemptionError(ValueError):
    pass


def _clean(value: object) -> str:
    return str(value or "").strip()


def _code_text(value: object) -> str:
    return "".join(ch for ch in _clean(value).upper() if ch.isalnum() or ch in "-_")


class UserRedemptionService:
    def __init__(self, billing: UserBillingService | None = None) -> None:
        self._billing = billing or user_billing_service
        self._lock = threading.RLock()

    @staticmethod
    def _dict(row: UserRedemptionModel, *, email: str = "") -> dict[str, Any]:
        return {
            "id": int(row.id or 0),
            "code": str(row.code or ""),
            "name": str(row.name or ""),
            "amount_cents": int(row.amount_cents or 0),
            "enabled": bool(row.enabled),
            "used": bool(row.used_by_user_id),
            "used_by_user_id": str(row.used_by_user_id or ""),
            "used_by_email": email,
            "used_at": str(row.used_at or ""),
            "expires_at": str(row.expires_at or ""),
            "created_at": str(row.created_at or ""),
            "updated_at": str(row.updated_at or ""),
        }

    @staticmethod
    def _expired(value: object) -> bool:
        if not _clean(value):
            return False
        parsed = parse_to_beijing_naive(value)
        return parsed is not None and parsed <= beijing_now().replace(tzinfo=None)

    def list_codes(self, *, limit: int = 200) -> list[dict[str, Any]]:
        with self._billing.Session() as session:
            rows = session.execute(
                select(UserRedemptionModel)
                .order_by(UserRedemptionModel.id.desc())
                .limit(max(1, min(int(limit or 200), 500)))
            ).scalars().all()
            used_ids = [row.used_by_user_id for row in rows if row.used_by_user_id]
            emails = {
                user.id: user.email
                for user in session.execute(
                    select(UserAccountModel).where(UserAccountModel.id.in_(used_ids))
                ).scalars().all()
            } if used_ids else {}
            return [self._dict(row, email=emails.get(row.used_by_user_id, "")) for row in rows]

    def create_codes(
        self,
        *,
        amount_cents: int,
        count: int = 1,
        name: str = "",
        expires_at: str = "",
        code: str = "",
    ) -> list[dict[str, Any]]:
        try:
            amount = int(amount_cents)
        except (TypeError, ValueError):
            raise RedemptionError("兑换金额必须是整数分") from None
        if amount <= 0 or amount > 100_000_000:
            raise RedemptionError("兑换金额必须大于 0 且不超过 1000000 元")
        count = max(1, min(int(count or 1), 100))
        expiry = _clean(expires_at)
        if expiry and parse_to_beijing_naive(expiry) is None:
            raise RedemptionError("过期时间格式无效")
        if code and count > 1:
            raise RedemptionError("指定单个兑换码时 count 必须为 1")
        now = beijing_now_str()
        created: list[dict[str, Any]] = []
        with self._lock:
            with self._billing._write() as session:
                for index in range(count):
                    raw = _code_text(code) if code else f"QM{secrets.token_hex(8).upper()}"
                    if not raw or len(raw) > 64:
                        raise RedemptionError("兑换码格式无效")
                    existing = session.execute(
                        select(UserRedemptionModel).where(UserRedemptionModel.code == raw)
                    ).scalar_one_or_none()
                    if existing is not None:
                        if code:
                            raise RedemptionError("该兑换码已存在")
                        raw = f"QM{secrets.token_hex(8).upper()}"
                    row = UserRedemptionModel(
                        code=raw,
                        name=_clean(name)[:120],
                        amount_cents=amount,
                        enabled=True,
                        used_by_user_id="",
                        used_at="",
                        expires_at=expiry,
                        created_at=now,
                        updated_at=now,
                    )
                    session.add(row)
                    session.flush()
                    created.append(self._dict(row))
        return created

    def set_enabled(self, code_id: int, enabled: bool) -> dict[str, Any]:
        with self._billing._write() as session:
            row = session.get(UserRedemptionModel, int(code_id))
            if row is None:
                raise NotFoundError("兑换码不存在")
            if row.used_by_user_id:
                raise RedemptionError("已使用的兑换码不能改变状态")
            row.enabled = bool(enabled)
            row.updated_at = beijing_now_str()
            session.flush()
            return self._dict(row)

    def delete_code(self, code_id: int) -> dict[str, Any]:
        with self._billing._write() as session:
            row = session.get(UserRedemptionModel, int(code_id))
            if row is None:
                raise NotFoundError("兑换码不存在")
            session.delete(row)
            return {"deleted": True, "id": int(code_id)}

    def redeem(self, user_id: str, raw_code: object) -> dict[str, Any]:
        code = _code_text(raw_code)
        if not code:
            raise RedemptionError("请输入兑换码")
        billing = self._billing
        with self._lock:
            with billing._write() as session:
                row = session.execute(
                    select(UserRedemptionModel)
                    .where(UserRedemptionModel.code == code)
                    .with_for_update()
                ).scalar_one_or_none()
                if row is None:
                    raise RedemptionError("兑换码不存在")
                if not row.enabled:
                    raise RedemptionError("兑换码已停用")
                if row.used_by_user_id:
                    raise RedemptionError("兑换码已被使用")
                if self._expired(row.expires_at):
                    raise RedemptionError("兑换码已过期")
                user = billing._get_user(session, str(user_id))
                wallet = billing._get_wallet_locked(session, user.id)
                amount = int(row.amount_cents or 0)
                if amount <= 0:
                    raise RedemptionError("兑换码金额无效")
                now = beijing_now_str()
                row.used_by_user_id = user.id
                row.used_at = now
                row.updated_at = now
                wallet.balance_cents = int(wallet.balance_cents or 0) + amount
                wallet.updated_at = now
                entry = billing._append_ledger(
                    session,
                    user_id=user.id,
                    kind="redemption",
                    amount_cents=amount,
                    balance_after_cents=wallet.balance_cents,
                    idempotency_key=f"redemption:{row.id}",
                    description=f"兑换码充值 · 订单号 {row.code}",
                    ref_type="redemption",
                    ref_id=str(row.id),
                )
                session.flush()
                return {
                    "amount_cents": amount,
                    "balance_cents": int(wallet.balance_cents),
                    "redemption": self._dict(row, email=user.email),
                    "ledger": billing._ledger_dict(entry),
                }


user_redemption_service = UserRedemptionService()
