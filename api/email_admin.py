"""Admin API for user e-mail notification (SMTP) settings.

Wraps ``services.user_email_service``: GET/PUT the saved SMTP configuration
and send a test mail.  The SMTP password is write-only: responses expose only
``has_password`` and a blank (or masked) password in a PUT means "unchanged".
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, ConfigDict

from api.support import require_admin
from services import user_email_service
from services.user_email_service import EmailError
from utils.log import logger


class EmailSettingsPatch(BaseModel):
    # Extras are accepted so an old/new admin form can echo back computed
    # fields (has_password/configured/...) or send aliases without breaking.
    # The service applies its own allow-list and aliases.
    model_config = ConfigDict(extra="allow")

    enabled: bool | None = None
    smtp_host: str | None = None
    smtp_port: int | None = None
    use_ssl: bool | None = None
    starttls: bool | None = None
    username: str | None = None
    password: str | None = None
    clear_password: bool | None = None
    from_email: str | None = None
    from_name: str | None = None
    base_url: str | None = None


class EmailTestRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    # Empty means "send to the configured From address".
    to: str = ""


def create_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/admin/email-settings")
    def get_email_settings(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return user_email_service.get_settings()

    @router.put("/api/admin/email-settings")
    def put_email_settings(
        body: EmailSettingsPatch,
        authorization: str | None = Header(default=None),
    ):
        identity = require_admin(authorization)
        patch: dict[str, Any] = body.model_dump(exclude_unset=True, exclude_none=True)
        try:
            result = user_email_service.update_settings(patch)
        except EmailError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        # Never log the patch itself: it may contain the SMTP password.
        logger.info(
            {
                "event": "email_settings_updated",
                "actor": str(identity.get("id") or ""),
                "fields": sorted(patch.keys()),
            }
        )
        return result

    @router.post("/api/admin/email-settings/test")
    def post_email_settings_test(
        body: EmailTestRequest | None = None,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        to = body.to if body is not None else ""
        try:
            result = user_email_service.send_test(to)
        except EmailError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        logger.info({"event": "email_test_sent", "ok": bool(result.get("ok"))})
        return result

    return router
