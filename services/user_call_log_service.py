"""Admin user-call log enrichment: join call logs to wallet billing rows.

The technical call log (``log_service``) stays untouched.  This module is
only used by the new ``/api/admin/user-call-logs`` / ``user-call-stats``
endpoints.  Billing amounts live in the durable ``portal_user_billing_records``
table, keyed by ``call_id``; logs may be pruned, so money totals never rely on
the log table.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import case, func, select

from services.storage.user_center_models import UserBillingRecordModel, UserRechargeOrderModel
from services.user_billing_service import user_billing_service
from utils.timezone import beijing_now

_NO_COST: None = None


def _billing_row(row: UserBillingRecordModel) -> dict[str, Any]:
    amount = int(row.amount_cents or 0)
    return {
        "amount_cents": amount,
        "net_amount_cents": amount,
        "unit": row.unit or "",
        "quantity": int(row.quantity or 0),
        "unit_price_cents": int(row.unit_price_cents or 0),
        "billing_status": row.status or ("charged" if amount else "free"),
        "description": row.description or "",
        "created_at": row.created_at or "",
    }


def attach_billing(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ids = [str(item.get("call_id") or "") for item in items if item.get("call_id")]
    if not ids:
        return [dict(item, billing=None) for item in items]
    with user_billing_service.Session() as session:
        rows = session.execute(
            select(UserBillingRecordModel).where(UserBillingRecordModel.call_id.in_(ids))
        ).scalars().all()
    by_call = {str(row.call_id): _billing_row(row) for row in rows}
    return [dict(item, billing=by_call.get(str(item.get("call_id") or ""))) for item in items]


def billing_summary(
    *,
    start_date: str = "",
    end_date: str = "",
    user_id: str = "",
    model: str = "",
    endpoint: str = "",
) -> dict[str, Any]:
    """User-scope billing/refund/recharge totals for a date range.

    Dates are inclusive Beijing-local ``YYYY-MM-DD`` strings (stored timestamps
    are Beijing-local text).  ``cost_cents``/``gross_profit_cents`` stay null
    until upstream cost capture exists; this API never pretends cost is zero.
    """
    filters = []
    if start_date:
        filters.append(func.substr(UserBillingRecordModel.created_at, 1, 10) >= start_date)
    if end_date:
        filters.append(func.substr(UserBillingRecordModel.created_at, 1, 10) <= end_date)
    if user_id:
        filters.append(UserBillingRecordModel.user_id == user_id)
    if model:
        filters.append(UserBillingRecordModel.model == model)
    if endpoint:
        filters.append(UserBillingRecordModel.endpoint == endpoint)

    amount = UserBillingRecordModel.amount_cents
    with user_billing_service.Session() as session:
        count, gross, positive, negative, users, billed, free, refunds = session.execute(
            select(
                func.count(UserBillingRecordModel.id),
                func.coalesce(func.sum(amount), 0),
                func.coalesce(func.sum(case((amount > 0, amount), else_=0)), 0),
                func.coalesce(func.sum(case((amount < 0, -amount), else_=0)), 0),
                func.count(func.distinct(UserBillingRecordModel.user_id)),
                func.count(case((amount > 0, 1))),
                func.count(case((amount == 0, 1))),
                func.count(case((amount < 0, 1))),
            ).where(*filters)
        ).one()
        recharge_filters = [UserRechargeOrderModel.status == "paid"]
        if start_date:
            recharge_filters.append(func.substr(UserRechargeOrderModel.paid_at, 1, 10) >= start_date)
        if end_date:
            recharge_filters.append(func.substr(UserRechargeOrderModel.paid_at, 1, 10) <= end_date)
        if user_id:
            recharge_filters.append(UserRechargeOrderModel.user_id == user_id)
        recharge_paid = session.execute(
            select(func.coalesce(func.sum(UserRechargeOrderModel.amount_cents), 0)).where(*recharge_filters)
        ).scalar_one()

    return {
        "billing_rows": int(count or 0),
        "billing_users": int(users or 0),
        "billed_calls": int(billed or 0),
        "free_calls": int(free or 0),
        "refund_events": int(refunds or 0),
        "gross_consumption_cents": int(positive or 0),
        "refund_cents": int(negative or 0),
        "net_revenue_cents": int(gross or 0),
        "recharge_paid_cents": int(recharge_paid or 0),
        "cost_cents": _NO_COST,
        "gross_profit_cents": None,
    }


def today_billing_summary(*, user_id: str = "", model: str = "", endpoint: str = "") -> dict[str, Any]:
    today = beijing_now().strftime("%Y-%m-%d")
    return billing_summary(start_date=today, end_date=today, user_id=user_id, model=model, endpoint=endpoint)
