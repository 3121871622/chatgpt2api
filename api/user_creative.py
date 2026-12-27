"""Cookie-authenticated creative catalog (P0)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool

from services.creative_catalog_service import creative_catalog_service
from services.user_portal_service import require_portal_user


def create_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/user/creative/catalog")
    async def user_creative_catalog(
        operation: str = Query(..., description="chat.complete | image.generate | image.edit"),
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        """Models callable for one operation in the current portal group.

        This is the cookie-session counterpart to ``/api/user/pricing``: no
        API key is required, and non-callable channel models are not exposed
        as if they were usable.
        """
        uid = str(user.get("id") or "").strip()
        if not uid:
            raise HTTPException(status_code=401, detail={"error": "请先登录"})
        return await run_in_threadpool(creative_catalog_service.list_catalog, uid, operation)

    return router
