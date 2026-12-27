"""User portal HTTP API: account/session/profile and self-service API keys.

Cookie sessions only; admin credentials (bearer keys, admin sessions) are not
accepted here (and this portal session is not accepted by require_identity).
"""
from __future__ import annotations

import hashlib
import hmac
import os
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from api.support import request_client_ip
from services import user_portal_service as portal
from services.auth_service import auth_service
from services.auth_rate_limit import auth_rate_limiters
from services.user_security_service import SecurityError, user_security_service
from services.user_portal_service import (
    CSRF_HEADER_NAME,
    SESSION_COOKIE_NAME,
    UserPortalError,
    require_portal_user,
)


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RegisterRequest(_StrictModel):
    email: str
    password: str
    display_name: str | None = None
    email_code: str = ""
    captcha: dict[str, Any] | None = None
    invite_code: str = ""


class LoginRequest(_StrictModel):
    email: str
    password: str
    captcha: dict[str, Any] | None = None


class LoginTwoFactorRequest(_StrictModel):
    challenge_token: str
    code: str


class PasskeyOptionsRequest(_StrictModel):
    email: str


class PasskeyLoginVerifyRequest(_StrictModel):
    challenge_token: str
    credential: dict[str, Any]


class EmailCodeRequest(_StrictModel):
    email: str
    purpose: str = "register"
    captcha: dict[str, Any] | None = None


class PasswordResetRequest(_StrictModel):
    email: str
    captcha: dict[str, Any] | None = None


class PasswordResetConfirmRequest(_StrictModel):
    email: str
    code: str
    password: str
    captcha: dict[str, Any] | None = None


class ProfilePatch(_StrictModel):
    display_name: str | None = None


class EmailVerifyRequest(_StrictModel):
    code: str


class UserKeyCreateRequest(_StrictModel):
    name: str = ""
    image_daily_limit: int = Field(default=0, ge=0, le=100000)
    image_monthly_limit: int = Field(default=0, ge=0, le=1000000)
    model_limits: list[str] | None = None
    expires_at: str | None = None
    quota_cents: int = Field(default=0, ge=0, le=1_000_000_000)
    allowed_ips: list[str] | str | None = None


class UserKeyUpdateRequest(_StrictModel):
    name: str | None = None
    enabled: bool | None = None
    image_daily_limit: int | None = Field(default=None, ge=0, le=100000)
    image_monthly_limit: int | None = Field(default=None, ge=0, le=1000000)
    model_limits: list[str] | None = None
    expires_at: str | None = None
    quota_cents: int | None = Field(default=None, ge=0, le=1_000_000_000)
    allowed_ips: list[str] | str | None = None


def _service() -> Any:
    return portal.user_portal_service


def _request_is_https(request: Request) -> bool:
    if request.url.scheme == "https":
        return True
    forwarded = request.headers.get("x-forwarded-proto", "")
    return forwarded.split(",", 1)[0].strip().lower() == "https"


def _set_session_cookie(response: Response, request: Request, token: str, max_age: int) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=max(1, int(max_age)),
        httponly=True,
        samesite="lax",
        path="/",
        secure=_request_is_https(request),
    )


def _csrf_matches(request: Request, expected: str) -> bool:
    provided = request.headers.get(CSRF_HEADER_NAME, "")
    if not provided or not expected:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


def _key_prefix(item: dict[str, object]) -> str:
    """Short display prefix; the full key is only returned at creation time."""
    if not item.get("key_available"):
        return ""
    try:
        raw = auth_service.get_key_secret(str(item.get("id") or ""), role="user")
    except Exception:
        return ""
    if not raw:
        return ""
    return f"{raw[:8]}…"


def _client_ip(request: Request) -> str:
    return request_client_ip(request)


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def _rate_limit_error(retry_after: int) -> HTTPException:
    seconds = max(1, int(retry_after or 1))
    return HTTPException(
        status_code=429,
        detail={
            "error": "请求过于频繁，请稍后再试",
            "code": "rate_limited",
            "retry_after": seconds,
        },
        headers={"Retry-After": str(seconds)},
    )


