"""Admin API for the user-portal entry policy (admin_path-adjacent settings).

User management, groups, prices and billing admin endpoints live in the
billing-owned router; this file only owns the portal path/login switches.
"""
from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, ConfigDict

from api.support import require_admin
from services import user_portal_service as portal
from services.admin_auth_service import admin_auth_service
from services.user_portal_service import UserPortalError


class UserPortalSettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None
    path: str | None = None
    registration_enabled: bool | None = None
    email_verification_required: bool | None = None
    email_domain_restriction_enabled: bool | None = None
    email_domain_whitelist: list[str] | str | None = None
    email_alias_restriction_enabled: bool | None = None
    password_min_length: int | None = None
    session_ttl_hours: int | None = None
    checkin_enabled: bool | None = None
    checkin_reward_min_cents: int | None = None
    checkin_reward_max_cents: int | None = None
    invite_enabled: bool | None = None
    invite_reward_inviter_cents: int | None = None
    invite_reward_invitee_cents: int | None = None


def create_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/admin/user-portal-settings")
    def get_user_portal_settings(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return portal.user_portal_service.settings_view()

    @router.put("/api/admin/user-portal-settings")
    def put_user_portal_settings(
        body: UserPortalSettingsPatch,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        patch = body.model_dump(exclude_unset=True, exclude_none=True)
        try:
            return portal.user_portal_service.update_settings(
                patch,
                admin_path=admin_auth_service.current_admin_path(),
            )
        except UserPortalError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    return router
