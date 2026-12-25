"""Admin API for user e-mail notification event switches."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, ConfigDict

from api.support import require_admin
from services import user_notification_service
from services.user_notification_service import UserNotificationError


class NotificationSettingsPatch(BaseModel):
    model_config = ConfigDict(extra="allow")

    welcome_enabled: bool | None = None
    order_paid_enabled: bool | None = None
    subscription_started_enabled: bool | None = None
    verification_code_enabled: bool | None = None


def create_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/admin/notification-settings")
    def get_notification_settings(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return user_notification_service.get_settings()

    @router.put("/api/admin/notification-settings")
    def put_notification_settings(
        body: NotificationSettingsPatch,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        try:
            return user_notification_service.update_settings(
                body.model_dump(exclude_unset=True, exclude_none=True)
            )
        except UserNotificationError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    return router
