"""Admin APIs for redemptions, rates, announcements and audit logs (1.9.92)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from api.support import require_admin
from services.user_announcement_service import AnnouncementError, user_announcement_service
from services.user_audit_service import user_audit_service
from services.user_billing_service import BillingError, NotFoundError, user_billing_service
from services.user_redemption_service import RedemptionError, user_redemption_service


class RedemptionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount_cents: int = Field(ge=1, le=100_000_000)
    count: int = Field(default=1, ge=1, le=100)
    name: str = Field(default="", max_length=120)
    expires_at: str = Field(default="", max_length=40)
    code: str = Field(default="", max_length=64)


class RedemptionEnabledRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


class MultiplierRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    multiplier: float | None = Field(default=None, ge=0, le=10)
    multiplier_bp: int | None = Field(default=None, ge=0, le=100000)


class AnnouncementRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=10000)
    tone: str = Field(default="info", max_length=16)
    enabled: bool = True
    pinned: bool = False
    starts_at: str = Field(default="", max_length=40)
    expires_at: str = Field(default="", max_length=40)


def _ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",", 1)[0].strip()[:80]
    return str(request.client.host if request.client else "")[:80]


def _multiplier_bp(body: MultiplierRequest) -> int:
    if body.multiplier is not None:
        return int(round(float(body.multiplier) * 10000))
    if body.multiplier_bp is not None:
        return int(body.multiplier_bp)
    raise HTTPException(status_code=400, detail={"error": "请填写倍率"})


def _raise(exc: Exception) -> None:
    if isinstance(exc, NotFoundError):
        raise HTTPException(status_code=404, detail={"error": str(exc)}) from exc
    if isinstance(exc, (BillingError, RedemptionError, AnnouncementError)):
        raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
    raise exc


def create_router() -> APIRouter:
    router = APIRouter()

    # ------------------------------------------------------------ redemptions
    @router.get("/api/admin/redemptions")
    def admin_list_redemptions(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return {"items": user_redemption_service.list_codes()}

    @router.post("/api/admin/redemptions")
    def admin_create_redemptions(
        body: RedemptionCreateRequest,
        request: Request,
        authorization: str | None = Header(default=None),
    ):
        identity = require_admin(authorization)
        try:
            cards = user_redemption_service.create_codes(
                amount_cents=body.amount_cents,
                count=body.count,
                name=body.name,
                expires_at=body.expires_at,
                code=body.code,
            )
        except Exception as exc:
            _raise(exc)
        user_audit_service.record(
            identity,
            "redemption.create",
            target_type="redemption",
            target_id=",".join(str(item["id"]) for item in cards)[:160],
            summary=f"创建 {len(cards)} 个兑换码，每个 {body.amount_cents} 分",
            detail={"count": len(cards), "amount_cents": body.amount_cents},
            ip=_ip(request),
        )
        return {"items": cards}

    @router.post("/api/admin/redemptions/{code_id}/enabled")
    def admin_redemption_enabled(
        code_id: int,
        body: RedemptionEnabledRequest,
        request: Request,
        authorization: str | None = Header(default=None),
    ):
        identity = require_admin(authorization)
        try:
            item = user_redemption_service.set_enabled(code_id, body.enabled)
        except Exception as exc:
            _raise(exc)
        user_audit_service.record(
            identity,
            "redemption.enabled",
            target_type="redemption",
            target_id=str(code_id),
            summary=f"兑换码 #{code_id} " + ("启用" if body.enabled else "停用"),
            ip=_ip(request),
        )
        return item

    @router.delete("/api/admin/redemptions/{code_id}")
    def admin_delete_redemption(
        code_id: int,
        request: Request,
        authorization: str | None = Header(default=None),
    ):
        identity = require_admin(authorization)
        try:
            result = user_redemption_service.delete_code(code_id)
        except Exception as exc:
            _raise(exc)
        user_audit_service.record(
            identity,
            "redemption.delete",
            target_type="redemption",
            target_id=str(code_id),
            summary=f"删除兑换码 #{code_id}",
            ip=_ip(request),
        )
        return result

    # --------------------------------------------------------- user rates
    @router.get("/api/admin/user-rate-overrides")
    def admin_list_user_rates(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return {"items": user_billing_service.list_user_rate_overrides()}

    @router.put("/api/admin/user-rate-overrides/{user_id}")
    def admin_set_user_rate(
        user_id: str,
        body: MultiplierRequest,
        request: Request,
        authorization: str | None = Header(default=None),
    ):
        identity = require_admin(authorization)
        try:
            item = user_billing_service.set_user_rate_override(user_id, _multiplier_bp(body))
        except Exception as exc:
            _raise(exc)
        user_audit_service.record(
            identity,
            "user_rate.set",
            target_type="user",
            target_id=user_id,
            summary=f"设置用户专属倍率 {item.get('multiplier')} 倍",
            detail={"multiplier_bp": item.get("multiplier_bp")},
            ip=_ip(request),
        )
        return item

    @router.delete("/api/admin/user-rate-overrides/{user_id}")
    def admin_delete_user_rate(
        user_id: str,
        request: Request,
        authorization: str | None = Header(default=None),
    ):
        identity = require_admin(authorization)
        try:
            result = user_billing_service.delete_user_rate_override(user_id)
        except Exception as exc:
            _raise(exc)
        user_audit_service.record(
            identity,
            "user_rate.delete",
            target_type="user",
            target_id=user_id,
            summary="清除用户专属倍率",
            ip=_ip(request),
        )
        return result

    # ----------------------------------------------- group topup rates
    @router.get("/api/admin/group-topup-rates")
    def admin_list_topup_rates(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return {"items": user_billing_service.list_group_topup_rates()}

    @router.put("/api/admin/group-topup-rates/{group_id}")
    def admin_set_topup_rate(
        group_id: int,
        body: MultiplierRequest,
        request: Request,
        authorization: str | None = Header(default=None),
    ):
        identity = require_admin(authorization)
        try:
            item = user_billing_service.set_group_topup_rate(group_id, _multiplier_bp(body))
        except Exception as exc:
            _raise(exc)
        user_audit_service.record(
            identity,
            "topup_rate.set",
            target_type="user_group",
            target_id=str(group_id),
            summary=f"设置分组充值倍率 {item.get('multiplier')} 倍",
            detail={"multiplier_bp": item.get("multiplier_bp")},
            ip=_ip(request),
        )
        return item

    @router.delete("/api/admin/group-topup-rates/{group_id}")
    def admin_delete_topup_rate(
        group_id: int,
        request: Request,
        authorization: str | None = Header(default=None),
    ):
        identity = require_admin(authorization)
        try:
            result = user_billing_service.delete_group_topup_rate(group_id)
        except Exception as exc:
            _raise(exc)
        user_audit_service.record(
            identity,
            "topup_rate.delete",
            target_type="user_group",
            target_id=str(group_id),
            summary="清除分组充值倍率",
            ip=_ip(request),
        )
        return result

    # ----------------------------------------------------------- announcements
    @router.get("/api/admin/announcements")
    def admin_list_announcements(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return {"items": user_announcement_service.list_admin()}

    @router.post("/api/admin/announcements")
    def admin_create_announcement(
        body: AnnouncementRequest,
        request: Request,
        authorization: str | None = Header(default=None),
    ):
        identity = require_admin(authorization)
        try:
            item = user_announcement_service.create(body.model_dump())
        except Exception as exc:
            _raise(exc)
        user_audit_service.record(
            identity,
            "announcement.create",
            target_type="announcement",
            target_id=str(item.get("id") or ""),
            summary=f"创建公告「{item.get('title') or ''}」",
            ip=_ip(request),
        )
        return item

    @router.put("/api/admin/announcements/{announcement_id}")
    def admin_update_announcement(
        announcement_id: int,
        body: AnnouncementRequest,
        request: Request,
        authorization: str | None = Header(default=None),
    ):
        identity = require_admin(authorization)
        try:
            item = user_announcement_service.update(announcement_id, body.model_dump())
        except Exception as exc:
            _raise(exc)
        user_audit_service.record(
            identity,
            "announcement.update",
            target_type="announcement",
            target_id=str(announcement_id),
            summary=f"更新公告「{item.get('title') or ''}」",
            ip=_ip(request),
        )
        return item

    @router.delete("/api/admin/announcements/{announcement_id}")
    def admin_delete_announcement(
        announcement_id: int,
        request: Request,
        authorization: str | None = Header(default=None),
    ):
        identity = require_admin(authorization)
        try:
            result = user_announcement_service.delete(announcement_id)
        except Exception as exc:
            _raise(exc)
        user_audit_service.record(
            identity,
            "announcement.delete",
            target_type="announcement",
            target_id=str(announcement_id),
            summary=f"删除公告 #{announcement_id}",
            ip=_ip(request),
        )
        return result

    # ---------------------------------------------------------------- audit
    @router.get("/api/admin/audit-logs")
    def admin_list_audit_logs(
        query: str = Query(default="", max_length=120),
        action: str = Query(default="", max_length=80),
        limit: int = Query(default=200, ge=1, le=500),
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        return {
            "items": user_audit_service.list_logs(query=query, action=action, limit=limit)
        }

    return router
