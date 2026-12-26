"""User-center wallet, pricing, usage billing, plans and recharge orders.

This module owns the money-adjacent state for the portal MVP.  It uses the
shared SQLAlchemy models in ``services/storage/user_center_models.py`` and
never edits existing ``auth_keys`` rows: an owner-bound user API key carries
``owner_user_id`` in its identity (added by api/support.py) and is charged
here; admin keys and legacy user keys without an owner are never charged.

All amounts are integer cents (``*_cents``).  Token prices are per 1,000,000
tokens (1M); image prices are per delivered image; video per video and
video_second per second.  The default price is 10 cents (0.10 CNY) for every
currently listed model.

Idempotency is anchored on ``portal_user_billing_records.call_id`` (unique)
and on unique wallet-ledger idempotency keys.  The charge path may be called
twice for the same call (e.g. retry of the log write); the second call only
returns the existing record.
"""
from __future__ import annotations

import math
import re
import secrets
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Any, Iterable, Mapping

from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import sessionmaker

from services.application_database import initialize_application_database, resolve_database_url
from services.storage.user_center_models import (
    UserAccountModel,
    UserBillingRecordModel,
    UserGroupModel,
    UserGroupSpecialRateModel,
    UserGroupTopupRateModel,
    UserKeyQuotaUsageModel,
    UserRateOverrideModel,
    UserRedemptionModel,
    UserModelPriceModel,
    UserPlanModel,
    UserRechargeOrderModel,
    UserSessionModel,
    UserSubscriptionModel,
    UserWalletLedgerModel,
    UserWalletModel,
)
from utils.log import logger
from utils.timezone import DATETIME_FORMAT, beijing_now, beijing_now_str

PRICING_UNITS = ("token", "image", "video", "video_second")
DEFAULT_PRICE_CENTS = 10
DEFAULT_UNIT = "token"
VALID_USER_STATUSES = ("active", "disabled", "pending")
ORDER_STATUSES = ("pending", "paid", "canceled", "expired")
PLAN_DISCOUNT_BP = 10000
_GROUP_CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class BillingError(ValueError):
    """Generic validation/state error the API maps to HTTP 400."""

    code = "billing_error"


class InsufficientBalanceError(BillingError):
    code = "insufficient_balance"


class ConflictError(BillingError):
    code = "billing_conflict"


class NotFoundError(LookupError):
    """Missing user/plan/order; the API maps it to HTTP 404."""


def _now() -> str:
    return beijing_now_str()


def _dt(value: object) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.strptime(raw, DATETIME_FORMAT)
    except ValueError:
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00")).replace(tzinfo=None)
        except ValueError:
            return None
    return parsed


def _fmt(dt: datetime) -> str:
    return dt.strftime(DATETIME_FORMAT)


def _int(value: object, default: int = 0) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def _clean(value: object) -> str:
    return str(value or "").strip()


def _ceil_div(numerator: int, denominator: int) -> int:
    if numerator <= 0:
        return 0
    return (int(numerator) + int(denominator) - 1) // int(denominator)


def _money(cents: int) -> str:
    return f"{int(cents) / 100:.2f} 元"


