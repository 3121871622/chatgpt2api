"""Admin endpoints for portal users, groups, prices, plans and recharge orders."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field

from api.support import require_admin
from services.user_billing_service import (
    BillingError,
    ConflictError,
    NotFoundError,
    user_billing_service,
)


class UserPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: str | None = Field(default=None, max_length=120)
    group_id: int | None = None
    status: str | None = None


class WalletAdjustRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount_cents: int = Field(ge=-100_000_000, le=100_000_000)
    note: str = Field(default="", max_length=500)


class GroupCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    multiplier_bp: int = 10000
    allowed_models: Any = None
    enabled: bool = True


class GroupPatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str | None = None
    name: str | None = None
    description: str | None = None
    multiplier_bp: int | None = None
    allowed_models: Any = None
    enabled: bool | None = None
    is_default: bool | None = None


class PricePutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    unit: str
    price_cents: int = Field(ge=0, le=100_000_000)
    enabled: bool = True
    note: str = Field(default="", max_length=240)


class GroupSpecialRateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    multiplier: float | None = Field(default=None, ge=0, le=10)
    multiplier_bp: int | None = Field(default=None, ge=0, le=100000)


class PlanCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    price_cents: int = Field(default=0, ge=0, le=100_000_000)
    duration_days: int = Field(default=30, ge=1, le=3650)
    discount_bp: int = Field(default=10000, ge=0, le=100000)
    included_cents: int = Field(default=0, ge=0, le=100_000_000)
    enabled: bool = True


class PlanPatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str | None = None
    name: str | None = None
    description: str | None = None
    price_cents: int | None = Field(default=None, ge=0, le=100_000_000)
    duration_days: int | None = Field(default=None, ge=1, le=3650)
    discount_bp: int | None = Field(default=None, ge=0, le=100000)
    included_cents: int | None = Field(default=None, ge=0, le=100_000_000)
    enabled: bool | None = None


class MarkPaidRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider_trade_no: str = Field(default="", max_length=128)
    provider: str = Field(default="manual", max_length=24)


def _raise(exc: Exception) -> None:
    if isinstance(exc, NotFoundError):
        raise HTTPException(status_code=404, detail={"error": str(exc)}) from exc
    if isinstance(exc, ConflictError):
        raise HTTPException(status_code=409, detail={"error": str(exc)}) from exc
    if isinstance(exc, BillingError):
        raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
    raise exc


def _admin_user_key_view(item: dict[str, Any]) -> dict[str, Any]:
    """Safe key projection for the admin user-detail drawer."""
    prefix = ""
    if item.get("key_available"):
        try:
            from services.auth_service import auth_service

            raw = auth_service.get_key_secret(str(item.get("id") or ""), role="user")
            if raw:
                prefix = f"{raw[:8]}…"
        except Exception:
            prefix = ""
    return {
        "id": str(item.get("id") or ""),
        "name": str(item.get("name") or ""),
        "enabled": bool(item.get("enabled", True)),
        "created_at": str(item.get("created_at") or ""),
        "last_used_at": str(item.get("last_used_at") or ""),
        "expires_at": str(item.get("expires_at") or ""),
        "key_prefix": prefix,
        "key_available": bool(item.get("key_available")),
    }


def _admin_user_detail(user_id: str) -> dict[str, Any]:
    from services.auth_service import auth_service
    from services.user_portal_service import user_portal_service

    user = user_portal_service.get_user(user_id)
    if user is None:
        raise NotFoundError("用户不存在")
    summary = user_billing_service.summary(user_id)
    usage_summary = dict(summary.get("usage") or {})
    summary.pop("usage", None)
    keys = [
        _admin_user_key_view(item)
        for item in auth_service.list_keys(role="user", owner_user_id=user_id)
    ]
    return {
        "user": user,
        **summary,
        "usage_summary": usage_summary,
        "keys": keys,
        "ledger": user_billing_service.ledger(user_id, limit=50),
        "usage": user_billing_service.billing_records(user_id, limit=50),
        "orders": user_billing_service.orders(user_id, limit=20),
    }


def create_router() -> APIRouter:
    router = APIRouter()

    # ---- users -----------------------------------------------------
    @router.get("/api/admin/users")
    async def admin_list_users(
        query: str = "",
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        return await run_in_threadpool(
            user_billing_service.list_users, query=query, limit=limit, offset=offset
        )

    @router.patch("/api/admin/users/{user_id}")
    async def admin_update_user(
        user_id: str,
        body: UserPatch,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        updates = body.model_dump(exclude_unset=True)
        if not updates:
            raise HTTPException(status_code=400, detail={"error": "没有需要更新的字段"})
        try:
            item = await run_in_threadpool(user_billing_service.update_user, user_id, updates)
        except Exception as exc:
            _raise(exc)
        return {"item": item}

    @router.post("/api/admin/users/{user_id}/wallet-adjust")
    async def admin_adjust_wallet(
        user_id: str,
        body: WalletAdjustRequest,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        try:
            result = await run_in_threadpool(
                user_billing_service.adjust_balance,
                user_id,
                body.amount_cents,
                note=body.note,
            )
        except Exception as exc:
            _raise(exc)
        return result

    @router.get("/api/admin/users/{user_id}/detail")
    async def admin_user_detail(
        user_id: str,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        try:
            return await run_in_threadpool(_admin_user_detail, user_id)
        except Exception as exc:
            _raise(exc)

    # ---- groups ----------------------------------------------------
    @router.get("/api/admin/user-groups")
    async def admin_list_groups(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return {"items": await run_in_threadpool(user_billing_service.list_groups)}

    @router.post("/api/admin/user-groups")
    async def admin_create_group(
        body: GroupCreateRequest,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        try:
            item = await run_in_threadpool(
                user_billing_service.create_group,
                code=body.code,
                name=body.name,
                description=body.description,
                multiplier_bp=body.multiplier_bp,
                allowed_models=body.allowed_models,
                enabled=body.enabled,
            )
        except Exception as exc:
            _raise(exc)
        return {"item": item}

    @router.patch("/api/admin/user-groups/{group_id}")
    async def admin_update_group(
        group_id: int,
        body: GroupPatchRequest,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        updates = body.model_dump(exclude_unset=True)
        if not updates:
            raise HTTPException(status_code=400, detail={"error": "没有需要更新的字段"})
        try:
            item = await run_in_threadpool(user_billing_service.update_group, group_id, updates)
        except Exception as exc:
            _raise(exc)
        return {"item": item}

    @router.delete("/api/admin/user-groups/{group_id}")
    async def admin_delete_group(group_id: int, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        try:
            return await run_in_threadpool(user_billing_service.delete_group, group_id)
        except Exception as exc:
            _raise(exc)

    # ---- model prices ---------------------------------------------
    @router.get("/api/admin/model-prices")
    async def admin_list_prices(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return {"items": await run_in_threadpool(user_billing_service.list_prices)}

    @router.post("/api/admin/model-prices/seed-defaults")
    async def admin_seed_prices(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return await run_in_threadpool(user_billing_service.seed_defaults)

    @router.put("/api/admin/model-prices/{model:path}")
    async def admin_put_price(
        model: str,
        body: PricePutRequest,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        try:
            item = await run_in_threadpool(
                user_billing_service.upsert_price,
                model,
                unit=body.unit,
                price_cents=body.price_cents,
                enabled=body.enabled,
                note=body.note,
            )
        except Exception as exc:
            _raise(exc)
        return {"item": item}

    # ---- plans -----------------------------------------------------
    @router.get("/api/admin/plans")
    async def admin_list_plans(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return {"items": await run_in_threadpool(user_billing_service.list_plans)}

    @router.post("/api/admin/plans")
    async def admin_create_plan(
        body: PlanCreateRequest,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        try:
            item = await run_in_threadpool(
                user_billing_service.create_plan,
                code=body.code,
                name=body.name,
                description=body.description,
                price_cents=body.price_cents,
                duration_days=body.duration_days,
                discount_bp=body.discount_bp,
                included_cents=body.included_cents,
                enabled=body.enabled,
            )
        except Exception as exc:
            _raise(exc)
        return {"item": item}

    @router.patch("/api/admin/plans/{plan_id}")
    async def admin_update_plan(
        plan_id: int,
        body: PlanPatchRequest,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        updates = body.model_dump(exclude_unset=True)
        if not updates:
            raise HTTPException(status_code=400, detail={"error": "没有需要更新的字段"})
        try:
            item = await run_in_threadpool(user_billing_service.update_plan, plan_id, updates)
        except Exception as exc:
            _raise(exc)
        return {"item": item}

    @router.delete("/api/admin/plans/{plan_id}")
    async def admin_delete_plan(plan_id: int, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        try:
            return await run_in_threadpool(user_billing_service.delete_plan, plan_id)
        except Exception as exc:
            _raise(exc)

    # ---- recharge orders ------------------------------------------
    @router.get("/api/admin/recharge-orders")
    async def admin_list_orders(
        status: str = "",
        limit: int = Query(default=100, ge=1, le=500),
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        return await run_in_threadpool(user_billing_service.admin_orders, status=status, limit=limit)

    @router.post("/api/admin/recharge-orders/{order_id}/mark-paid")
    async def admin_mark_paid(
        order_id: str,
        body: MarkPaidRequest | None = None,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        payload = body or MarkPaidRequest()
        try:
            order = await run_in_threadpool(
                user_billing_service.mark_recharge_order_paid,
                order_id,
                provider_trade_no=payload.provider_trade_no,
                provider=payload.provider,
            )
        except Exception as exc:
            _raise(exc)
        if order is None:
            raise HTTPException(status_code=404, detail={"error": "订单不存在"})
        return {"order": order}

    @router.get("/api/admin/billing-records")
    async def admin_billing_records(
        limit: int = Query(default=100, ge=1, le=500),
        user_id: str = "",
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        return {
            "items": await run_in_threadpool(
                user_billing_service.all_billing_records, limit=limit, user_id=user_id
            )
        }

    @router.get("/api/admin/group-special-rates")
    async def admin_list_group_special_rates(
        group_id: int | None = Query(default=None, ge=1),
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        return {
            "items": await run_in_threadpool(
                user_billing_service.list_group_special_rates, group_id
            )
        }

    @router.put("/api/admin/group-special-rates/{group_id}/{model:path}")
    async def admin_set_group_special_rate(
        group_id: int,
        model: str,
        body: GroupSpecialRateRequest,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        if body.multiplier is not None:
            bp = int(round(float(body.multiplier) * 10000))
        elif body.multiplier_bp is not None:
            bp = int(body.multiplier_bp)
        else:
            raise HTTPException(status_code=400, detail={"error": "请填写倍率"})
        try:
            return await run_in_threadpool(
                user_billing_service.set_group_special_rate, group_id, model, bp
            )
        except Exception as exc:
            _raise(exc)

    @router.delete("/api/admin/group-special-rates/{group_id}/{model:path}")
    async def admin_delete_group_special_rate(
        group_id: int,
        model: str,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        try:
            return await run_in_threadpool(
                user_billing_service.delete_group_special_rate, group_id, model
            )
        except Exception as exc:
            _raise(exc)

    return router
