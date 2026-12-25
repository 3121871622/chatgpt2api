"""Second-level password and one-shot security verification tokens (1.9.91).

This is our equivalent of new-api's "security verification" dialog: a user who
has set a secondary password must verify it before sensitive portal actions.
The login password is never accepted as the second factor.
"""
from __future__ import annotations

import hashlib
import secrets
import threading
from datetime import timedelta
from typing import Any

from sqlalchemy import select

from services import user_portal_service as portal
from services.storage.user_center_models import (
    UserAccountModel,
    UserSecurityModel,
    UserSecurityTokenModel,
    UserSessionModel,
)
from utils.timezone import beijing_now, beijing_now_str, parse_to_beijing_naive

TOKEN_HEADER = "X-Secondary-Token"
TOKEN_PURPOSE = "sensitive"
TOKEN_TTL_SECONDS = 300
MAX_FAILED_ATTEMPTS = 5
LOCK_SECONDS = 300
MIN_SECONDARY_PASSWORD_LENGTH = 6
MAX_SECONDARY_PASSWORD_LENGTH = 64


class SecurityError(ValueError):
    pass


def _token_hash(raw: str) -> str:
    return hashlib.sha256(str(raw or "").encode("utf-8")).hexdigest()


def _expiry_future(value: object) -> bool:
    parsed = parse_to_beijing_naive(value)
    if parsed is None:
        return False
    return parsed > beijing_now().replace(tzinfo=None)


