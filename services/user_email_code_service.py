"""Email verification codes for portal registration and sensitive resets (1.9.91)."""
from __future__ import annotations

import hashlib
import secrets
import threading
from datetime import timedelta
from typing import Any

from sqlalchemy import select

from services import user_portal_service as portal
from services.auth_rate_limit import auth_rate_limiters
from services.storage.user_center_models import UserEmailCodeModel
from utils.timezone import beijing_now, beijing_now_str, parse_to_beijing_naive

PURPOSE_REGISTER = "register"
PURPOSE_SECONDARY = "secondary_password"
PURPOSE_PASSWORD_RESET = "password_reset"
PURPOSE_EMAIL_VERIFY = "email_verify"
ALLOWED_PURPOSES = {PURPOSE_REGISTER, PURPOSE_SECONDARY, PURPOSE_PASSWORD_RESET, PURPOSE_EMAIL_VERIFY}
CODE_TTL_SECONDS = 600
RESEND_COOLDOWN_SECONDS = 60


class EmailCodeError(ValueError):
    """Verification-code failure with optional machine-readable details."""

    def __init__(self, message: str, *, code: str = "", retry_after: int = 0) -> None:
        super().__init__(message)
        self.code = code
        self.retry_after = int(retry_after or 0)


def _normalise_code(value: object) -> str:
    return "".join(ch for ch in str(value or "").strip() if ch.isdigit())


def _digest(email: str, purpose: str, code: str) -> str:
    return hashlib.sha256(f"{purpose}:{email}:{code}".encode("utf-8")).hexdigest()


class UserEmailCodeService:
    def __init__(self) -> None:
        self._lock = threading.RLock()

    @staticmethod
    def _future(value: object) -> bool:
        parsed = parse_to_beijing_naive(value)
        return parsed is not None and parsed > beijing_now().replace(tzinfo=None)

    def send_code(self, email: object, purpose: str = PURPOSE_REGISTER) -> dict[str, Any]:
        if purpose not in ALLOWED_PURPOSES:
            raise EmailCodeError("验证码用途无效")
        try:
            normalized = portal.normalize_email(email)
        except portal.UserPortalError as exc:
            raise EmailCodeError(str(exc)) from exc
        with self._lock:
            with portal.user_portal_service.Session() as db:
                cutoff = (
                    beijing_now() - timedelta(seconds=RESEND_COOLDOWN_SECONDS)
                ).strftime("%Y-%m-%d %H:%M:%S")
                latest = db.execute(
                    select(UserEmailCodeModel)
                    .where(
                        UserEmailCodeModel.email == normalized,
                        UserEmailCodeModel.purpose == purpose,
                    )
                    .order_by(UserEmailCodeModel.id.desc())
                    .limit(1)
                ).scalars().first()
                if latest is not None and str(latest.created_at or "") > cutoff:
                    raise EmailCodeError("验证码发送过于频繁，请 60 秒后再试", code="cooldown")

            code = f"{secrets.randbelow(1_000_000):06d}"
            try:
                from services import user_email_service

                sent = user_email_service.send_verification_code(
                    normalized, code, background=False, purpose=purpose
                )
            except Exception as exc:
                raise EmailCodeError("邮件验证码发送失败，请稍后再试或联系管理员") from exc
            if not sent:
                raise EmailCodeError("邮件服务未配置或暂不可用，请联系站点管理员")
            with portal.user_portal_service.Session() as db:
                db.add(
                    UserEmailCodeModel(
                        email=normalized,
                        purpose=purpose,
                        code_hash=_digest(normalized, purpose, code),
                        expires_at=(beijing_now() + timedelta(seconds=CODE_TTL_SECONDS)).strftime(
                            "%Y-%m-%d %H:%M:%S"
                        ),
                        used_at="",
                        created_at=beijing_now_str(),
                    )
                )
                db.commit()
            # A fresh code gets a fresh guessing budget.  The per-IP limits still
            # bound how often an attacker can obtain one.
            auth_rate_limiters.email_code_failures.reset(self._failure_key(normalized, purpose))
        return self.sent_payload()

    @staticmethod
    def sent_payload() -> dict[str, Any]:
        """Uniform public response for a send request.

        Callers use the same payload when they deliberately do not send a mail
        (e.g. the address is already registered) so the response shape cannot
        be used to enumerate accounts.
        """
        return {"sent": True, "expires_in": CODE_TTL_SECONDS, "retry_after": RESEND_COOLDOWN_SECONDS}

    @staticmethod
    def _failure_key(email: str, purpose: str) -> str:
        return f"{purpose}:{email}"

    @staticmethod
    def _invalidate_active_codes(db: Any, email: str, purpose: str) -> None:
        rows = db.execute(
            select(UserEmailCodeModel).where(
                UserEmailCodeModel.email == email,
                UserEmailCodeModel.purpose == purpose,
                UserEmailCodeModel.used_at == "",
            )
        ).scalars().all()
        now = beijing_now_str()
        for row in rows:
            row.used_at = now

    def verify_code(self, email: object, purpose: str, code: object) -> bool:
        if purpose not in ALLOWED_PURPOSES:
            raise EmailCodeError("验证码用途无效")
        try:
            normalized = portal.normalize_email(email)
        except portal.UserPortalError as exc:
            raise EmailCodeError(str(exc)) from exc
        raw_code = _normalise_code(code)
        failure_key = self._failure_key(normalized, purpose)
        wanted = _digest(normalized, purpose, raw_code)
        with self._lock:
            retry_after = auth_rate_limiters.email_code_failures.check(failure_key)
            if retry_after:
                raise EmailCodeError(
                    "验证码错误次数过多，请重新获取验证码后再试",
                    code="too_many_attempts",
                    retry_after=retry_after,
                )
            if not raw_code:
                raise EmailCodeError("请输入邮箱验证码")
            with portal.user_portal_service.Session() as db:
                rows = db.execute(
                    select(UserEmailCodeModel)
                    .where(
                        UserEmailCodeModel.email == normalized,
                        UserEmailCodeModel.purpose == purpose,
                        UserEmailCodeModel.used_at == "",
                    )
                    .order_by(UserEmailCodeModel.id.desc())
                    .limit(20)
                ).scalars().all()
                match = None
                for row in rows:
                    if self._future(row.expires_at) and secrets.compare_digest(
                        str(row.code_hash or ""), wanted
                    ):
                        match = row
                        break
                if match is None:
                    decision = auth_rate_limiters.email_code_failures.record_failure(failure_key)
                    if decision.locked:
                        # Five wrong guesses burn every outstanding code for
                        # this address+purpose: a later correct guess must not
                        # win after the limiter memory is gone.
                        self._invalidate_active_codes(db, normalized, purpose)
                        db.commit()
                        raise EmailCodeError(
                            "验证码错误次数过多，请重新获取验证码后再试"
                        )
                    raise EmailCodeError("邮箱验证码不正确或已过期")
                match.used_at = beijing_now_str()
                db.commit()
        auth_rate_limiters.email_code_failures.reset(failure_key)
        return True


user_email_code_service = UserEmailCodeService()