def _enforce_rate_limit(limiter: Any, key: object) -> None:
    decision = limiter.hit(str(key or "unknown"))
    if not decision.allowed:
        raise _rate_limit_error(decision.retry_after)


def _email_code_http_error(exc: Exception) -> HTTPException:
    """Map an EmailCodeError to HTTP; too-many-attempts becomes 429."""
    retry_after = int(getattr(exc, "retry_after", 0) or 0)
    if retry_after > 0:
        seconds = max(1, retry_after)
        return HTTPException(
            status_code=429,
            detail={
                "error": str(exc),
                "code": str(getattr(exc, "code", "") or "too_many_attempts"),
                "retry_after": seconds,
            },
            headers={"Retry-After": str(seconds)},
        )
    return HTTPException(status_code=400, detail={"error": str(exc)})


def _two_factor_locked(retry_after: int) -> HTTPException:
    seconds = max(1, int(retry_after or 1))
    return HTTPException(
        status_code=429,
        detail={
            "error": "两步验证失败次数过多，请稍后再试",
            "code": "too_many_attempts",
            "retry_after": seconds,
        },
        headers={"Retry-After": str(seconds)},
    )


def _reset_captcha_required() -> bool:
    """Optional reset captcha gate.

    Off by default because the current password-reset form does not collect a
    captcha yet.  Set ``QINGMENG_AUTH_RESET_CAPTCHA=1`` to require the existing
    ``email_code`` verification scene on both reset endpoints; the frontend
    must then send ``captcha`` (the same payload login already uses).
    """
    return _env_flag("QINGMENG_AUTH_RESET_CAPTCHA")


def _audit_user_action(
    user: dict[str, Any],
    action: str,
    *,
    request: Request | None = None,
    target_type: str = "user",
    target_id: str = "",
    summary: str = "",
    detail: dict[str, Any] | None = None,
) -> None:
    from services.user_audit_service import user_audit_service

    user_audit_service.record(
        user,
        action,
        target_type=target_type,
        target_id=target_id or str(user.get("id") or ""),
        summary=summary,
        detail=detail or {},
        ip=_client_ip(request) if request is not None else "",
    )


def _check_captcha(scene: str, captcha: object, request: Request) -> None:
    from services.behavior_verification_service import (
        VerificationError,
        behavior_verification_service,
    )

    try:
        behavior_verification_service.verify(scene, captcha, remote_ip=_client_ip(request))
    except VerificationError as exc:
        raise HTTPException(status_code=400, detail={"error": str(exc), "code": "captcha_failed"}) from exc


def _normalise_key_expiry(value: str | None) -> str | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(status_code=400, detail={"error": "API Key 到期时间格式无效"}) from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    if parsed <= datetime.now(timezone.utc):
        raise HTTPException(status_code=400, detail={"error": "API Key 到期时间必须晚于当前时间"})
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _key_view(item: dict[str, object]) -> dict[str, object]:
    quota_used = 0
    try:
        from services.user_billing_service import user_billing_service

        quota_used = user_billing_service.key_quota_used(str(item.get("id") or ""))
    except Exception:
        quota_used = 0
    return {
        "id": str(item.get("id") or ""),
        "name": str(item.get("name") or ""),
        "created_at": item.get("created_at") or "",
        "last_used_at": item.get("last_used_at") or "",
        "enabled": bool(item.get("enabled", True)),
        "expires_at": item.get("expires_at") or "",
        "image_daily_limit": int(item.get("image_daily_limit") or 0),
        "image_monthly_limit": int(item.get("image_monthly_limit") or 0),
        "image_daily_used": int(item.get("image_daily_used") or 0),
        "image_monthly_used": int(item.get("image_monthly_used") or 0),
        "model_limits": list(item.get("model_limits") or []),
        "quota_cents": int(item.get("quota_cents") or 0),
        "quota_used_cents": quota_used,
        "allowed_ips": list(item.get("allowed_ips") or []),
        "key_prefix": _key_prefix(item),
    }