class UserSecurityService:
    def __init__(self) -> None:
        self._lock = threading.RLock()

    @staticmethod
    def _now() -> str:
        return beijing_now_str()

    def _get(self, session: Any, user_id: str) -> UserSecurityModel | None:
        return session.get(UserSecurityModel, str(user_id))

    def has_secondary_password(self, user_id: object) -> bool:
        key = str(user_id or "").strip()
        if not key:
            return False
        with portal.user_portal_service.Session() as db:
            row = self._get(db, key)
            return bool(row is not None and row.secondary_password_hash)

    def status(self, user_id: object) -> dict[str, Any]:
        key = str(user_id or "").strip()
        with portal.user_portal_service.Session() as db:
            row = self._get(db, key)
            locked = False
            locked_until = ""
            if row is not None and row.locked_until:
                locked_until = str(row.locked_until)
                locked = _expiry_future(locked_until)
            return {
                "has_secondary_password": bool(row is not None and row.secondary_password_hash),
                "locked": locked,
                "locked_until": locked_until if locked else "",
                "failed_attempts": int(row.failed_attempts or 0) if row is not None and locked else 0,
                "min_length": MIN_SECONDARY_PASSWORD_LENGTH,
            }

    def _verify_login_password(self, session: Any, user_id: str, password: str) -> UserAccountModel:
        user = session.get(UserAccountModel, str(user_id))
        if user is None or str(user.status or "") != "active":
            raise SecurityError("用户不存在或不可用")
        from services.user_portal_service import verify_password

        if not verify_password(str(password or ""), str(user.password_hash or "")):
            raise SecurityError("登录密码不正确")
        return user

    def check_login_password(self, user_id: object, password: object) -> bool:
        try:
            with portal.user_portal_service.Session() as db:
                self._verify_login_password(db, str(user_id or ""), str(password or ""))
            return True
        except SecurityError:
            return False

    def change_login_password(
        self,
        user_id: object,
        *,
        current_password: str,
        new_password: str,
        current_session_id: str = "",
    ) -> dict[str, Any]:
        key = str(user_id or "").strip()
        try:
            portal.user_portal_service.validate_password(new_password)
        except portal.UserPortalError as exc:
            raise SecurityError(str(exc)) from exc
        if str(current_password or "") == str(new_password or ""):
            raise SecurityError("新密码不能与当前密码相同")
        with self._lock:
            with portal.user_portal_service.Session() as db:
                self._verify_login_password(db, key, current_password)
                user = db.get(UserAccountModel, key)
                if user is None:
                    raise SecurityError("用户不存在或不可用")
                user.password_hash = portal.hash_password(
                    str(new_password), iterations=portal.user_portal_service._password_iterations
                )
                user.updated_at = beijing_now_str()
                db.commit()
            revoked = self.revoke_other_sessions(key, current_session_id=current_session_id)
        return {"changed": True, "revoked_sessions": revoked}

    def set_secondary_password(
        self,
        user_id: object,
        *,
        login_password: str,
        new_password: str,
        current_password: str = "",
    ) -> dict[str, Any]:
        key = str(user_id or "").strip()
        raw = str(new_password or "")
        if len(raw) < MIN_SECONDARY_PASSWORD_LENGTH:
            raise SecurityError(f"二级密码至少需要 {MIN_SECONDARY_PASSWORD_LENGTH} 位")
        if len(raw) > MAX_SECONDARY_PASSWORD_LENGTH:
            raise SecurityError("二级密码过长")
        with self._lock:
            with portal.user_portal_service.Session() as db:
                self._verify_login_password(db, key, login_password)
                from services.user_portal_service import verify_password

                user = db.get(UserAccountModel, key)
                if user is not None and verify_password(raw, str(user.password_hash or "")):
                    raise SecurityError("二级密码不能与登录密码相同")
                row = self._get(db, key)
                existing = bool(row is not None and row.secondary_password_hash)
                if existing:
                    if not current_password or not verify_password(
                        str(current_password or ""), str(row.secondary_password_hash or "")
                    ):
                        raise SecurityError("当前二级密码不正确")
                if row is None:
                    row = UserSecurityModel(
                        user_id=key, created_at=self._now(), updated_at=self._now()
                    )
                    db.add(row)
                from services.user_portal_service import hash_password

                row.secondary_password_hash = hash_password(raw)
                row.failed_attempts = 0
                row.locked_until = ""
                row.updated_at = self._now()
                db.commit()
        return self.status(key)

    def disable_secondary_password(
        self, user_id: object, *, login_password: str, current_password: str
    ) -> dict[str, Any]:
        key = str(user_id or "").strip()
        with self._lock:
            with portal.user_portal_service.Session() as db:
                self._verify_login_password(db, key, login_password)
                row = self._get(db, key)
                if row is None or not row.secondary_password_hash:
                    raise SecurityError("尚未设置二级密码")
                from services.user_portal_service import verify_password

                if not verify_password(
                    str(current_password or ""), str(row.secondary_password_hash or "")
                ):
                    raise SecurityError("二级密码不正确")
                row.secondary_password_hash = ""
                row.failed_attempts = 0
                row.locked_until = ""
                row.updated_at = self._now()
                db.commit()
        return self.status(key)

    def verify(self, user_id: object, password: str) -> dict[str, Any]:
        key = str(user_id or "").strip()
        with self._lock:
            with portal.user_portal_service.Session() as db:
                row = self._get(db, key)
                if row is None or not row.secondary_password_hash:
                    raise SecurityError("尚未设置二级密码")
                now_text = self._now()
                if row.locked_until and _expiry_future(row.locked_until):
                    raise SecurityError("二级密码连续错误次数过多，请稍后再试")
                from services.user_portal_service import verify_password

                if not verify_password(str(password or ""), str(row.secondary_password_hash or "")):
                    row.failed_attempts = int(row.failed_attempts or 0) + 1
                    if row.failed_attempts >= MAX_FAILED_ATTEMPTS:
                        row.locked_until = (
                            beijing_now() + timedelta(seconds=LOCK_SECONDS)
                        ).strftime("%Y-%m-%d %H:%M:%S")
                        row.failed_attempts = 0
                        row.updated_at = now_text
                        db.commit()
                        raise SecurityError("二级密码连续错误次数过多，请 5 分钟后再试")
                    row.updated_at = now_text
                    db.commit()
                    raise SecurityError("二级密码不正确")
                row.failed_attempts = 0
                row.locked_until = ""
                row.updated_at = now_text
                raw_token = secrets.token_urlsafe(32)
                db.add(
                    UserSecurityTokenModel(
                        token_hash=_token_hash(raw_token),
                        user_id=key,
                        purpose=TOKEN_PURPOSE,
                        expires_at=(beijing_now() + timedelta(seconds=TOKEN_TTL_SECONDS)).strftime(
                            "%Y-%m-%d %H:%M:%S"
                        ),
                        used_at="",
                        created_at=now_text,
                    )
                )
                db.commit()
                return {"token": raw_token, "expires_in": TOKEN_TTL_SECONDS}

    def consume_token(self, user_id: object, raw_token: object) -> bool:
        """Consume a one-shot security token; returns False for any invalid token."""
        key = str(user_id or "").strip()
        token = str(raw_token or "").strip()
        if not key or not token:
            return False
        with self._lock:
            with portal.user_portal_service.Session() as db:
                row = db.get(UserSecurityTokenModel, _token_hash(token))
                if (
                    row is None
                    or str(row.user_id or "") != key
                    or str(row.purpose or "") != TOKEN_PURPOSE
                    or str(row.used_at or "")
                    or not _expiry_future(row.expires_at)
                ):
                    return False
                row.used_at = self._now()
                db.commit()
                return True

    def require_sensitive_action(self, user_id: object, raw_token: object) -> None:
        """Raise SecurityError unless action is allowed (no password = allowed)."""
        if not self.has_secondary_password(user_id):
            return
        if not self.consume_token(user_id, raw_token):
            raise SecurityError("请先完成二级密码验证")

    # ------------------------------------------------------------ sessions
    def list_sessions(self, user_id: object, *, current_session_id: str = "") -> list[dict[str, Any]]:
        key = str(user_id or "").strip()
        with portal.user_portal_service.Session() as db:
            rows = db.execute(
                select(UserSessionModel)
                .where(
                    UserSessionModel.user_id == key,
                    UserSessionModel.revoked_at == "",
                )
                .order_by(UserSessionModel.last_seen_at.desc(), UserSessionModel.created_at.desc())
            ).scalars().all()
            return [
                {
                    "id": str(row.id or ""),
                    "current": bool(current_session_id and str(row.id or "") == str(current_session_id)),
                    "created_at": str(row.created_at or ""),
                    "last_seen_at": str(row.last_seen_at or ""),
                    "expires_at": str(row.expires_at or ""),
                    "active": _expiry_future(row.expires_at),
                }
                for row in rows
                if _expiry_future(row.expires_at)
            ]

    def revoke_session(self, user_id: object, session_id: object) -> bool:
        key = str(user_id or "").strip()
        sid = str(session_id or "").strip()
        if not key or not sid:
            return False
        with self._lock:
            with portal.user_portal_service.Session() as db:
                row = db.get(UserSessionModel, sid)
                if row is None or str(row.user_id or "") != key or str(row.revoked_at or ""):
                    return False
                if not _expiry_future(row.expires_at):
                    return False
                row.revoked_at = self._now()
                db.commit()
                return True

    def revoke_other_sessions(self, user_id: object, *, current_session_id: str = "") -> int:
        key = str(user_id or "").strip()
        if not key:
            return 0
        with self._lock:
            with portal.user_portal_service.Session() as db:
                rows = db.execute(
                    select(UserSessionModel).where(
                        UserSessionModel.user_id == key,
                        UserSessionModel.revoked_at == "",
                    )
                ).scalars().all()
                count = 0
                now = self._now()
                for row in rows:
                    if str(row.id or "") == str(current_session_id or ""):
                        continue
                    if not _expiry_future(row.expires_at):
                        continue
                    row.revoked_at = now
                    count += 1
                db.commit()
                return count


user_security_service = UserSecurityService()
