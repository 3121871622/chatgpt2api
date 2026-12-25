"""Admin API for the epay (易支付 v1) payment settings.

Reads/writes ``data/epay_settings.json`` via ``services.epay_service``.  The
merchant key is write-only: GET returns only ``has_key`` plus a mask.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, ConfigDict

from api.support import require_admin
from services import epay_service
from utils.log import logger


class EpaySettingsPatch(BaseModel):
    # Extras are accepted so an old/new admin form can send aliases (or echo
    # back has_key/masked fields from GET) without breaking the save.  The
    # service only applies its own allow-list.
    model_config = ConfigDict(extra="allow")

    enabled: bool | None = None
    mode: str | None = None
    gateway_url: str | None = None
    pid: str | None = None
    merchant_key: str | None = None
    clear_merchant_key: bool | None = None
    notify_url: str | None = None
    return_url: str | None = None
    channels: list[str] | str | None = None
    default_channel: str | None = None
    min_amount_cents: int | None = None
    min_amount: str | float | None = None
    sign_type: str | None = None


def create_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/admin/payment-settings")
    def get_payment_settings(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return epay_service.get_settings()

    @router.put("/api/admin/payment-settings")
    def put_payment_settings(
        body: EpaySettingsPatch,
        authorization: str | None = Header(default=None),
    ):
        identity = require_admin(authorization)
        patch: dict[str, Any] = body.model_dump(exclude_unset=True, exclude_none=True)
        try:
            result = epay_service.update_settings(patch)
        except epay_service.EpayError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        # Never log the patch itself: it may contain merchant_key.
        logger.info(
            {
                "event": "epay_settings_updated",
                "actor": str(identity.get("id") or ""),
                "fields": sorted(patch.keys()),
            }
        )
        return result

    return router
