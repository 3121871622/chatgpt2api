"""User-facing announcements and redemption endpoints (1.9.92)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict

from services.user_announcement_service import user_announcement_service
from services.user_audit_service import user_audit_service
from services.user_checkin_service import CheckinError, user_checkin_service
from services.user_portal_service import require_portal_user
from services.user_redemption_service import RedemptionError, user_redemption_service


class RedeemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str


def create_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/user/announcements")
    def list_announcements(user: dict[str, Any] = Depends(require_portal_user)):
        return {"items": user_announcement_service.list_public()}

    @router.get("/api/user/audit-logs")
    def list_my_audit_logs(
        limit: int = Query(default=100, ge=1, le=200),
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        return {"items": user_audit_service.list_user_logs(user["id"], limit=limit)}

    @router.post("/api/user/redemptions/redeem")
    def redeem_code(body: RedeemRequest, user: dict[str, Any] = Depends(require_portal_user)):
        try:
            result = user_redemption_service.redeem(user["id"], body.code)
        except RedemptionError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        user_audit_service.record(
            user,
            "redemption.redeem",
            target_type="redemption",
            target_id=str(result.get("redemption", {}).get("id") or ""),
            summary=f"用户兑换 {result.get('amount_cents', 0)} 分钱包金额",
        )
        return result

    @router.get("/api/user/checkin")
    def checkin_status(user: dict[str, Any] = Depends(require_portal_user)):
        return user_checkin_service.status(user["id"])

    @router.post("/api/user/checkin")
    def daily_checkin(user: dict[str, Any] = Depends(require_portal_user)):
        try:
            result = user_checkin_service.checkin(user["id"])
        except CheckinError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        if not result.get("already_checked_in"):
            user_audit_service.record(
                user,
                "user.checkin",
                target_type="user",
                target_id=str(user.get("id") or ""),
                summary=f"每日签到，获得 {int(result.get('reward_cents') or 0)} 分余额奖励",
                detail={"date": result.get("date"), "reward_cents": result.get("reward_cents")},
            )
        return result

    return router
