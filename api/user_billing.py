"""User portal billing endpoints (wallet, pricing, plans, topup orders)."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field

from services.user_billing_service import (
    BillingError,
    InsufficientBalanceError,
    NotFoundError,
    user_billing_service,
)
from services.user_security_service import SecurityError, user_security_service
from services.model_channel_service import model_channel_service
from services.model_profile_service import model_profile_service
from services.model_vendor_service import model_vendor_service
from services.public_status_service import public_status_service
from services.user_monitor_health import health_from_counts, health_history
from services.user_call_detail_service import enrich_usage_items
from utils.log import logger


class TopupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount_cents: int = Field(ge=1, le=100_000_000)
    channel: str = Field(default="", max_length=24)
    provider: str = Field(default="", max_length=24)
    pay_url: str = Field(default="", max_length=2000)


class GroupSelectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    group_id: int = Field(ge=1)


def _portal_user(request: Request) -> dict[str, Any]:
    """Resolve the current portal user via task-17's shared dependency."""
    from services import user_portal_service

    user = user_portal_service.require_portal_user(request)
    if isinstance(user, Mapping):
        return dict(user)
    if hasattr(user, "__dict__"):
        return {
            key: getattr(user, key)
            for key in ("id", "email", "display_name", "group_id", "status")
            if hasattr(user, key)
        }
    raise HTTPException(status_code=401, detail={"error": "请先登录"}) from None


def _user_id(user: Mapping[str, Any]) -> str:
    value = str(user.get("id") or user.get("user_id") or "").strip()
    if not value:
        raise HTTPException(status_code=401, detail={"error": "请先登录"})
    return value


def _raise(exc: Exception) -> None:
    if isinstance(exc, NotFoundError):
        raise HTTPException(status_code=404, detail={"error": str(exc)}) from exc
    if isinstance(exc, InsufficientBalanceError):
        raise HTTPException(
            status_code=402,
            detail={"error": str(exc), "code": "insufficient_balance"},
        ) from exc
    if isinstance(exc, BillingError):
        raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
    raise exc


def _try_epay_pay_url(order: dict[str, Any], channel: str = "") -> str:
    """Optional integration point implemented by the epay task.

    Kept tolerant of absent module/disabled settings so the whole portal stays
    usable with manual order settlement until epay is wired in.
    """
    try:
        from services import epay_service  # type: ignore
    except Exception:
        return ""
    try:
        is_enabled = getattr(epay_service, "is_enabled", None)
        if callable(is_enabled) and not is_enabled():
            return ""
        builder = getattr(epay_service, "create_payment_url", None)
        if not callable(builder):
            return ""
        payload = dict(order)
        if str(channel or "").strip():
            payload["channel"] = str(channel).strip().lower()
        result = builder(payload)
        if isinstance(result, str):
            return result
        if isinstance(result, Mapping):
            return str(result.get("pay_url") or result.get("url") or "")
    except Exception as exc:
        logger.warning(
            {"event": "user_billing_epay_pay_url_failed", "order": order.get("id"), "error": str(exc)[:300]}
        )
    return ""


