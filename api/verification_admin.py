"""Admin API for behaviour verification (GeeTest v3/v4 + Turnstile)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, ConfigDict

from api.support import require_admin
from services.behavior_verification_service import (
    VerificationConfigError,
    behavior_verification_service,
)


class VerificationSettingsPatch(BaseModel):
    model_config = ConfigDict(extra="allow")

    enabled: bool | None = None
    provider: str | None = None
    mode: str | None = None
    geetest4_captcha_id: str | None = None
    geetest4_captcha_key: str | None = None
    geetest3_captcha_id: str | None = None
    geetest3_captcha_key: str | None = None
    turnstile_site_key: str | None = None
    turnstile_secret_key: str | None = None
    protect_register: bool | None = None
    protect_login: bool | None = None
    protect_email_code: bool | None = None
    clear_geetest4_captcha_key: bool | None = None
    clear_geetest3_captcha_key: bool | None = None
    clear_turnstile_secret_key: bool | None = None


def create_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/admin/verification-settings")
    def get_verification_settings(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return behavior_verification_service.admin_view()

    @router.put("/api/admin/verification-settings")
    def put_verification_settings(
        body: VerificationSettingsPatch,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        try:
            return behavior_verification_service.update_settings(
                body.model_dump(exclude_unset=True, exclude_none=True)
            )
        except VerificationConfigError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    return router