def _normalize_allowed_models(value: object) -> str:
    """Accept a comma-separated string or an iterable; store a clean CSV."""
    if value is None:
        return ""
    if isinstance(value, str):
        parts = re.split(r"[\n,]+", value)
    elif isinstance(value, (list, tuple, set)):
        parts = [str(item) for item in value]
    else:
        raise BillingError("allowed_models 必须是数组或逗号分隔字符串")
    cleaned: list[str] = []
    seen: set[str] = set()
    for part in parts:
        name = str(part or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        cleaned.append(name)
    return ",".join(cleaned)


def _allowed_models_list(value: object) -> list[str]:
    return [item.strip() for item in str(value or "").split(",") if item.strip()]


def _auto_unit(model: str, image_models: Iterable[str] | None = None) -> str:
    """image model -> image; name containing video -> video_second; else token."""
    name = _clean(model)
    if image_models is not None and name in set(image_models):
        return "image"
    try:
        from utils.helper import is_supported_image_model

        if is_supported_image_model(name):
            return "image"
    except Exception:
        pass
    lower = name.lower()
    if "image" in lower or any(hint in lower for hint in ("seedream", "nano-banana", "midjourney", "ideogram", "recraft", "dall-e", "dalle", "flux")):
        return "image"
    if "video" in lower or "seedance" in lower:
        return "video_second"
    return "token"


class UserBillingService:
    def __init__(self, database_url: str | None = None) -> None:
        self.database_url = database_url or resolve_database_url()
        self.engine = initialize_application_database(self.database_url)
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)
        self._charge_lock = threading.Lock()

    # ------------------------------------------------------------------
    # transaction helpers
    # ------------------------------------------------------------------
    @contextmanager
    def _write(self):
        session = self.Session()
        try:
            if self.engine.dialect.name == "sqlite":
                session.execute(text("BEGIN IMMEDIATE"))
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def _get_user(self, session, user_id: str) -> UserAccountModel:
        user = session.get(UserAccountModel, user_id)
        if user is None:
            raise NotFoundError("用户不存在")
        return user

    def _get_wallet_locked(self, session, user_id: str) -> UserWalletModel:
        wallet = (
            session.execute(
                select(UserWalletModel).where(UserWalletModel.user_id == user_id).with_for_update()
            ).scalar_one_or_none()
        )
        if wallet is None:
            wallet = UserWalletModel(
                user_id=user_id, balance_cents=0, held_cents=0, updated_at=_now()
            )
            session.add(wallet)
            session.flush()
        return wallet

    def _append_ledger(
        self,
        session,
        *,
        user_id: str,
        kind: str,
        amount_cents: int,
        balance_after_cents: int,
        idempotency_key: str,
        description: str,
        ref_type: str = "",
        ref_id: str = "",
    ) -> UserWalletLedgerModel:
        entry = UserWalletLedgerModel(
            user_id=user_id,
            kind=kind,
            amount_cents=int(amount_cents),
            balance_after_cents=int(balance_after_cents),
            idempotency_key=str(idempotency_key),
            description=str(description or "")[:500],
            ref_type=str(ref_type or "")[:32],
            ref_id=str(ref_id or "")[:128],
            created_at=_now(),
        )
        session.add(entry)
        session.flush()
        return entry

    # ------------------------------------------------------------------
    # row -> dict
    # ------------------------------------------------------------------
    @staticmethod
    def _group_dict(group: UserGroupModel, user_count: int | None = None) -> dict[str, Any]:
        result = {
            "id": group.id,
            "code": group.code,
            "name": group.name,
            "description": group.description or "",
            "multiplier_bp": int(group.multiplier_bp or 10000),
            "allowed_models": _allowed_models_list(group.allowed_models),
            "enabled": bool(group.enabled),
            "is_default": bool(group.is_default),
            "created_at": group.created_at,
            "updated_at": group.updated_at,
        }
        if user_count is not None:
            result["user_count"] = int(user_count)
        return result

    @staticmethod
    def _price_dict(price: UserModelPriceModel) -> dict[str, Any]:
        return {
            "model": price.model,
            "unit": price.unit,
            "price_cents": int(price.price_cents or 0),
            "enabled": bool(price.enabled),
            "note": price.note or "",
            "updated_at": price.updated_at or "",
        }

    @staticmethod
    def _plan_dict(plan: UserPlanModel) -> dict[str, Any]:
        return {
            "id": plan.id,
            "code": plan.code,
            "name": plan.name,
            "description": plan.description or "",
            "price_cents": int(plan.price_cents or 0),
            "duration_days": int(plan.duration_days or 0),
            "discount_bp": int(plan.discount_bp or 10000),
            "included_cents": int(plan.included_cents or 0),
            "enabled": bool(plan.enabled),
            "created_at": plan.created_at,
            "updated_at": plan.updated_at,
        }

    @staticmethod
    def _subscription_dict(sub: UserSubscriptionModel, plan: UserPlanModel | None) -> dict[str, Any]:
        return {
            "id": sub.id,
            "plan_id": sub.plan_id,
            "plan_name": plan.name if plan is not None else "",
            "status": sub.status,
            "started_at": sub.started_at,
            "expires_at": sub.expires_at,
        }

    @staticmethod
    def _order_dict(order: UserRechargeOrderModel, *, user_email: str = "") -> dict[str, Any]:
        result = {
            "id": order.id,
            "user_id": order.user_id,
            "kind": order.kind,
            "plan_id": order.plan_id,
            "amount_cents": int(order.amount_cents or 0),
            "status": order.status,
            "provider": order.provider or "",
            "provider_order": order.provider_order or "",
            "provider_trade_no": order.provider_trade_no or "",
            "pay_url": order.pay_url or "",
            "created_at": order.created_at,
            "paid_at": order.paid_at,
            "expires_at": order.expires_at,
            "updated_at": order.updated_at,
        }
        if user_email:
            result["user_email"] = user_email
        return result

    @staticmethod
    def _ledger_dict(entry: UserWalletLedgerModel) -> dict[str, Any]:
        return {
            "id": entry.id,
            "user_id": entry.user_id,
            "kind": entry.kind,
            "amount_cents": int(entry.amount_cents or 0),
            "balance_after_cents": int(entry.balance_after_cents or 0),
            "idempotency_key": entry.idempotency_key,
            "description": entry.description or "",
            "ref_type": entry.ref_type or "",
            "ref_id": entry.ref_id or "",
            "created_at": entry.created_at,
        }

    @staticmethod
    def _billing_dict(record: UserBillingRecordModel) -> dict[str, Any]:
        return {
            "id": record.id,
            "call_id": record.call_id,
            "user_id": record.user_id,
            "endpoint": record.endpoint or "",
            "model": record.model or "",
            "unit": record.unit or "",
            "quantity": int(record.quantity or 0),
            "unit_price_cents": int(record.unit_price_cents or 0),
            "amount_cents": int(record.amount_cents or 0),
            "status": record.status or "",
            "description": record.description or "",
            "created_at": record.created_at or "",
        }

    # ------------------------------------------------------------------
    # groups
    # ------------------------------------------------------------------
    def _ensure_default_group(self, session) -> UserGroupModel:
        groups = session.execute(select(UserGroupModel).order_by(UserGroupModel.id.asc())).scalars().all()
        default = next((g for g in groups if g.is_default), None)
        if default is None and groups:
            default = groups[0]
            default.is_default = True
            default.updated_at = _now()
        if default is None:
            default = UserGroupModel(
                code="default",
                name="默认分组",
                description="系统默认分组",
                multiplier_bp=10000,
                allowed_models="",
                enabled=True,
                is_default=True,
                created_at=_now(),
                updated_at=_now(),
            )
            session.add(default)
            session.flush()
        return default

    def list_groups(self) -> list[dict[str, Any]]:
        with self.Session() as session:
            groups = session.execute(select(UserGroupModel).order_by(UserGroupModel.id.asc())).scalars().all()
            counts = dict(
                session.execute(
                    select(UserAccountModel.group_id, func.count(UserAccountModel.id)).group_by(
                        UserAccountModel.group_id
                    )
                ).all()
            )
            return [self._group_dict(group, counts.get(group.id, 0)) for group in groups]

    def create_group(
        self,
        *,
        code: str,
        name: str,
        description: str = "",
        multiplier_bp: int = 10000,
        allowed_models: object = None,
        enabled: bool = True,
    ) -> dict[str, Any]:
        code = _clean(code)
        name = _clean(name)
        if not code or not _GROUP_CODE_RE.fullmatch(code):
            raise BillingError("分组 code 只能包含字母、数字、点、下划线和连字符，1-64 位")
        if not name:
            raise BillingError("分组名称不能为空")
        try:
            multiplier = int(multiplier_bp)
        except (TypeError, ValueError):
            raise BillingError("multiplier_bp 必须是整数") from None
        if multiplier < 0 or multiplier > 100000:
            raise BillingError("multiplier_bp 必须在 0 到 100000 之间")
        allowed = _normalize_allowed_models(allowed_models)
        with self._write() as session:
            if session.execute(select(UserGroupModel).where(UserGroupModel.code == code)).scalar_one_or_none():
                raise ConflictError("分组 code 已存在")
            first = session.execute(select(func.count(UserGroupModel.id))).scalar_one() == 0
            group = UserGroupModel(
                code=code,
                name=name,
                description=str(description or ""),
                multiplier_bp=multiplier,
                allowed_models=allowed,
                enabled=bool(enabled),
                is_default=bool(first),
                created_at=_now(),
                updated_at=_now(),
            )
            session.add(group)
            session.flush()
            return self._group_dict(group, 0)

    def update_group(self, group_id: int, updates: Mapping[str, Any]) -> dict[str, Any]:
        with self._write() as session:
            group = session.get(UserGroupModel, int(group_id))
            if group is None:
                raise NotFoundError("分组不存在")
            changed = False
            if "code" in updates and updates["code"] is not None:
                code = _clean(updates["code"])
                if not _GROUP_CODE_RE.fullmatch(code or ""):
                    raise BillingError("分组 code 不合法")
                if code != group.code and session.execute(
                    select(UserGroupModel).where(UserGroupModel.code == code)
                ).scalar_one_or_none():
                    raise ConflictError("分组 code 已存在")
                group.code = code
                changed = True
            if "name" in updates and updates["name"] is not None:
                name = _clean(updates["name"])
                if not name:
                    raise BillingError("分组名称不能为空")
                group.name = name
                changed = True
            if "description" in updates and updates["description"] is not None:
                group.description = str(updates["description"])
                changed = True
            if "multiplier_bp" in updates and updates["multiplier_bp"] is not None:
                try:
                    multiplier = int(updates["multiplier_bp"])
                except (TypeError, ValueError):
                    raise BillingError("multiplier_bp 必须是整数") from None
                if multiplier < 0 or multiplier > 100000:
                    raise BillingError("multiplier_bp 必须在 0 到 100000 之间")
                group.multiplier_bp = multiplier
                changed = True
            if "allowed_models" in updates:
                group.allowed_models = _normalize_allowed_models(updates.get("allowed_models"))
                changed = True
            if "enabled" in updates and updates["enabled"] is not None:
                group.enabled = bool(updates["enabled"])
                changed = True
            if "is_default" in updates and updates["is_default"] is not None:
                if bool(updates["is_default"]):
                    for other in session.execute(select(UserGroupModel)).scalars().all():
                        if other.id != group.id and other.is_default:
                            other.is_default = False
                            other.updated_at = _now()
                    group.is_default = True
                else:
                    group.is_default = False
                changed = True
            if changed:
                group.updated_at = _now()
            session.flush()
            count = session.execute(
                select(func.count(UserAccountModel.id)).where(UserAccountModel.group_id == group.id)
            ).scalar_one()
            return self._group_dict(group, int(count or 0))

    def delete_group(self, group_id: int) -> dict[str, Any]:
        with self._write() as session:
            group = session.get(UserGroupModel, int(group_id))
            if group is None:
                raise NotFoundError("分组不存在")
            count = session.execute(
                select(func.count(UserAccountModel.id)).where(UserAccountModel.group_id == group.id)
            ).scalar_one()
            if count:
                raise ConflictError("该分组仍有用户，无法删除")
            if group.is_default:
                raise ConflictError("默认分组不能删除")
            session.delete(group)
            return {"deleted": True, "id": int(group_id)}

    # ----------------------------------------------- group special rates
    @staticmethod
    def _special_rate_dict(row: UserGroupSpecialRateModel) -> dict[str, Any]:
        return {
            "id": int(row.id or 0),
            "group_id": int(row.group_id or 0),
            "model": str(row.model or ""),
            "multiplier_bp": int(row.multiplier_bp or 10000),
            "multiplier": int(row.multiplier_bp or 10000) / 10000,
            "created_at": str(row.created_at or ""),
            "updated_at": str(row.updated_at or ""),
        }

    def list_group_special_rates(self, group_id: int | None = None) -> list[dict[str, Any]]:
        with self.Session() as session:
            query = select(UserGroupSpecialRateModel)
            if group_id is not None:
                query = query.where(UserGroupSpecialRateModel.group_id == int(group_id))
            rows = session.execute(
                query.order_by(UserGroupSpecialRateModel.group_id.asc(), UserGroupSpecialRateModel.model.asc())
            ).scalars().all()
            return [self._special_rate_dict(row) for row in rows]

    def set_group_special_rate(
        self, group_id: int, model: str, multiplier_bp: int
    ) -> dict[str, Any]:
        model = _clean(model)
        if not model or len(model) > 200:
            raise BillingError("模型名称无效")
        bp = _int(multiplier_bp, -1)
        if bp < 0 or bp > 100000:
            raise BillingError("特殊倍率必须在 0 到 10 之间")
        with self._write() as session:
            group = session.get(UserGroupModel, int(group_id))
            if group is None:
                raise NotFoundError("用户分组不存在")
            row = session.execute(
                select(UserGroupSpecialRateModel).where(
                    UserGroupSpecialRateModel.group_id == int(group_id),
                    UserGroupSpecialRateModel.model == model,
                )
            ).scalar_one_or_none()
            now = _now()
            if row is None:
                row = UserGroupSpecialRateModel(
                    group_id=int(group_id),
                    model=model,
                    multiplier_bp=bp,
                    created_at=now,
                    updated_at=now,
                )
                session.add(row)
            else:
                row.multiplier_bp = bp
                row.updated_at = now
            session.flush()
            return self._special_rate_dict(row)

    def delete_group_special_rate(self, group_id: int, model: str) -> dict[str, Any]:
        with self._write() as session:
            row = session.execute(
                select(UserGroupSpecialRateModel).where(
                    UserGroupSpecialRateModel.group_id == int(group_id),
                    UserGroupSpecialRateModel.model == _clean(model),
                )
            ).scalar_one_or_none()
            if row is None:
                raise NotFoundError("特殊倍率规则不存在")
            session.delete(row)
            return {"deleted": True, "group_id": int(group_id), "model": _clean(model)}

    @staticmethod
    def _special_rate_bp_locked(session, group_id: int | None, model: str) -> int:
        if group_id is None:
            return 10000
        value = session.execute(
            select(UserGroupSpecialRateModel.multiplier_bp).where(
                UserGroupSpecialRateModel.group_id == int(group_id),
                UserGroupSpecialRateModel.model == _clean(model),
            )
        ).scalar_one_or_none()
        return int(value) if value is not None else 10000

    # ------------------------------------------- user rate / topup rate
    @staticmethod
    def _rate_dict(row: Any) -> dict[str, Any]:
        return {
            "user_id": str(row.user_id or ""),
            "multiplier_bp": int(row.multiplier_bp or 10000),
            "multiplier": int(row.multiplier_bp or 10000) / 10000,
            "updated_at": str(row.updated_at or ""),
        }

    def list_user_rate_overrides(self) -> list[dict[str, Any]]:
        with self.Session() as session:
            rows = session.execute(select(UserRateOverrideModel)).scalars().all()
            users = {
                user.id: user
                for user in session.execute(
                    select(UserAccountModel).where(
                        UserAccountModel.id.in_([row.user_id for row in rows])
                    )
                ).scalars().all()
            } if rows else {}
            items = []
            for row in rows:
                item = self._rate_dict(row)
                user = users.get(row.user_id)
                item["email"] = user.email if user is not None else ""
                item["display_name"] = (user.display_name or "") if user is not None else ""
                items.append(item)
            return sorted(items, key=lambda item: (item["email"], item["user_id"]))

    def set_user_rate_override(self, user_id: str, multiplier_bp: int) -> dict[str, Any]:
        bp = _int(multiplier_bp, -1)
        if bp < 0 or bp > 100000:
            raise BillingError("用户专属倍率必须在 0 到 10 之间")
        with self._write() as session:
            user = self._get_user(session, str(user_id))
            row = session.get(UserRateOverrideModel, user.id)
            if row is None:
                row = UserRateOverrideModel(user_id=user.id)
                session.add(row)
            row.multiplier_bp = bp
            row.updated_at = _now()
            session.flush()
            item = self._rate_dict(row)
            item["email"] = user.email
            item["display_name"] = user.display_name or ""
            return item

    def delete_user_rate_override(self, user_id: str) -> dict[str, Any]:
        with self._write() as session:
            row = session.get(UserRateOverrideModel, str(user_id))
            if row is None:
                raise NotFoundError("用户专属倍率不存在")
            session.delete(row)
            return {"deleted": True, "user_id": str(user_id)}

    def list_group_topup_rates(self) -> list[dict[str, Any]]:
        with self.Session() as session:
            groups = session.execute(select(UserGroupModel).order_by(UserGroupModel.id.asc())).scalars().all()
            overrides = {
                int(row.group_id): int(row.multiplier_bp or 10000)
                for row in session.execute(select(UserGroupTopupRateModel)).scalars().all()
            }
            return [
                {
                    "group_id": int(group.id),
                    "group_code": str(group.code or ""),
                    "group_name": str(group.name or ""),
                    "multiplier_bp": overrides.get(int(group.id), 10000),
                    "multiplier": overrides.get(int(group.id), 10000) / 10000,
                    "is_custom": int(group.id) in overrides,
                }
                for group in groups
            ]

    def set_group_topup_rate(self, group_id: int, multiplier_bp: int) -> dict[str, Any]:
        bp = _int(multiplier_bp, -1)
        if bp <= 0 or bp > 100000:
            raise BillingError("充值倍率必须大于 0 且不超过 10")
        with self._write() as session:
            group = session.get(UserGroupModel, int(group_id))
            if group is None:
                raise NotFoundError("用户分组不存在")
            row = session.get(UserGroupTopupRateModel, int(group_id))
            if row is None:
                row = UserGroupTopupRateModel(group_id=int(group_id))
                session.add(row)
            row.multiplier_bp = bp
            row.updated_at = _now()
            session.flush()
            return {
                "group_id": int(group.id),
                "group_code": str(group.code or ""),
                "group_name": str(group.name or ""),
                "multiplier_bp": int(row.multiplier_bp or 10000),
                "multiplier": int(row.multiplier_bp or 10000) / 10000,
                "is_custom": True,
            }

    def delete_group_topup_rate(self, group_id: int) -> dict[str, Any]:
        with self._write() as session:
            row = session.get(UserGroupTopupRateModel, int(group_id))
            if row is None:
                raise NotFoundError("充值倍率未设置")
            session.delete(row)
            return {"deleted": True, "group_id": int(group_id)}

    # ------------------------------------------------------------------
    # pricing
    # ------------------------------------------------------------------
    def list_prices(self) -> list[dict[str, Any]]:
        with self.Session() as session:
            rows = session.execute(
                select(UserModelPriceModel).order_by(UserModelPriceModel.model.asc())
            ).scalars().all()
            return [self._price_dict(row) for row in rows]

    def _decorate_price_items(
        self,
        items: list[dict[str, Any]],
        *,
        session: Any,
        group: UserGroupModel | None,
        user_bp: int | None,
    ) -> list[dict[str, Any]]:
        """Attach group-specific rates and the currently active free promotion."""
        from services.model_promotion_service import active_promotion_for

        group_id = int(group.id) if group is not None else None
        group_bp = int(group.multiplier_bp or 10000) if group is not None else 10000
        multiplier_bp = user_bp if user_bp is not None else group_bp
        specials = {
            str(row.model): int(row.multiplier_bp or 10000)
            for row in session.execute(
                select(UserGroupSpecialRateModel).where(
                    UserGroupSpecialRateModel.group_id == group_id
                )
            ).scalars().all()
        } if group_id is not None else {}
        for item in items:
            model = str(item.get("model") or "")
            special_bp = int(specials.get(model, 10000))
            original_effective = _ceil_div(
                int(item.get("price_cents") or 0) * multiplier_bp * special_bp, 100000000
            )
            promo = active_promotion_for(session, group_id, model)
            item["group_id"] = group_id
            item["group_multiplier_bp"] = group_bp
            item["user_multiplier_bp"] = user_bp if user_bp is not None else 0
            item["effective_multiplier_bp"] = multiplier_bp
            item["special_multiplier_bp"] = special_bp
            item["original_effective_price_cents"] = original_effective
            item["effective_price_cents"] = 0 if promo is not None else original_effective
            item["free_active"] = bool(promo is not None or original_effective == 0)
            item["promotion_id"] = int(promo.id) if promo is not None else None
            item["promotion_name"] = str(promo.name or "") if promo is not None else ""
            item["promotion_ends_at"] = str(promo.ends_at or "") if promo is not None else ""
        return items

    def pricing_for_user(self, user_id: str) -> list[dict[str, Any]]:
        """Price rows enriched with this user's group + special multipliers."""
        items = self.list_prices()
        with self.Session() as session:
            user = self._get_user(session, str(user_id))
            group = self._resolve_group_for_user(session, user)
            override = session.get(UserRateOverrideModel, str(user_id))
            user_bp = int(override.multiplier_bp) if override is not None else None
            return self._decorate_price_items(
                items, session=session, group=group, user_bp=user_bp
            )

    def pricing_for_group(self, group_id: int) -> list[dict[str, Any]]:
        """Preview prices for any enabled group (no user-specific override)."""
        items = self.list_prices()
        with self.Session() as session:
            group = session.get(UserGroupModel, int(group_id))
            if group is None:
                raise NotFoundError("用户分组不存在")
            return self._decorate_price_items(
                items, session=session, group=group, user_bp=None
            )

    def upsert_price(
        self,
        model: str,
        *,
        unit: str,
        price_cents: int,
        enabled: bool = True,
        note: str = "",
    ) -> dict[str, Any]:
        model = _clean(model)
        unit = _clean(unit)
        if not model:
            raise BillingError("model 不能为空")
        if unit not in PRICING_UNITS:
            raise BillingError("unit 必须是 token、image、video 或 video_second")
        try:
            price = int(price_cents)
        except (TypeError, ValueError):
            raise BillingError("price_cents 必须是整数") from None
        if price < 0:
            raise BillingError("price_cents 不能为负数")
        with self._write() as session:
            row = session.get(UserModelPriceModel, model)
            if row is None:
                row = UserModelPriceModel(model=model)
                session.add(row)
            row.unit = unit
            row.price_cents = price
            row.enabled = bool(enabled)
            row.note = str(note or "")[:240]
            row.updated_at = _now()
            session.flush()
            return self._price_dict(row)

    def _ensure_price_locked(self, session, model: str) -> UserModelPriceModel:
        row = session.get(UserModelPriceModel, model)
        if row is not None:
            return row
        row = UserModelPriceModel(
            model=model,
            unit=_auto_unit(model),
            price_cents=DEFAULT_PRICE_CENTS,
            enabled=True,
            note="自动补价（默认 0.1 元）",
            updated_at=_now(),
        )
        session.add(row)
        session.flush()
        return row

    def seed_defaults(self) -> dict[str, Any]:
        """Upsert missing catalog models at 10 cents with automatic units."""
        from services.model_catalog_service import get_model_catalog

        catalog = get_model_catalog()
        image_models = list(catalog.image_models)
        all_models = list(dict.fromkeys([*catalog.chat_models, *catalog.image_models]))
        channel_models: list[str] = []
        try:
            from services.model_channel_service import model_channel_service

            for channel in model_channel_service.list_channels():
                names = [str(item).strip() for item in (channel.get("models") or []) if str(item).strip()]
                channel_models.extend(names)
        except Exception:
            channel_models = []
        all_models = list(dict.fromkeys([*all_models, *channel_models]))
        image_set = set(image_models)
        with self._write() as session:
            self._ensure_default_group(session)
            existing = {
                row.model
                for row in session.execute(select(UserModelPriceModel.model)).all()
            }
            created = 0
            for model in all_models:
                if model in existing:
                    continue
                session.add(
                    UserModelPriceModel(
                        model=model,
                        unit=_auto_unit(model, image_set),
                        price_cents=DEFAULT_PRICE_CENTS,
                        enabled=True,
                        note="seed 默认 0.1 元",
                        updated_at=_now(),
                    )
                )
                created += 1
            session.flush()
            rows = session.execute(
                select(UserModelPriceModel).order_by(UserModelPriceModel.model.asc())
            ).scalars().all()
            items = [self._price_dict(row) for row in rows]
        return {"created": created, "total": len(all_models), "items": items}

    # ------------------------------------------------------------------
    # wallet / ledger
    # ------------------------------------------------------------------
    def _wallet_dict(self, wallet: UserWalletModel | None) -> dict[str, int]:
        return {
            "balance_cents": int(wallet.balance_cents or 0) if wallet else 0,
            "held_cents": int(wallet.held_cents or 0) if wallet else 0,
        }

    def wallet(self, user_id: str) -> dict[str, int]:
        with self.Session() as session:
            wallet = session.get(UserWalletModel, str(user_id))
            return self._wallet_dict(wallet)

    def key_quota_used(self, key_id: str) -> int:
        """Cumulative charged amount for a portal API key (cents)."""
        key = str(key_id or "").strip()
        if not key:
            return 0
        with self.Session() as session:
            row = session.get(UserKeyQuotaUsageModel, key)
            return int(row.spent_cents or 0) if row is not None else 0

    def adjust_balance(
        self,
        user_id: str,
        amount_cents: int,
        *,
        note: str = "",
        idempotency_key: str = "",
        kind: str = "adjust",
        ref_type: str = "admin",
        ref_id: str = "",
    ) -> dict[str, Any]:
        try:
            amount = int(amount_cents)
        except (TypeError, ValueError):
            raise BillingError("amount_cents 必须是整数") from None
        if amount == 0:
            raise BillingError("amount_cents 不能为 0")
        with self._write() as session:
            self._get_user(session, str(user_id))
            if idempotency_key:
                existing = session.execute(
                    select(UserWalletLedgerModel).where(
                        UserWalletLedgerModel.idempotency_key == idempotency_key
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    return {
                        "balance_cents": int(existing.balance_after_cents),
                        "amount_cents": int(existing.amount_cents),
                        "item": self._ledger_dict(existing),
                    }
            wallet = self._get_wallet_locked(session, str(user_id))
            actual = amount
            if actual < 0 and wallet.balance_cents + actual < 0:
                actual = -int(wallet.balance_cents)  # never drop the balance below zero
            if actual == 0:
                raise BillingError("余额不足，无法扣减")
            wallet.balance_cents = int(wallet.balance_cents) + actual
            wallet.updated_at = _now()
            key = idempotency_key or f"adjust:{uuid.uuid4().hex}"
            entry = self._append_ledger(
                session,
                user_id=str(user_id),
                kind=str(kind or "adjust"),
                amount_cents=actual,
                balance_after_cents=wallet.balance_cents,
                idempotency_key=key,
                description=str(note or "管理员调整余额")[:500],
                ref_type=str(ref_type or "admin"),
                ref_id=str(ref_id or ""),
            )
            result = {
                "balance_cents": int(wallet.balance_cents),
                "amount_cents": int(actual),
                "item": self._ledger_dict(entry),
            }
        return result

    def ledger(self, user_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        safe_limit = max(1, min(_int(limit, 50), 200))
        with self.Session() as session:
            rows = session.execute(
                select(UserWalletLedgerModel)
                .where(UserWalletLedgerModel.user_id == str(user_id))
                .order_by(UserWalletLedgerModel.id.desc())
                .limit(safe_limit)
            ).scalars().all()
            return [self._ledger_dict(row) for row in rows]

    def billing_records(self, user_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        safe_limit = max(1, min(_int(limit, 50), 200))
        with self.Session() as session:
            rows = session.execute(
                select(UserBillingRecordModel)
                .where(UserBillingRecordModel.user_id == str(user_id))
                .order_by(UserBillingRecordModel.id.desc())
                .limit(safe_limit)
            ).scalars().all()
            return [self._billing_dict(row) for row in rows]

    def all_billing_records(self, *, limit: int = 100, user_id: str = "") -> list[dict[str, Any]]:
        safe_limit = max(1, min(_int(limit, 100), 500))
        with self.Session() as session:
            statement = select(UserBillingRecordModel).order_by(UserBillingRecordModel.id.desc()).limit(safe_limit)
            if user_id:
                statement = select(UserBillingRecordModel).where(
                    UserBillingRecordModel.user_id == str(user_id)
                ).order_by(UserBillingRecordModel.id.desc()).limit(safe_limit)
            rows = session.execute(statement).scalars().all()
            return [self._billing_dict(row) for row in rows]

    # ------------------------------------------------------------------
    # subscriptions & plans
    # ------------------------------------------------------------------
    def list_plans(self) -> list[dict[str, Any]]:
        with self.Session() as session:
            rows = session.execute(select(UserPlanModel).order_by(UserPlanModel.id.asc())).scalars().all()
            return [self._plan_dict(row) for row in rows]

    def create_plan(
        self,
        *,
        code: str,
        name: str,
        description: str = "",
        price_cents: int = 0,
        duration_days: int = 30,
        discount_bp: int = 10000,
        included_cents: int = 0,
        enabled: bool = True,
    ) -> dict[str, Any]:
        code = _clean(code)
        name = _clean(name)
        if not code or not _GROUP_CODE_RE.fullmatch(code):
            raise BillingError("套餐 code 不合法")
        if not name:
            raise BillingError("套餐名称不能为空")
        try:
            price = int(price_cents)
            days = int(duration_days)
            discount = int(discount_bp)
            included = int(included_cents)
        except (TypeError, ValueError):
            raise BillingError("套餐数值字段必须是整数") from None
        if price < 0 or included < 0:
            raise BillingError("价格/赠送额度不能为负")
        if days <= 0:
            raise BillingError("duration_days 必须大于 0")
        if discount < 0 or discount > 100000:
            raise BillingError("discount_bp 必须在 0 到 100000 之间")
        with self._write() as session:
            if session.execute(select(UserPlanModel).where(UserPlanModel.code == code)).scalar_one_or_none():
                raise ConflictError("套餐 code 已存在")
            plan = UserPlanModel(
                code=code,
                name=name,
                description=str(description or ""),
                price_cents=price,
                duration_days=days,
                discount_bp=discount,
                included_cents=included,
                enabled=bool(enabled),
                created_at=_now(),
                updated_at=_now(),
            )
            session.add(plan)
            session.flush()
            return self._plan_dict(plan)

    def update_plan(self, plan_id: int, updates: Mapping[str, Any]) -> dict[str, Any]:
        with self._write() as session:
            plan = session.get(UserPlanModel, int(plan_id))
            if plan is None:
                raise NotFoundError("套餐不存在")
            if "code" in updates and updates["code"] is not None:
                code = _clean(updates["code"])
                if not _GROUP_CODE_RE.fullmatch(code or ""):
                    raise BillingError("套餐 code 不合法")
                if code != plan.code and session.execute(
                    select(UserPlanModel).where(UserPlanModel.code == code)
                ).scalar_one_or_none():
                    raise ConflictError("套餐 code 已存在")
                plan.code = code
            if "name" in updates and updates["name"] is not None:
                name = _clean(updates["name"])
                if not name:
                    raise BillingError("套餐名称不能为空")
                plan.name = name
            if "description" in updates and updates["description"] is not None:
                plan.description = str(updates["description"])
            for field, minimum in (("price_cents", 0), ("included_cents", 0), ("duration_days", 1)):
                if field in updates and updates[field] is not None:
                    try:
                        value = int(updates[field])
                    except (TypeError, ValueError):
                        raise BillingError(f"{field} 必须是整数") from None
                    if value < minimum:
                        raise BillingError(f"{field} 必须 >= {minimum}")
                    setattr(plan, field, value)
            if "discount_bp" in updates and updates["discount_bp"] is not None:
                try:
                    discount = int(updates["discount_bp"])
                except (TypeError, ValueError):
                    raise BillingError("discount_bp 必须是整数") from None
                if discount < 0 or discount > 100000:
                    raise BillingError("discount_bp 必须在 0 到 100000 之间")
                plan.discount_bp = discount
            if "enabled" in updates and updates["enabled"] is not None:
                plan.enabled = bool(updates["enabled"])
            plan.updated_at = _now()
            session.flush()
            return self._plan_dict(plan)

    def delete_plan(self, plan_id: int) -> dict[str, Any]:
        with self._write() as session:
            plan = session.get(UserPlanModel, int(plan_id))
            if plan is None:
                raise NotFoundError("套餐不存在")
            count = session.execute(
                select(func.count(UserSubscriptionModel.id)).where(
                    UserSubscriptionModel.plan_id == plan.id
                )
            ).scalar_one()
            if count:
                raise ConflictError("该套餐已有订阅记录，无法删除")
            session.delete(plan)
            return {"deleted": True, "id": int(plan_id)}

    def _resolve_group_for_user(self, session, user: UserAccountModel) -> UserGroupModel | None:
        group = session.get(UserGroupModel, user.group_id) if user.group_id else None
        if group is not None and group.enabled:
            return group
        default = session.execute(
            select(UserGroupModel).where(UserGroupModel.is_default.is_(True))
        ).scalar_one_or_none()
        return default if default is not None and default.enabled else group

    def _active_subscription_locked(self, session, user_id: str) -> UserSubscriptionModel | None:
        now_str = _now()
        return (
            session.execute(
                select(UserSubscriptionModel)
                .where(
                    UserSubscriptionModel.user_id == str(user_id),
                    UserSubscriptionModel.status == "active",
                    UserSubscriptionModel.expires_at > now_str,
                )
                .order_by(UserSubscriptionModel.expires_at.desc(), UserSubscriptionModel.id.desc())
            ).scalars().first()
        )

    def _activate_subscription(
        self, session, user_id: str, plan: UserPlanModel
    ) -> UserSubscriptionModel:
        now = beijing_now()
        now_str = _fmt(now)
        rows = session.execute(
            select(UserSubscriptionModel).where(UserSubscriptionModel.user_id == str(user_id))
        ).scalars().all()
        active = [
            row for row in rows
            if row.status == "active" and (row.expires_at or "") > now_str
        ]
        target: UserSubscriptionModel | None = None
        if active:
            active.sort(key=lambda row: row.expires_at or "")
            target = active[-1]
            for row in active[:-1]:
                row.status = "expired"
                row.updated_at = now_str
        for row in rows:
            if row.status == "active" and (row.expires_at or "") <= now_str:
                row.status = "expired"
                row.updated_at = now_str
        if target is not None:
            base = _dt(target.expires_at)
            now_naive = now.replace(tzinfo=None)
            if base is None or base < now_naive:
                base = now_naive
            target.plan_id = plan.id
            target.status = "active"
            target.expires_at = _fmt(base + timedelta(days=int(plan.duration_days or 30)))
            target.updated_at = now_str
            if not target.started_at:
                target.started_at = now_str
            session.flush()
            return target
        sub = UserSubscriptionModel(
            user_id=str(user_id),
            plan_id=plan.id,
            status="active",
            started_at=now_str,
            expires_at=_fmt(now + timedelta(days=int(plan.duration_days or 30))),
            created_at=now_str,
            updated_at=now_str,
        )
        session.add(sub)
        session.flush()
        return sub

    def _grant_included(
        self, session, user_id: str, plan: UserPlanModel, sub: UserSubscriptionModel, *, key: str
    ) -> UserWalletLedgerModel | None:
        included = int(plan.included_cents or 0)
        if included <= 0:
            return None
        wallet = self._get_wallet_locked(session, str(user_id))
        wallet.balance_cents = int(wallet.balance_cents or 0) + included
        wallet.updated_at = _now()
        return self._append_ledger(
            session,
            user_id=str(user_id),
            kind="grant",
            amount_cents=included,
            balance_after_cents=wallet.balance_cents,
            idempotency_key=key,
            description=f"套餐赠送额度 · {plan.name}",
            ref_type="subscription",
            ref_id=str(sub.id),
        )

    def subscribe(self, user_id: str, plan_id: int) -> dict[str, Any]:
        user_id = str(user_id)
        with self._write() as session:
            user = self._get_user(session, user_id)
            if user.status != "active":
                raise BillingError("当前账户不可用")
            plan = session.get(UserPlanModel, int(plan_id))
            if plan is None:
                raise NotFoundError("套餐不存在")
            if not plan.enabled:
                raise BillingError("套餐已停用")
            price = int(plan.price_cents or 0)
            wallet = self._get_wallet_locked(session, user_id)
            if int(wallet.balance_cents or 0) < price:
                raise InsufficientBalanceError("余额不足，无法订阅该套餐")
            if price > 0:
                wallet.balance_cents = int(wallet.balance_cents) - price
                self._append_ledger(
                    session,
                    user_id=user_id,
                    kind="subscription",
                    amount_cents=-price,
                    balance_after_cents=wallet.balance_cents,
                    idempotency_key=f"subscribe:{uuid.uuid4().hex}",
                    description=f"订阅套餐 · {plan.name}（{plan.duration_days} 天）",
                    ref_type="plan",
                    ref_id=plan.code,
                )
            sub = self._activate_subscription(session, user_id, plan)
            self._grant_included(
                session, user_id, plan, sub, key=f"subgrant:{uuid.uuid4().hex}"
            )
            wallet = session.get(UserWalletModel, user_id)
            session.flush()
            try:
                from services import user_email_service

                user_email_service.send_subscription_started(
                    user.email, user.display_name or "", self._plan_dict(plan)
                )
            except Exception:
                pass
            return {
                "subscription": self._subscription_dict(sub, plan),
                "wallet": self._wallet_dict(wallet),
            }

    def active_subscription(self, user_id: str) -> dict[str, Any] | None:
        with self.Session() as session:
            sub = self._active_subscription_locked(session, user_id)
            if sub is None:
                return None
            plan = session.get(UserPlanModel, sub.plan_id)
            return self._subscription_dict(sub, plan)

    # ------------------------------------------------------------------
    # summary
    # ------------------------------------------------------------------
    def summary(self, user_id: str) -> dict[str, Any]:
        user_id = str(user_id)
        cutoff = _fmt(beijing_now() - timedelta(days=30))
        with self.Session() as session:
            user = self._get_user(session, user_id)
            wallet = session.get(UserWalletModel, user_id)
            group = self._resolve_group_for_user(session, user)
            sub = self._active_subscription_locked(session, user_id)
            plan = session.get(UserPlanModel, sub.plan_id) if sub is not None else None
            calls_30d = session.execute(
                select(func.count(UserBillingRecordModel.id)).where(
                    UserBillingRecordModel.user_id == user_id,
                    UserBillingRecordModel.created_at >= cutoff,
                )
            ).scalar_one()
            spent_30d = session.execute(
                select(func.coalesce(func.sum(UserBillingRecordModel.amount_cents), 0)).where(
                    UserBillingRecordModel.user_id == user_id,
                    UserBillingRecordModel.created_at >= cutoff,
                )
            ).scalar_one()
            return {
                "wallet": self._wallet_dict(wallet),
                "plan": self._plan_dict(plan) if plan is not None else None,
                "subscription": self._subscription_dict(sub, plan) if sub is not None else None,
                "usage": {
                    "calls_30d": int(calls_30d or 0),
                    "spent_cents_30d": int(spent_30d or 0),
                },
                "group": (
                    {
                        "id": group.id,
                        "code": group.code,
                        "name": group.name,
                        "multiplier_bp": int(group.multiplier_bp or 10000),
                    }
                    if group is not None
                    else None
                ),
            }

    def monitor_data(self, user_id: str) -> dict[str, Any]:
        """Personal monitor payload: 30-day counters, 14-day series and recents."""
        uid = str(user_id)
        now = beijing_now()
        cutoff_30d = _fmt(now - timedelta(days=30))
        cutoff_24h = _fmt(now - timedelta(hours=24))
        with self.Session() as session:
            rows = session.execute(
                select(UserBillingRecordModel)
                .where(
                    UserBillingRecordModel.user_id == uid,
                    UserBillingRecordModel.created_at >= cutoff_30d,
                )
                .order_by(UserBillingRecordModel.id.desc())
            ).scalars().all()
            calls_24h = 0
            spent_24h = 0
            by_model: dict[str, dict[str, Any]] = {}
            by_day: dict[str, dict[str, Any]] = {}
            for row in rows:
                amount = int(row.amount_cents or 0)
                if str(row.created_at or "") >= cutoff_24h:
                    calls_24h += 1
                    spent_24h += amount
                model = str(row.model or "未标注模型")
                bucket = by_model.setdefault(model, {"model": model, "calls": 0, "amount_cents": 0})
                bucket["calls"] += 1
                bucket["amount_cents"] += amount
                day = str(row.created_at or "")[:10]
                if day:
                    dbucket = by_day.setdefault(day, {"date": day, "calls": 0, "amount_cents": 0})
                    dbucket["calls"] += 1
                    dbucket["amount_cents"] += amount
            daily = []
            for offset in range(13, -1, -1):
                day = (now - timedelta(days=offset)).strftime("%Y-%m-%d")
                dbucket = by_day.get(day, {"date": day, "calls": 0, "amount_cents": 0})
                daily.append(dbucket)
            return {
                "calls_30d": len(rows),
                "spent_cents_30d": sum(int(row.amount_cents or 0) for row in rows),
                "calls_24h": calls_24h,
                "spent_cents_24h": spent_24h,
                "by_model": sorted(by_model.values(), key=lambda item: (-item["amount_cents"], -item["calls"]))[:12],
                "daily": daily,
                "recent": [self._billing_dict(row) for row in rows[:20]],
            }

    # ------------------------------------------------------------------
    # recharge orders
    # ------------------------------------------------------------------
    def _new_order_id(self, session) -> str:
        now = beijing_now()
        for _ in range(5):
            order_id = "QM" + now.strftime("%Y%m%d%H%M%S") + secrets.token_hex(4).upper()
            if session.get(UserRechargeOrderModel, order_id) is None:
                return order_id
        return "QM" + uuid.uuid4().hex[:24]

    def create_topup_order(
        self, user_id: str, amount_cents: int, *, provider: str = "", pay_url: str = ""
    ) -> dict[str, Any]:
        user_id = str(user_id)
        try:
            amount = int(amount_cents)
        except (TypeError, ValueError):
            raise BillingError("amount_cents 必须是整数") from None
        if amount <= 0:
            raise BillingError("充值金额必须大于 0")
        with self._write() as session:
            self._get_user(session, user_id)
            now = beijing_now()
            order_id = self._new_order_id(session)
            order = UserRechargeOrderModel(
                id=order_id,
                user_id=user_id,
                kind="topup",
                plan_id=None,
                amount_cents=amount,
                status="pending",
                provider=str(provider or ""),
                provider_order=order_id,
                provider_trade_no="",
                pay_url=str(pay_url or ""),
                created_at=_fmt(now),
                paid_at="",
                expires_at=_fmt(now + timedelta(days=1)),
                updated_at=_fmt(now),
            )
            session.add(order)
            session.flush()
            return self._order_dict(order)

    def create_plan_order(
        self, user_id: str, plan_id: int, *, provider: str = "", pay_url: str = ""
    ) -> dict[str, Any]:
        user_id = str(user_id)
        with self._write() as session:
            self._get_user(session, user_id)
            plan = session.get(UserPlanModel, int(plan_id))
            if plan is None:
                raise NotFoundError("套餐不存在")
            if not plan.enabled:
                raise BillingError("套餐已停用")
            now = beijing_now()
            order_id = self._new_order_id(session)
            order = UserRechargeOrderModel(
                id=order_id,
                user_id=user_id,
                kind="plan",
                plan_id=plan.id,
                amount_cents=int(plan.price_cents or 0),
                status="pending",
                provider=str(provider or ""),
                provider_order=order_id,
                provider_trade_no="",
                pay_url=str(pay_url or ""),
                created_at=_fmt(now),
                paid_at="",
                expires_at=_fmt(now + timedelta(days=1)),
                updated_at=_fmt(now),
            )
            session.add(order)
            session.flush()
            return self._order_dict(order)

    def attach_order_payment(self, order_id: str, pay_url: str, provider: str = "epay") -> dict[str, Any]:
        with self._write() as session:
            order = session.get(UserRechargeOrderModel, str(order_id))
            if order is None:
                raise NotFoundError("订单不存在")
            order.pay_url = str(pay_url or "")
            if provider:
                order.provider = str(provider)
            order.updated_at = _now()
            session.flush()
            return self._order_dict(order)

    def get_recharge_order(self, order_id: str) -> dict[str, Any] | None:
        with self.Session() as session:
            order = session.get(UserRechargeOrderModel, str(order_id))
            return self._order_dict(order) if order is not None else None

    def find_recharge_order_by_provider_order(self, provider_order: str) -> dict[str, Any] | None:
        with self.Session() as session:
            order = session.execute(
                select(UserRechargeOrderModel).where(
                    UserRechargeOrderModel.provider_order == str(provider_order)
                )
            ).scalars().first()
            return self._order_dict(order) if order is not None else None

    def orders(self, user_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
        safe_limit = max(1, min(_int(limit, 20), 100))
        with self.Session() as session:
            rows = session.execute(
                select(UserRechargeOrderModel)
                .where(UserRechargeOrderModel.user_id == str(user_id))
                .order_by(UserRechargeOrderModel.created_at.desc(), UserRechargeOrderModel.id.desc())
                .limit(safe_limit)
            ).scalars().all()
            return [self._order_dict(row) for row in rows]

    def admin_orders(self, *, status: str = "", limit: int = 100) -> dict[str, Any]:
        safe_limit = max(1, min(_int(limit, 100), 500))
        with self.Session() as session:
            statement = select(UserRechargeOrderModel)
            count_statement = select(func.count(UserRechargeOrderModel.id))
            if status:
                statement = statement.where(UserRechargeOrderModel.status == status)
                count_statement = count_statement.where(UserRechargeOrderModel.status == status)
            rows = session.execute(
                statement.order_by(UserRechargeOrderModel.created_at.desc(), UserRechargeOrderModel.id.desc()).limit(safe_limit)
            ).scalars().all()
            total = session.execute(count_statement).scalar_one()
            emails = {
                user.id: user.email
                for user in session.execute(
                    select(UserAccountModel).where(
                        UserAccountModel.id.in_([row.user_id for row in rows])
                    )
                ).scalars().all()
            } if rows else {}
            return {
                "items": [self._order_dict(row, user_email=emails.get(row.user_id, "")) for row in rows],
                "total": int(total or 0),
            }

    def mark_recharge_order_paid(
        self, order_id: str, *, provider_trade_no: str = "", provider: str = "epay"
    ) -> dict[str, Any] | None:
        """Idempotent pending -> paid transition.

        A topup order credits the wallet (ledger kind ``topup``); a plan order
        activates/extends the subscription and credits ``included_cents``.
        Calling again for an already paid order only returns the order.
        """
        with self._write() as session:
            order = (
                session.execute(
                    select(UserRechargeOrderModel)
                    .where(UserRechargeOrderModel.id == str(order_id))
                    .with_for_update()
                ).scalar_one_or_none()
            )
            if order is None:
                return None
            if order.status == "paid":
                return self._order_dict(order)
            if order.status != "pending":
                raise BillingError(f"订单状态为 {order.status}，不能标记为已支付")
            now_str = _now()
            order.status = "paid"
            order.paid_at = now_str
            order.updated_at = now_str
            if provider:
                order.provider = str(provider)
            if provider_trade_no:
                order.provider_trade_no = str(provider_trade_no)[:128]
            if not order.provider_order:
                order.provider_order = order.id
            if order.kind == "topup":
                wallet = self._get_wallet_locked(session, order.user_id)
                amount = int(order.amount_cents or 0)
                topup_user = session.get(UserAccountModel, order.user_id)
                topup_rate_bp = 10000
                if topup_user is not None and topup_user.group_id is not None:
                    rate_row = session.get(UserGroupTopupRateModel, int(topup_user.group_id))
                    if rate_row is not None:
                        topup_rate_bp = int(rate_row.multiplier_bp or 10000)
                credited = (
                    _ceil_div(amount * topup_rate_bp, 10000)
                    if topup_rate_bp != 10000 else amount
                )
                wallet.balance_cents = int(wallet.balance_cents or 0) + credited
                wallet.updated_at = now_str
                self._append_ledger(
                    session,
                    user_id=order.user_id,
                    kind="topup",
                    amount_cents=credited,
                    balance_after_cents=wallet.balance_cents,
                    idempotency_key=f"topup:{order.id}",
                    description=(
                        f"充值到账 · 订单 {order.id}"
                        + (
                            f" · 充值倍率 {topup_rate_bp / 10000:.4g}x"
                            if topup_rate_bp != 10000 else ""
                        )
                    ),
                    ref_type="order",
                    ref_id=order.id,
                )
            elif order.kind == "plan":
                if order.plan_id is None:
                    raise BillingError("套餐订单缺少 plan_id")
                plan = session.get(UserPlanModel, order.plan_id)
                if plan is None:
                    raise BillingError("套餐不存在")
                sub = self._activate_subscription(session, order.user_id, plan)
                self._grant_included(
                    session, order.user_id, plan, sub, key=f"subgrant:{order.id}"
                )
            else:
                raise BillingError(f"未知的订单类型 {order.kind}")
            session.flush()
            try:
                from services import user_email_service

                user = session.get(UserAccountModel, order.user_id)
                if user is not None:
                    if order.kind == "plan":
                        user_email_service.send_subscription_started(
                            user.email, user.display_name or "", self._plan_dict(plan)
                        )
                    else:
                        user_email_service.send_order_paid(
                            user.email, user.display_name or "", self._order_dict(order)
                        )
            except Exception:
                pass
            return self._order_dict(order)

    # ------------------------------------------------------------------
    # admin users
    # ------------------------------------------------------------------
    def _user_item(self, session, user: UserAccountModel) -> dict[str, Any]:
        wallet = session.get(UserWalletModel, user.id)
        group = session.get(UserGroupModel, user.group_id) if user.group_id else None
        return {
            "id": user.id,
            "email": user.email,
            "display_name": user.display_name or "",
            "group_id": user.group_id,
            "group_name": group.name if group is not None else "",
            "status": user.status,
            "balance_cents": int(wallet.balance_cents or 0) if wallet is not None else 0,
            "created_at": user.created_at or "",
            "last_login_at": user.last_login_at or "",
        }

    def list_users(self, *, query: str = "", limit: int = 50, offset: int = 0) -> dict[str, Any]:
        safe_limit = max(1, min(_int(limit, 50), 200))
        safe_offset = max(0, _int(offset, 0))
        query = _clean(query)
        with self.Session() as session:
            statement = select(UserAccountModel)
            count_statement = select(func.count(UserAccountModel.id))
            if query:
                pattern = f"%{query}%"
                condition = or_(
                    UserAccountModel.email.ilike(pattern),
                    UserAccountModel.display_name.ilike(pattern),
                )
                statement = statement.where(condition)
                count_statement = count_statement.where(condition)
            total = session.execute(count_statement).scalar_one()
            users = session.execute(
                statement.order_by(UserAccountModel.created_at.desc(), UserAccountModel.id.desc())
                .limit(safe_limit)
                .offset(safe_offset)
            ).scalars().all()
            items = [self._user_item(session, user) for user in users]
            return {"items": items, "total": int(total or 0)}

    def update_user(self, user_id: str, updates: Mapping[str, Any]) -> dict[str, Any]:
        with self._write() as session:
            user = self._get_user(session, str(user_id))
            if "display_name" in updates and updates["display_name"] is not None:
                user.display_name = str(updates["display_name"] or "")[:120]
            if "group_id" in updates:
                group_id = updates["group_id"]
                if group_id is None:
                    user.group_id = None
                else:
                    group = session.get(UserGroupModel, int(group_id))
                    if group is None:
                        raise NotFoundError("分组不存在")
                    user.group_id = group.id
            if "status" in updates and updates["status"] is not None:
                status = str(updates["status"]).strip()
                if status not in VALID_USER_STATUSES:
                    raise BillingError("status 必须是 active、disabled 或 pending")
                user.status = status
                if status == "disabled":
                    now_str = _now()
                    sessions = session.execute(
                        select(UserSessionModel).where(
                            UserSessionModel.user_id == user.id,
                            UserSessionModel.revoked_at == "",
                        )
                    ).scalars().all()
                    for row in sessions:
                        row.revoked_at = now_str
            user.updated_at = _now()
            session.flush()
            return self._user_item(session, user)

    def select_user_group(self, user_id: str, group_id: int) -> dict[str, Any]:
        """Let a portal user switch among all enabled user groups themselves."""
        with self._write() as session:
            user = self._get_user(session, str(user_id))
            group = session.get(UserGroupModel, int(group_id))
            if group is None or not bool(group.enabled):
                raise NotFoundError("分组不存在或已停用")
            user.group_id = int(group.id)
            user.updated_at = _now()
            session.flush()
            return {
                "id": int(group.id),
                "code": str(group.code or ""),
                "name": str(group.name or ""),
                "multiplier_bp": int(group.multiplier_bp or 10000),
            }

    def seed_default_group(self) -> int:
        with self._write() as session:
            return int(self._ensure_default_group(session).id)

    # ------------------------------------------------------------------
    # call charging
    # ------------------------------------------------------------------
    def preflight_call(self, identity: Mapping[str, Any] | None, model: str) -> None:
        """Cheap pre-call guard for owner-bound keys.

        Admin keys and legacy (unowned) keys keep their historical unlimited
        path.  A portal user needs an active account, a model visible to the
        group and a positive wallet balance.  Actual cost is still settled
        after a successful response by ``charge_call``.
        """
        if not isinstance(identity, Mapping):
            return
        if str(identity.get("role") or "").lower() == "admin":
            return
        owner = _clean(identity.get("owner_user_id"))
        if not owner:
            return
        is_free = False
        with self.Session() as session:
            user = session.get(UserAccountModel, owner)
            if user is None:
                raise BillingError("用户账号不存在，请联系管理员")
            if user.status != "active":
                raise BillingError("用户账号已停用，请联系管理员")
            if model:
                price = session.get(UserModelPriceModel, model)
                if price is None or not price.enabled:
                    raise BillingError("模型已下架或暂不可用")
                group = self._resolve_group_for_user(session, user)
                group_id = int(group.id) if group is not None else None
                multiplier_bp = int(group.multiplier_bp or 10000) if group is not None else 10000
                override = session.get(UserRateOverrideModel, owner)
                if override is not None:
                    multiplier_bp = int(override.multiplier_bp or 0)
                special_bp = self._special_rate_bp_locked(session, group_id, model)
                from services.model_promotion_service import active_promotion_for

                promotion = active_promotion_for(session, group_id, model)
                sub = self._active_subscription_locked(session, owner)
                plan = session.get(UserPlanModel, sub.plan_id) if sub is not None else None
                plan_discount_bp = int(plan.discount_bp or 10000) if plan is not None else 10000
                is_free = bool(
                    promotion is not None
                    or int(price.price_cents or 0) == 0
                    or multiplier_bp == 0
                    or special_bp == 0
                    or plan_discount_bp == 0
                )
            wallet = session.get(UserWalletModel, owner)
            if not is_free and (wallet is None or int(wallet.balance_cents or 0) <= 0):
                raise InsufficientBalanceError("余额不足，请先充值")
            key_id = _clean(identity.get("id"))
            quota_cents = _int(identity.get("quota_cents"))
            if key_id and quota_cents > 0:
                usage = session.get(UserKeyQuotaUsageModel, key_id)
                if usage is not None and int(usage.spent_cents or 0) >= quota_cents:
                    raise BillingError("该 API 密钥的总额度已用完，请调整额度或更换密钥")
        if model and not self.model_allowed(owner, model):
            raise BillingError("当前用户分组不可使用该模型")
        key_limits = identity.get("model_limits") or []
        if model and key_limits and model not in [str(item) for item in key_limits]:
            raise BillingError("当前 API 密钥不允许使用该模型")

    @staticmethod
    def _usage_totals(value: object, depth: int = 0) -> dict[str, int]:
        if depth > 6:
            return {}
        best = {"input": 0, "output": 0, "total": 0}
        if isinstance(value, dict):
            usage = value.get("usage")
            if isinstance(usage, dict):
                inp = _int(usage.get("input_tokens", usage.get("prompt_tokens", 0)))
                out = _int(usage.get("output_tokens", usage.get("completion_tokens", 0)))
                total = _int(usage.get("total_tokens", inp + out))
                best["input"] = max(best["input"], inp)
                best["output"] = max(best["output"], out)
                best["total"] = max(best["total"], total)
            for nested in value.values():
                if isinstance(nested, (dict, list)):
                    child = UserBillingService._usage_totals(nested, depth + 1)
                    if child:
                        for key in best:
                            best[key] = max(best[key], child.get(key, 0))
        elif isinstance(value, (list, tuple)):
            for nested in value:
                child = UserBillingService._usage_totals(nested, depth + 1)
                if child:
                    for key in best:
                        best[key] = max(best[key], child.get(key, 0))
        return best

    @staticmethod
    def _image_quantity(detail: Mapping[str, Any], result: object, extra: object) -> int:
        candidates: list[int] = []
        for source in (detail, extra):
            if isinstance(source, Mapping):
                for key in ("result_data_count", "result_url_count", "result_b64_count"):
                    candidates.append(_int(source.get(key)))
                images = source.get("result_images")
                if isinstance(images, list):
                    candidates.append(len(images))
        if candidates and max(candidates) > 0:
            return max(candidates)
        try:
            from services.log_service import image_result_metrics

            metrics = image_result_metrics(result)
            return max(
                _int(metrics.get("result_data_count")),
                _int(metrics.get("result_url_count")),
                _int(metrics.get("result_b64_count")),
                len(metrics.get("result_images") or []),
            )
        except Exception:
            return 0

    @staticmethod
    def _seconds(detail: Mapping[str, Any], result: object, extra: object, usage: Mapping[str, int]) -> int:
        sources: list[object] = [detail, extra, usage]
        if isinstance(result, Mapping):
            sources.append(result)
        for source in sources:
            if not isinstance(source, Mapping):
                continue
            for key in ("video_seconds", "duration_seconds", "duration", "seconds"):
                value = source.get(key)
                if value not in (None, ""):
                    try:
                        seconds = int(math.ceil(float(value)))
                    except (TypeError, ValueError):
                        continue
                    if seconds > 0:
                        return seconds
        return 1

    def charge_call(
        self,
        *,
        identity: Mapping[str, Any] | None,
        call_id: str,
        endpoint: str,
        model: str,
        status: str = "success",
        detail: Mapping[str, Any] | None = None,
        result: object = None,
        extra: object = None,
        usage_hint: Mapping[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Charge one completed billable call; idempotent on call_id.

        Never raises for missing owner/admin/legacy keys.  A malformed or
        unpriceable call simply returns None, leaving the caller's response
        untouched.
        """
        try:
            if not isinstance(identity, Mapping):
                return None
            if str(identity.get("role") or "").lower() == "admin":
                return None
            owner = _clean(identity.get("owner_user_id"))
            if not owner:
                return None  # legacy user key: keep old behaviour, never wallet-bill
            if str(status or "").lower() != "success":
                return None
            call_id = _clean(call_id)
            model = _clean(model)
            if not call_id or not model:
                return None
            detail_map: Mapping[str, Any] = detail if isinstance(detail, Mapping) else {}
            with self._charge_lock:
                with self._write() as session:
                    existing = session.execute(
                        select(UserBillingRecordModel).where(
                            UserBillingRecordModel.call_id == call_id
                        )
                    ).scalar_one_or_none()
                    if existing is not None:
                        return self._billing_dict(existing)
                    user = session.get(UserAccountModel, owner)
                    if user is None:
                        return None
                    price = self._ensure_price_locked(session, model)
                    if not price.enabled:
                        return None
                    unit = price.unit
                    usage = self._usage_totals(usage_hint or {})
                    if isinstance(usage_hint, Mapping):
                        for key in ("input", "output", "total"):
                            usage[key] = max(usage.get(key, 0), _int(usage_hint.get(key)))
                        if not usage.get("total"):
                            usage["total"] = usage.get("input", 0) + usage.get("output", 0)
                    usage_result = self._usage_totals(result)
                    if usage_result:
                        for key in usage:
                            usage[key] = max(usage.get(key, 0), usage_result.get(key, 0))
                    if unit == "image":
                        quantity = self._image_quantity(detail_map, result, extra)
                    elif unit == "video":
                        quantity = 1
                    elif unit == "video_second":
                        quantity = self._seconds(detail_map, result, extra, usage)
                    else:
                        total_tokens = usage.get("total") or (usage.get("input", 0) + usage.get("output", 0))
                        quantity = int(total_tokens or 0)
                    if quantity <= 0:
                        return None
                    group = self._resolve_group_for_user(session, user)
                    multiplier_bp = int(group.multiplier_bp or 10000) if group is not None else 10000
                    override = session.get(UserRateOverrideModel, owner)
                    rate_label = f"组倍率 {multiplier_bp}bp"
                    if override is not None:
                        multiplier_bp = int(override.multiplier_bp or 0)
                        rate_label = f"用户专属倍率 {multiplier_bp}bp"
                    special_bp = self._special_rate_bp_locked(
                        session, group.id if group is not None else None, model
                    )
                    sub = self._active_subscription_locked(session, owner)
                    plan = session.get(UserPlanModel, sub.plan_id) if sub is not None else None
                    plan_discount_bp = int(plan.discount_bp or 10000) if plan is not None else 10000
                    from services.model_promotion_service import active_promotion_for

                    promotion = active_promotion_for(
                        session, group.id if group is not None else None, model
                    )
                    unit_price = int(price.price_cents or 0)
                    if promotion is not None:
                        amount = 0
                    elif unit == "token":
                        numerator = (
                            unit_price * quantity * multiplier_bp * special_bp * plan_discount_bp
                        )
                        amount = _ceil_div(numerator, 1000000 * 10000 * 10000 * 10000)
                    else:
                        numerator = (
                            unit_price * quantity * multiplier_bp * special_bp * plan_discount_bp
                        )
                        amount = _ceil_div(numerator, 10000 * 10000 * 10000)
                    if amount <= 0:
                        # Successful calls on free models / free promotions are
                        # still user-visible call logs.  Record a zero-cost
                        # usage row (status=free) but do not touch the wallet
                        # or create a zero-amount ledger movement.
                        if promotion is not None:
                            free_reason = f"免费活动 · {getattr(promotion, 'name', '') or '活动'}"
                        elif unit_price == 0:
                            free_reason = "模型免费 · 单价 0 分"
                        elif multiplier_bp == 0 or override is not None:
                            free_reason = "免费倍率 · " + rate_label
                        elif special_bp == 0:
                            free_reason = "免费 · 分组特殊倍率 0bp"
                        elif plan_discount_bp == 0:
                            free_reason = "免费 · 套餐折扣 0bp"
                        else:
                            free_reason = "免费调用"
                        record = UserBillingRecordModel(
                            user_id=owner,
                            call_id=call_id,
                            endpoint=str(endpoint or "")[:200],
                            model=model[:200],
                            unit=unit,
                            quantity=int(quantity),
                            unit_price_cents=unit_price,
                            amount_cents=0,
                            status="free",
                            description=(
                                f"{free_reason} · {unit} × {quantity}"
                                f" · {rate_label} · 组特殊倍率 {special_bp}bp"
                                f" · 套餐折扣 {plan_discount_bp}bp"
                            )[:500],
                            created_at=_now(),
                        )
                        session.add(record)
                        session.flush()
                        return self._billing_dict(record)
                    wallet = self._get_wallet_locked(session, owner)
                    wallet.balance_cents = int(wallet.balance_cents or 0) - amount
                    wallet.updated_at = _now()
                    record = UserBillingRecordModel(
                        user_id=owner,
                        call_id=call_id,
                        endpoint=str(endpoint or "")[:200],
                        model=model[:200],
                        unit=unit,
                        quantity=int(quantity),
                        unit_price_cents=unit_price,
                        amount_cents=int(amount),
                        status="charged",
                        description=(
                            f"{unit} × {quantity} · 单价 {unit_price} 分"
                            f" · {rate_label} · 组特殊倍率 {special_bp}bp"
                            f" · 套餐折扣 {plan_discount_bp}bp"
                        )[:500],
                        created_at=_now(),
                    )
                    session.add(record)
                    session.flush()
                    self._append_ledger(
                        session,
                        user_id=owner,
                        kind="consume",
                        amount_cents=-int(amount),
                        balance_after_cents=wallet.balance_cents,
                        idempotency_key=f"consume:{call_id}",
                        description=f"调用扣费 · {model}",
                        ref_type="call",
                        ref_id=call_id,
                    )
                    key_id = _clean(identity.get("id"))
                    if key_id:
                        usage_row = session.get(UserKeyQuotaUsageModel, key_id)
                        if usage_row is None:
                            usage_row = UserKeyQuotaUsageModel(
                                key_id=key_id, user_id=owner, spent_cents=0, updated_at=_now()
                            )
                            session.add(usage_row)
                        usage_row.user_id = owner
                        usage_row.spent_cents = int(usage_row.spent_cents or 0) + int(amount)
                        usage_row.updated_at = _now()
                    return self._billing_dict(record)
        except Exception as exc:  # never break the response/log path
            try:
                logger.warning(
                    {
                        "event": "user_billing_charge_failed",
                        "call_id": call_id if isinstance(call_id, str) else "",
                        "model": model if isinstance(model, str) else "",
                        "error_type": type(exc).__name__,
                        "error": str(exc)[:300],
                    }
                )
            except Exception:
                pass
            return None

    # Backwards-friendly alias used by potential direct callers/tests.
    bill_logged_call = charge_call

    def charge_logged_call(self, **kwargs: Any) -> dict[str, Any] | None:
        return self.charge_call(**kwargs)

    # ------------------------------------------------------------------
    # group model visibility helper (for the API layer / lead integration)
    # ------------------------------------------------------------------
    def model_allowed(self, user_id: str, model: str) -> bool:
        with self.Session() as session:
            user = session.get(UserAccountModel, str(user_id))
            if user is None:
                return False
            group = self._resolve_group_for_user(session, user)
            if group is None or not group.allowed_models:
                return True
            allowed = _allowed_models_list(group.allowed_models)
            name = _clean(model)
            for pattern in allowed:
                if pattern == "*" or pattern == name:
                    return True
                if pattern.endswith("*") and name.startswith(pattern[:-1]):
                    return True
            return False


user_billing_service = UserBillingService()


# ----------------------------------------------------------------------
# module-level conveniences used by other modules (epay, log hook, routes)
# ----------------------------------------------------------------------
def charge_logged_call(
    identity: Mapping[str, Any] | None,
    *,
    call_id: str,
    endpoint: str,
    model: str,
    status: str = "success",
    detail: Mapping[str, Any] | None = None,
    result: object = None,
    extra: object = None,
    usage_hint: Mapping[str, Any] | None = None,
) -> dict[str, Any] | None:
    return user_billing_service.charge_call(
        identity=identity,
        call_id=call_id,
        endpoint=endpoint,
        model=model,
        status=status,
        detail=detail,
        result=result,
        extra=extra,
        usage_hint=usage_hint,
    )


def preflight_call(identity: Mapping[str, Any] | None, model: str) -> None:
    """Module-level wrapper used by LoggedCall.run before an upstream call."""
    user_billing_service.preflight_call(identity, model)


def create_topup_order(
    user_id: str, amount_cents: int, *, provider: str = "", pay_url: str = ""
) -> dict[str, Any]:
    return user_billing_service.create_topup_order(
        user_id, amount_cents, provider=provider, pay_url=pay_url
    )


def create_plan_order(
    user_id: str, plan_id: int, *, provider: str = "", pay_url: str = ""
) -> dict[str, Any]:
    return user_billing_service.create_plan_order(
        user_id, plan_id, provider=provider, pay_url=pay_url
    )


def mark_recharge_order_paid(
    order_id: str, *, provider_trade_no: str = "", provider: str = "epay"
) -> dict[str, Any] | None:
    return user_billing_service.mark_recharge_order_paid(
        order_id, provider_trade_no=provider_trade_no, provider=provider
    )


def get_recharge_order(order_id: str) -> dict[str, Any] | None:
    return user_billing_service.get_recharge_order(order_id)


def find_recharge_order_by_provider_order(provider_order: str) -> dict[str, Any] | None:
    return user_billing_service.find_recharge_order_by_provider_order(provider_order)


def seed_defaults() -> dict[str, Any]:
    return user_billing_service.seed_defaults()


def list_prices() -> list[dict[str, Any]]:
    return user_billing_service.list_prices()


__all__ = [
    "BillingError",
    "InsufficientBalanceError",
    "ConflictError",
    "NotFoundError",
    "UserBillingService",
    "user_billing_service",
    "PRICING_UNITS",
    "DEFAULT_PRICE_CENTS",
    "preflight_call",
    "charge_logged_call",
    "create_topup_order",
    "create_plan_order",
    "mark_recharge_order_paid",
    "get_recharge_order",
    "find_recharge_order_by_provider_order",
    "seed_defaults",
    "list_prices",
    "auto_unit_for_model",
]


def auto_unit_for_model(model: str) -> str:
    """Public helper: image model -> image, name contains video -> video_second, else token."""
    return _auto_unit(model)
