"""User referral / invite endpoints (1.9.100)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, Query

from api.support import require_admin
from services.user_portal_service import require_portal_user
from services.user_referral_service import ReferralError, user_referral_service


def create_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/user/referral")
    def my_referral(user: dict[str, Any] = Depends(require_portal_user)):
        from fastapi import HTTPException

        try:
            return user_referral_service.user_center(user["id"])
        except ReferralError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    @router.get("/api/admin/referrals")
    def admin_referrals(
        authorization: str | None = Header(default=None),
        limit: int = Query(default=100, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
        search: str = Query(default="", max_length=200),
    ):
        require_admin(authorization)
        return user_referral_service.admin_overview(limit=limit, offset=offset, search=search)

    return router