def create_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/user/billing/summary")
    async def billing_summary(request: Request):
        user = _portal_user(request)
        try:
            return await run_in_threadpool(user_billing_service.summary, _user_id(user))
        except Exception as exc:
            _raise(exc)

    @router.get("/api/user/billing/ledger")
    async def billing_ledger(
        request: Request,
        limit: int = Query(default=50, ge=1, le=200),
    ):
        user = _portal_user(request)
        try:
            items = await run_in_threadpool(user_billing_service.ledger, _user_id(user), limit=limit)
        except Exception as exc:
            _raise(exc)
        return {"items": items}

    @router.get("/api/user/billing/usage")
    async def billing_usage(
        request: Request,
        limit: int = Query(default=50, ge=1, le=200),
    ):
        user = _portal_user(request)
        try:
            items = await run_in_threadpool(
                user_billing_service.billing_records, _user_id(user), limit=limit
            )
            items = await run_in_threadpool(enrich_usage_items, items)
        except Exception as exc:
            _raise(exc)
        return {"items": items}

    @router.get("/api/user/pricing/groups")
    async def user_pricing_groups(request: Request):
        user = _portal_user(request)
        uid = _user_id(user)

        def _load() -> dict[str, Any]:
            summary = user_billing_service.summary(uid)
            current_id = (summary.get("group") or {}).get("id")
            groups = []
            for group in user_billing_service.list_groups():
                if group.get("enabled") is False:
                    continue
                groups.append({
                    "id": group.get("id"),
                    "code": group.get("code"),
                    "name": group.get("name"),
                    "description": group.get("description") or "",
                    "multiplier_bp": group.get("multiplier_bp", 10000),
                    "is_default": bool(group.get("is_default")),
                    "current": group.get("id") == current_id,
                })
            return {"items": groups, "current_group_id": current_id}

        return await run_in_threadpool(_load)

    @router.post("/api/user/pricing/group")
    async def user_pricing_select_group(request: Request, body: GroupSelectRequest):
        user = _portal_user(request)
        uid = _user_id(user)
        try:
            group = await run_in_threadpool(
                user_billing_service.select_user_group, uid, body.group_id
            )
        except Exception as exc:
            _raise(exc)
        return {"group": group}

    @router.get("/api/user/pricing")
    async def user_pricing(
        request: Request, group_id: int | None = Query(default=None, ge=1)
    ):
        user = _portal_user(request)
        uid = _user_id(user)

        def _load() -> list[dict[str, Any]]:
            group_code = ""
            if group_id is None:
                items = user_billing_service.pricing_for_user(uid)
                group_code = str((user_billing_service.summary(uid).get("group") or {}).get("code") or "")
            else:
                items = user_billing_service.pricing_for_group(group_id)
                for group in user_billing_service.list_groups():
                    if str(group.get("id")) == str(group_id):
                        group_code = str(group.get("code") or "")
                        break
            counts = model_channel_service.enabled_model_counts()
            group_counts = model_channel_service.enabled_model_counts(group_code) if group_code else counts
            vendor_meta = model_vendor_service.vendor_meta()
            snapshot = public_status_service.snapshot("24h")
            health_by_model = {
                str(row.get("model") or ""): row
                for row in snapshot.get("models") or []
            }
            merged: list[dict[str, Any]] = []
            for item in items:
                if item.get("enabled") is False:
                    continue
                model = str(item.get("model") or "")
                channel_count = int(counts.get(model, 0))
                if channel_count and group_code and not group_counts.get(model, 0):
                    continue
                detail = model_profile_service.get_detail(model)
                for key, value in detail.items():
                    item.setdefault(key, value)
                item["channel_count"] = int(group_counts.get(model, 0)) if group_code else channel_count
                health_row = health_by_model.get(model) or {}
                item["health"] = {
                    **health_from_counts(health_row),
                    "history": health_history(health_row),
                }
                vendor_key = str(item.get("vendor") or "站点模型").strip().casefold()
                vendor = vendor_meta.get(vendor_key) or {}
                item["vendor_icon"] = str(vendor.get("icon") or "")
                item["vendor_color"] = str(vendor.get("color") or "")
                merged.append(item)
            merged.sort(
                key=lambda row: (
                    int(row.get("sort_order") or 0),
                    str(row.get("display_name") or row.get("model") or "").lower(),
                )
            )
            return merged

        items = await run_in_threadpool(_load)
        return {"items": items}

    @router.get("/api/user/plans")
    async def user_plans(request: Request):
        _portal_user(request)
        items = await run_in_threadpool(user_billing_service.list_plans)
        return {"items": items}

    @router.post("/api/user/plans/{plan_id}/subscribe")
    async def subscribe_plan(plan_id: int, request: Request):
        user = _portal_user(request)
        try:
            user_security_service.require_sensitive_action(
                user["id"], request.headers.get("X-Secondary-Token", "")
            )
        except SecurityError as exc:
            raise HTTPException(
                status_code=403,
                detail={"error": str(exc), "code": "secondary_password_required"},
            ) from exc
        try:
            return await run_in_threadpool(user_billing_service.subscribe, _user_id(user), plan_id)
        except Exception as exc:
            _raise(exc)

    @router.post("/api/user/wallet/topup")
    async def wallet_topup(body: TopupRequest, request: Request):
        user = _portal_user(request)
        channel = str(body.channel or "").strip().lower()
        if channel:
            from services.epay_service import epay_service

            public = await run_in_threadpool(epay_service.public_settings)
            if channel not in list(public.get("channels") or []):
                raise HTTPException(status_code=400, detail={"error": "不支持的支付方式"})
        try:
            order = await run_in_threadpool(
                user_billing_service.create_topup_order,
                _user_id(user),
                body.amount_cents,
                provider=body.provider,
                pay_url=body.pay_url,
            )
        except Exception as exc:
            _raise(exc)
        if not order.get("pay_url"):
            pay_url = await run_in_threadpool(_try_epay_pay_url, order, channel)
            if pay_url:
                try:
                    order = await run_in_threadpool(
                        user_billing_service.attach_order_payment,
                        order["id"],
                        pay_url,
                        "epay",
                    )
                except Exception as exc:
                    _raise(exc)
        return {"order": order, "payment_enabled": bool(order.get("pay_url"))}

    @router.get("/api/user/wallet/payment-options")
    async def wallet_payment_options(request: Request):
        _portal_user(request)
        from services.epay_service import epay_service

        public = await run_in_threadpool(epay_service.public_settings)
        return {
            "available": bool(public.get("available")),
            "enabled": bool(public.get("enabled")),
            "mode": str(public.get("mode") or "disabled"),
            "channels": list(public.get("channels") or []),
            "default_channel": str(public.get("default_channel") or ""),
            "min_amount_cents": int(public.get("min_amount_cents") or 0),
            "amount_options_cents": list(public.get("amount_options_cents") or []),
        }

    @router.get("/api/user/wallet/orders")
    async def wallet_orders(
        request: Request,
        limit: int = Query(default=20, ge=1, le=100),
    ):
        user = _portal_user(request)
        try:
            items = await run_in_threadpool(user_billing_service.orders, _user_id(user), limit=limit)
        except Exception as exc:
            _raise(exc)
        return {"items": items}

    return router