def _owned_key(user_id: str, key_id: str) -> dict[str, object]:
    for item in auth_service.list_keys(role="user", owner_user_id=user_id):
        if str(item.get("id") or "") == key_id:
            return item
    raise HTTPException(status_code=404, detail={"error": "密钥不存在"})


def create_router() -> APIRouter:
    router = APIRouter()

    # ------------------------------------------------------------------ auth
    @router.get("/api/user/auth/config")
    def auth_config():
        config = _service().public_config()
        from services.behavior_verification_service import behavior_verification_service

        config["captcha"] = behavior_verification_service.public_config()
        return config

    @router.post("/api/user/auth/captcha/geetest3/challenge")
    def geetest3_challenge(request: Request):
        from services.behavior_verification_service import (
            VerificationError,
            behavior_verification_service,
        )

        try:
            client_type = "h5" if "mobile" in request.headers.get("user-agent", "").lower() else "web"
            return behavior_verification_service.geetest3_challenge(
                remote_ip=_client_ip(request), client_type=client_type
            )
        except VerificationError as exc:
            raise HTTPException(status_code=503, detail={"error": str(exc)}) from exc

    @router.post("/api/user/auth/email-code")
    def send_email_code(body: EmailCodeRequest, request: Request):
        service = _service()
        settings = service.settings()
        if not settings.get("enabled"):
            raise HTTPException(status_code=403, detail={"error": "用户端暂未开放"})
        if body.purpose != "register":
            raise HTTPException(status_code=400, detail={"error": "暂不支持该验证码用途"})
        if not settings.get("registration_enabled"):
            raise HTTPException(status_code=400, detail={"error": "注册暂未开放"})
        try:
            email = service.validate_registration_email(body.email)
        except UserPortalError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        # Rate limits apply before any account lookup so registered and
        # unregistered addresses follow the same code path.
        _enforce_rate_limit(auth_rate_limiters.email_code_send_ip, _client_ip(request))
        _enforce_rate_limit(auth_rate_limiters.email_code_send_email, email)
        _check_captcha("email_code", body.captcha, request)
        from services.user_email_code_service import EmailCodeError, user_email_code_service

        if service.email_registered(email):
            # Do not send and do not reveal the conflict: the response is the
            # same shape as an actually sent code.  The signup attempt itself
            # will still tell the (authenticated) caller the address exists.
            return user_email_code_service.sent_payload()
        try:
            return user_email_code_service.send_code(email, body.purpose)
        except EmailCodeError as exc:
            if getattr(exc, "code", "") == "cooldown":
                # A cooldown reply would itself reveal that a code was sent
                # recently, so answer like a successful send for every address.
                return user_email_code_service.sent_payload()
            raise _email_code_http_error(exc) from exc

    @router.post("/api/user/auth/reset-password")
    def request_password_reset(body: PasswordResetRequest, request: Request):
        service = _service()
        if not service.settings().get("enabled"):
            raise HTTPException(status_code=403, detail={"error": "用户端暂未开放"})
        try:
            email = portal.normalize_email(body.email)
        except UserPortalError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        _enforce_rate_limit(auth_rate_limiters.reset_request_ip, _client_ip(request))
        _enforce_rate_limit(auth_rate_limiters.reset_request_email, email)
        if _reset_captcha_required():
            _check_captcha("email_code", body.captcha, request)
        message = "如果该邮箱已注册，重置密码验证码已发送，请查收邮件（10 分钟内有效）。"
        from services.user_email_code_service import EmailCodeError, user_email_code_service

        user = service.get_user_by_email(email)
        if user is not None and str(user.get("status") or "") == "active":
            try:
                user_email_code_service.send_code(email, "password_reset")
            except EmailCodeError as exc:
                # A cooldown is only reachable for an existing account; hide
                # it so the response is identical for unknown addresses.
                if getattr(exc, "code", "") != "cooldown":
                    raise _email_code_http_error(exc) from exc
        # Same keys, same order, same values for existing and unknown
        # addresses (including retry_after, whose absence used to leak).
        payload = user_email_code_service.sent_payload()
        payload["message"] = message
        return payload

    @router.post("/api/user/auth/reset-password/confirm")
    def confirm_password_reset(body: PasswordResetConfirmRequest, request: Request):
        service = _service()
        if not service.settings().get("enabled"):
            raise HTTPException(status_code=403, detail={"error": "用户端暂未开放"})
        try:
            email = portal.normalize_email(body.email)
            service.validate_password(body.password)
        except UserPortalError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        _enforce_rate_limit(auth_rate_limiters.reset_confirm_ip, _client_ip(request))
        _enforce_rate_limit(auth_rate_limiters.reset_confirm_email, email)
        if _reset_captcha_required():
            _check_captcha("email_code", body.captcha, request)
        from services.user_email_code_service import EmailCodeError, user_email_code_service
        from services.user_audit_service import user_audit_service

        user = service.get_user_by_email(email)
        # Always run the code check (also for unknown addresses) so failures,
        # attempt limits and response timing/shape do not reveal whether the
        # account exists.
        try:
            user_email_code_service.verify_code(email, "password_reset", body.code)
        except EmailCodeError as exc:
            raise _email_code_http_error(exc) from exc
        if user is None or str(user.get("status") or "") != "active":
            raise HTTPException(status_code=400, detail={"error": "邮箱验证码不正确或已过期"})
        try:
            service.set_password(user["id"], body.password, revoke_sessions=True)
        except UserPortalError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        user_audit_service.record(
            user,
            "user.password_reset",
            target_type="user",
            target_id=str(user.get("id") or ""),
            summary="通过邮箱验证码重置登录密码",
            ip=_client_ip(request),
        )
        return {"success": True, "message": "密码已重置，请使用新密码登录。"}

    @router.post("/api/user/auth/register")
    def register(body: RegisterRequest, request: Request, response: Response):
        service = _service()
        settings = service.settings()
        if not settings.get("enabled"):
            raise HTTPException(status_code=403, detail={"error": "用户端暂未开放"})
        if not settings.get("registration_enabled"):
            raise HTTPException(status_code=400, detail={"error": "注册暂未开放"})
        _enforce_rate_limit(auth_rate_limiters.register_ip, _client_ip(request))
        _enforce_rate_limit(
            auth_rate_limiters.register_email, str(body.email or "").strip().lower()
        )
        _check_captcha("register", body.captcha, request)
        code_verified = False
        if service.email_verification_required(settings):
            if body.email_code:
                from services.user_email_code_service import (
                    EmailCodeError,
                    user_email_code_service,
                )

                try:
                    code_verified = user_email_code_service.verify_code(
                        body.email, "register", body.email_code
                    )
                except EmailCodeError as exc:
                    raise _email_code_http_error(exc) from exc
        invite_code = str(body.invite_code or "").strip()
        inviter: dict[str, Any] | None = None
        if invite_code and settings.get("invite_enabled"):
            from services.user_referral_service import user_referral_service

            inviter = user_referral_service.resolve_inviter(invite_code)
            if inviter is None:
                raise HTTPException(status_code=400, detail={"error": "邀请码无效或邀请人账号不可用"})
        try:
            user, pending = service.register_user(body.email, body.password, body.display_name)
        except UserPortalError as exc:
            if str(exc) == "该邮箱已注册":
                # Signup must not double as an account-existence oracle.
                # Keep a 400 (the account was not created) but with a generic
                # message; the address owner can use login / password reset.
                raise HTTPException(
                    status_code=400,
                    detail={"error": "注册失败，请检查邮箱信息后重试"},
                ) from exc
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        if pending:
            if code_verified:
                user = service.activate_email(user["id"]) or user
                pending = False
            else:
                return {
                    "user": user,
                    "pending": True,
                    "message": "邮箱验证已开启，请先获取邮箱验证码再注册",
                }
        if inviter is not None:
            try:
                from services.user_referral_service import user_referral_service

                user_referral_service.record_registration(
                    inviter["id"], user["id"], invite_code=invite_code
                )
            except Exception as exc:  # referral bookkeeping must not block registration
                from utils.log import logger

                logger.warning("user_registration_referral_failed: %s", str(exc)[:300])
        try:
            token, csrf_token, max_age = service.create_session(user["id"])
        except UserPortalError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        _set_session_cookie(response, request, token, max_age)
        # Best-effort welcome notification.  Disabled/unconfigured SMTP is a
        # no-op and never delays or fails registration.
        try:
            from services import user_email_service

            user_email_service.send_welcome(user.get("email"), user.get("display_name") or "")
        except Exception:
            pass
        _audit_user_action(user, "user.register", request=request, summary="注册并登录用户端账号")
        return {"user": user, "csrf_token": csrf_token}

    @router.post("/api/user/auth/login")
    def login(body: LoginRequest, request: Request, response: Response):
        service = _service()
        if not service.settings().get("enabled"):
            raise HTTPException(status_code=403, detail={"error": "用户端暂未开放"})
        _enforce_rate_limit(auth_rate_limiters.login_ip, _client_ip(request))
        _check_captcha("login", body.captcha, request)
        user = service.authenticate(body.email, body.password)
        if user is None:
            raise HTTPException(status_code=401, detail={"error": "邮箱或密码错误"})
        from services.user_two_factor_service import user_two_factor_service

        if user_two_factor_service.is_enabled(user["id"]):
            challenge = user_two_factor_service.issue_login_challenge(user["id"])
            return {"requires_2fa": True, **challenge}
        try:
            token, csrf_token, max_age = service.create_session(user["id"])
        except UserPortalError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        _set_session_cookie(response, request, token, max_age)
        _audit_user_action(user, "user.login", request=request, summary="登录用户端")
        return {"user": user, "csrf_token": csrf_token}

    @router.post("/api/user/auth/login/2fa")
    def login_two_factor(body: LoginTwoFactorRequest, request: Request, response: Response):
        service = _service()
        from services.user_two_factor_service import user_two_factor_service

        _enforce_rate_limit(auth_rate_limiters.login_2fa_ip, _client_ip(request))
        challenge_key = hashlib.sha256(body.challenge_token.encode("utf-8")).hexdigest()
        user_id = user_two_factor_service.usable_login_challenge_user(body.challenge_token)
        if not user_id:
            raise HTTPException(status_code=400, detail={"error": "登录验证已失效，请重新登录"})
        user = service.get_user(user_id)
        if user is None or str(user.get("status") or "") != "active":
            raise HTTPException(status_code=403, detail={"error": "账号不可用"})
        locked_for = max(
            auth_rate_limiters.login_2fa_challenge_failures.check(challenge_key),
            auth_rate_limiters.login_2fa_user_failures.check(user_id),
        )
        if locked_for:
            raise _two_factor_locked(locked_for)
        if not user_two_factor_service.verify_code(user_id, body.code):
            challenge_failure = auth_rate_limiters.login_2fa_challenge_failures.record_failure(
                challenge_key
            )
            user_failure = auth_rate_limiters.login_2fa_user_failures.record_failure(user_id)
            if challenge_failure.locked or user_failure.locked:
                # Burn the challenge as soon as the limit is reached; a retry,
                # even with the right code, must go through a fresh password
                # login once the lockout has expired.
                user_two_factor_service.consume_login_challenge(user_id, body.challenge_token)
                raise HTTPException(
                    status_code=400,
                    detail={"error": "验证码错误次数过多，请重新登录后再试"},
                )
            raise HTTPException(status_code=400, detail={"error": "验证码不正确或已过期"})
        if not user_two_factor_service.consume_login_challenge(user_id, body.challenge_token):
            raise HTTPException(status_code=400, detail={"error": "登录验证已失效，请重新登录"})
        auth_rate_limiters.login_2fa_challenge_failures.reset(challenge_key)
        auth_rate_limiters.login_2fa_user_failures.reset(user_id)
        try:
            raw_cookie, csrf_token, max_age = service.create_session(user_id)
        except UserPortalError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        _set_session_cookie(response, request, raw_cookie, max_age)
        _audit_user_action(user, "user.login_2fa", request=request, summary="两步验证登录用户端")
        return {"user": user, "csrf_token": csrf_token}

    @router.post("/api/user/auth/passkey/options")
    def passkey_options(body: PasskeyOptionsRequest, request: Request):
        from services.user_passkey_service import PasskeyError, user_passkey_service

        _enforce_rate_limit(auth_rate_limiters.passkey_options_ip, _client_ip(request))
        host = (
            request.headers.get("x-forwarded-host")
            or request.headers.get("host")
            or request.url.netloc
        )
        origin = request.headers.get("origin") or ""
        if not origin:
            proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
            origin = f"{proto}://{host}"
        try:
            return user_passkey_service.assertion_options(
                email=body.email, origin=origin, host=host
            )
        except PasskeyError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    @router.post("/api/user/auth/passkey/verify")
    def passkey_login_verify(body: PasskeyLoginVerifyRequest, request: Request, response: Response):
        from services.user_passkey_service import PasskeyError, user_passkey_service

        service = _service()
        try:
            result = user_passkey_service.verify_assertion(
                token=body.challenge_token, credential=body.credential
            )
        except PasskeyError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        user = result.get("user")
        if not isinstance(user, dict) or not user.get("id"):
            raise HTTPException(status_code=400, detail={"error": "通行密钥对应账号不存在"})
        try:
            raw_cookie, csrf_token, max_age = service.create_session(str(user["id"]))
        except UserPortalError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        _set_session_cookie(response, request, raw_cookie, max_age)
        _audit_user_action(user, "user.login_passkey", request=request, summary="通行密钥登录用户端")
        return {"user": user, "csrf_token": csrf_token}

    @router.post("/api/user/auth/logout")
    def logout(request: Request, response: Response):
        service = _service()
        raw_token = request.cookies.get(SESSION_COOKIE_NAME, "")
        if raw_token:
            identity = service.get_session(raw_token)
            if identity is not None:
                if not _csrf_matches(request, str(identity.get("csrf_token") or "")):
                    raise HTTPException(
                        status_code=403,
                        detail={"error": "请求校验失败，请刷新页面后重试"},
                    )
                _audit_user_action(
                    identity.get("user") or {}, "user.logout", request=request,
                    summary="退出当前登录会话",
                )
                service.revoke_session(raw_token)
        response.delete_cookie(SESSION_COOKIE_NAME, path="/")
        return {"ok": True}

    @router.get("/api/user/auth/status")
    def auth_status(request: Request):
        raw_token = request.cookies.get(SESSION_COOKIE_NAME, "")
        identity = _service().get_session(raw_token) if raw_token else None
        if identity is None:
            return {"authenticated": False}
        return {
            "authenticated": True,
            "user": identity["user"],
            "csrf_token": identity["csrf_token"],
        }

    # --------------------------------------------------------------- profile
    @router.get("/api/user/profile")
    def get_profile(user: dict[str, Any] = Depends(require_portal_user)):
        return {"user": user}

    @router.patch("/api/user/profile")
    def patch_profile(
        body: ProfilePatch,
        request: Request,
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        try:
            updated = _service().update_profile(user["id"], body.display_name)
        except UserPortalError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        _audit_user_action(user, "user.profile_update", request=request, summary="更新个人资料")
        return {"user": updated}

    @router.post("/api/user/profile/email-code")
    def send_profile_email_code(
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        if str(user.get("email_verified_at") or ""):
            raise HTTPException(status_code=400, detail={"error": "邮箱已验证，无需重复验证"})
        from services.user_email_code_service import EmailCodeError, user_email_code_service

        try:
            return user_email_code_service.send_code(user.get("email"), "email_verify")
        except EmailCodeError as exc:
            raise _email_code_http_error(exc) from exc

    @router.post("/api/user/profile/verify-email")
    def verify_profile_email(
        body: EmailVerifyRequest,
        request: Request,
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        from services.user_email_code_service import EmailCodeError, user_email_code_service

        try:
            user_email_code_service.verify_code(user.get("email"), "email_verify", body.code)
        except EmailCodeError as exc:
            raise _email_code_http_error(exc) from exc
        updated = _service().activate_email(user["id"])
        if updated is None:
            raise HTTPException(status_code=404, detail={"error": "用户不存在"}) from None
        _audit_user_action(user, "user.email_verified", request=request, summary="完成邮箱验证")
        return {"user": updated}

    # ------------------------------------------------------------ user keys
    @router.get("/api/user/keys")
    def list_user_keys(user: dict[str, Any] = Depends(require_portal_user)):
        items = auth_service.list_keys(role="user", owner_user_id=str(user["id"]))
        return {"items": [_key_view(item) for item in items]}

    @router.post("/api/user/keys")
    def create_user_key(
        body: UserKeyCreateRequest,
        request: Request,
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        try:
            user_security_service.require_sensitive_action(
                user["id"], request.headers.get("X-Secondary-Token", "")
            )
        except SecurityError as exc:
            raise HTTPException(
                status_code=403,
                detail={"error": str(exc), "code": "secondary_password_required"},
            ) from exc
        try:
            item, raw_key = auth_service.create_key(
                role="user",
                name=body.name,
                image_daily_limit=body.image_daily_limit,
                image_monthly_limit=body.image_monthly_limit,
                model_limits=body.model_limits,
                expires_at=_normalise_key_expiry(body.expires_at),
                quota_cents=body.quota_cents,
                allowed_ips=body.allowed_ips,
                owner_user_id=str(user["id"]),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        _audit_user_action(
            user, "user.key_create", request=request, target_type="api_key",
            target_id=str(item.get("id") or ""),
            summary=f"创建 API 密钥「{item.get('name') or body.name}」",
        )
        return {"item": _key_view(item), "raw_key": raw_key}

    @router.patch("/api/user/keys/{key_id}")
    def update_user_key(
        key_id: str,
        body: UserKeyUpdateRequest,
        request: Request,
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        _owned_key(str(user["id"]), key_id)
        updates: dict[str, object] = {}
        if body.name is not None:
            updates["name"] = body.name
        if body.enabled is not None:
            updates["enabled"] = body.enabled
        if body.image_daily_limit is not None:
            updates["image_daily_limit"] = body.image_daily_limit
        if body.image_monthly_limit is not None:
            updates["image_monthly_limit"] = body.image_monthly_limit
        if body.model_limits is not None:
            updates["model_limits"] = body.model_limits
        if "expires_at" in body.model_fields_set:
            updates["expires_at"] = _normalise_key_expiry(body.expires_at) or ""
        if body.quota_cents is not None:
            updates["quota_cents"] = body.quota_cents
        if body.allowed_ips is not None:
            updates["allowed_ips"] = body.allowed_ips
        if not updates:
            raise HTTPException(status_code=400, detail={"error": "还没有修改任何字段"})
        try:
            item = auth_service.update_key(key_id, updates, role="user")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        if item is None:
            raise HTTPException(status_code=404, detail={"error": "密钥不存在"})
        _audit_user_action(
            user, "user.key_update", request=request, target_type="api_key",
            target_id=key_id, summary=f"更新 API 密钥「{item.get('name') or key_id}」",
            detail={"fields": sorted(updates)},
        )
        return {"item": _key_view(item)}

    @router.delete("/api/user/keys/{key_id}")
    def delete_user_key(
        key_id: str,
        request: Request,
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        try:
            user_security_service.require_sensitive_action(
                user["id"], request.headers.get("X-Secondary-Token", "")
            )
        except SecurityError as exc:
            raise HTTPException(
                status_code=403,
                detail={"error": str(exc), "code": "secondary_password_required"},
            ) from exc
        owned = _owned_key(str(user["id"]), key_id)
        deleted = auth_service.delete_key(key_id, role="user")
        if not deleted:
            raise HTTPException(status_code=404, detail={"error": "密钥不存在"})
        _audit_user_action(
            user, "user.key_delete", request=request, target_type="api_key",
            target_id=key_id, summary=f"删除 API 密钥「{owned.get('name') or key_id}」",
        )
        return {"deleted_id": key_id}

    return router
