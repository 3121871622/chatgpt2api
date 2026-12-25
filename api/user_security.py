"""User portal secondary-password endpoints (1.9.91)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from services.user_portal_service import SESSION_COOKIE_NAME, require_portal_user
from services.user_security_service import SecurityError, user_security_service


def _audit(user: dict[str, Any], action: str, summary: str) -> None:
    from services.user_audit_service import user_audit_service

    user_audit_service.record(user, action, summary=summary)


class SecondaryPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    login_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=6, max_length=64)
    current_password: str = Field(default="", max_length=64)


class DisableSecondaryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    login_password: str = Field(min_length=1, max_length=256)
    current_password: str = Field(min_length=1, max_length=64)


class SecondaryVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=1, max_length=64)


class PasswordChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=6, max_length=64)


class TwoFactorCodeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=16)


class TwoFactorDisableRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    login_password: str = Field(min_length=1, max_length=256)


class PasskeyVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    challenge_token: str
    credential: dict[str, Any]
    label: str = "通行密钥"


def _current_session_id(request: Request) -> str:
    from services.user_portal_service import user_portal_service

    raw_token = request.cookies.get(SESSION_COOKIE_NAME, "")
    identity = user_portal_service.get_session(raw_token) if raw_token else None
    return str((identity or {}).get("session_id") or "")


def _passkey_origin(request: Request) -> tuple[str, str]:
    host = (
        request.headers.get("x-forwarded-host")
        or request.headers.get("host")
        or request.url.netloc
    )
    origin = request.headers.get("origin") or ""
    if not origin:
        proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
        origin = f"{proto}://{host}"
    return origin, host


def create_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/user/security/status")
    def security_status(user: dict[str, Any] = Depends(require_portal_user)):
        return user_security_service.status(user["id"])

    @router.post("/api/user/security/password")
    def change_login_password(
        body: PasswordChangeRequest,
        request: Request,
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        try:
            result = user_security_service.change_login_password(
                user["id"],
                current_password=body.current_password,
                new_password=body.new_password,
                current_session_id=_current_session_id(request),
            )
        except SecurityError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        from services.user_audit_service import user_audit_service

        user_audit_service.record(
            user,
            "user.password_changed",
            target_type="user",
            target_id=str(user.get("id") or ""),
            summary="修改登录密码，并注销其他登录会话",
            ip=(request.headers.get("x-forwarded-for") or "").split(",", 1)[0].strip(),
        )
        return result

    @router.post("/api/user/security/secondary-password")
    def set_secondary_password(
        body: SecondaryPasswordRequest,
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        try:
            result = user_security_service.set_secondary_password(
                user["id"],
                login_password=body.login_password,
                new_password=body.new_password,
                current_password=body.current_password,
            )
        except SecurityError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        _audit(user, "user.secondary_password_updated", "更新二级密码")
        return result

    @router.post("/api/user/security/secondary-password/disable")
    def disable_secondary_password(
        body: DisableSecondaryRequest,
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        try:
            result = user_security_service.disable_secondary_password(
                user["id"],
                login_password=body.login_password,
                current_password=body.current_password,
            )
        except SecurityError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        _audit(user, "user.secondary_password_disabled", "关闭二级密码")
        return result

    @router.post("/api/user/security/verify")
    def verify_secondary_password(
        body: SecondaryVerifyRequest,
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        try:
            return user_security_service.verify(user["id"], body.password)
        except SecurityError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    @router.get("/api/user/security/sessions")
    def list_security_sessions(request: Request, user: dict[str, Any] = Depends(require_portal_user)):
        return {
            "items": user_security_service.list_sessions(
                user["id"], current_session_id=_current_session_id(request)
            )
        }

    @router.post("/api/user/security/sessions/revoke-others")
    def revoke_other_sessions(request: Request, user: dict[str, Any] = Depends(require_portal_user)):
        count = user_security_service.revoke_other_sessions(
            user["id"], current_session_id=_current_session_id(request)
        )
        _audit(user, "user.sessions_revoked", f"注销其他登录会话 {count} 个")
        return {"revoked": count}

    @router.post("/api/user/security/sessions/{session_id}/revoke")
    def revoke_security_session(
        session_id: str,
        request: Request,
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        current = _current_session_id(request)
        if current and current == session_id:
            raise HTTPException(status_code=400, detail={"error": "请使用退出登录来结束当前会话"})
        if not user_security_service.revoke_session(user["id"], session_id):
            raise HTTPException(status_code=404, detail={"error": "会话不存在或已失效"})
        _audit(user, "user.session_revoked", "注销一个登录会话")
        return {"revoked": True, "session_id": session_id}

    @router.get("/api/user/security/two-factor")
    def two_factor_status(user: dict[str, Any] = Depends(require_portal_user)):
        from services.user_two_factor_service import user_two_factor_service

        return user_two_factor_service.status(user["id"])

    @router.post("/api/user/security/two-factor/setup")
    def two_factor_setup(user: dict[str, Any] = Depends(require_portal_user)):
        from services.user_two_factor_service import TwoFactorError, user_two_factor_service

        try:
            return user_two_factor_service.begin_setup(user["id"], user.get("email") or "")
        except TwoFactorError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    @router.post("/api/user/security/two-factor/enable")
    def two_factor_enable(
        body: TwoFactorCodeRequest,
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        from services.user_two_factor_service import TwoFactorError, user_two_factor_service

        try:
            result = user_two_factor_service.enable(user["id"], body.code)
        except TwoFactorError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        _audit(user, "user.two_factor_enabled", "开启两步验证")
        return result

    @router.post("/api/user/security/two-factor/disable")
    def two_factor_disable(
        body: TwoFactorDisableRequest,
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        from services.user_two_factor_service import TwoFactorError, user_two_factor_service

        if not user_security_service.check_login_password(user["id"], body.login_password):
            raise HTTPException(status_code=400, detail={"error": "登录密码不正确"})
        try:
            result = user_two_factor_service.disable(user["id"])
        except TwoFactorError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        _audit(user, "user.two_factor_disabled", "关闭两步验证")
        return result

    @router.get("/api/user/security/passkeys")
    def list_passkeys(user: dict[str, Any] = Depends(require_portal_user)):
        from services.user_passkey_service import user_passkey_service

        return {"items": user_passkey_service.list_passkeys(user["id"])}

    @router.post("/api/user/security/passkeys/options")
    def passkey_registration_options(
        request: Request,
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        from services.user_passkey_service import PasskeyError, user_passkey_service

        origin, host = _passkey_origin(request)
        try:
            return user_passkey_service.registration_options(
                user["id"],
                email=str(user.get("email") or ""),
                display_name=str(user.get("display_name") or ""),
                origin=origin,
                host=host,
            )
        except PasskeyError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    @router.post("/api/user/security/passkeys/verify")
    def passkey_registration_verify(
        body: PasskeyVerifyRequest,
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        from services.user_passkey_service import PasskeyError, user_passkey_service

        try:
            item = user_passkey_service.verify_registration(
                user["id"],
                token=body.challenge_token,
                credential=body.credential,
                label=body.label,
            )
        except PasskeyError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        _audit(user, "user.passkey_added", "添加通行密钥")
        return {"item": item}

    @router.delete("/api/user/security/passkeys/{passkey_id}")
    def passkey_delete(
        passkey_id: int,
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        from services.user_passkey_service import user_passkey_service

        if not user_passkey_service.delete_passkey(user["id"], passkey_id):
            raise HTTPException(status_code=404, detail={"error": "通行密钥不存在"})
        _audit(user, "user.passkey_deleted", "删除通行密钥")
        return {"deleted": True, "id": passkey_id}

    return router
