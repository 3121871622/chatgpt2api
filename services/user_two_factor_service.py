"""TOTP two-factor authentication and login challenges (1.9.92).

Stdlib-only RFC 6238 TOTP (SHA-1, 30s step, 6 digits) so it works in the
existing runtime without adding a third-party package.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import threading
import time
import urllib.parse
from datetime import timedelta
from typing import Any

from sqlalchemy import select

from services import user_portal_service as portal
from services.storage.user_center_models import (
    UserTwoFactorModel,
    UserSecurityTokenModel,
)
from utils.timezone import beijing_now, beijing_now_str, parse_to_beijing_naive

LOGIN_CHALLENGE_PURPOSE = "login_2fa"
LOGIN_CHALLENGE_TTL_SECONDS = 300
TOTP_STEP_SECONDS = 30
TOTP_DIGITS = 6


class TwoFactorError(ValueError):
    pass


def _now_counter() -> int:
    return int(time.time()) // TOTP_STEP_SECONDS


def _b32decode(secret: str) -> bytes:
    raw = str(secret or "").strip().upper().replace(" ", "")
    padding = "=" * ((8 - len(raw) % 8) % 8)
    return base64.b32decode(raw + padding, casefold=True)


def _hotp(secret: str, counter: int) -> str:
    digest = hmac.new(_b32decode(secret), int(counter).to_bytes(8, "big"), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = int.from_bytes(digest[offset:offset + 4], "big") & 0x7FFFFFFF
    return f"{code % (10 ** TOTP_DIGITS):0{TOTP_DIGITS}d}"


def _normalise_code(value: object) -> str:
    raw = "".join(ch for ch in str(value or "").strip() if ch.isdigit())
    return raw if len(raw) == TOTP_DIGITS else ""


def _token_hash(raw: object) -> str:
    return hashlib.sha256(str(raw or "").encode("utf-8")).hexdigest()


def _future(value: object) -> bool:
    parsed = parse_to_beijing_naive(value)
    return parsed is not None and parsed > beijing_now().replace(tzinfo=None)


def generate_secret() -> str:
    return base64.b32encode(os.urandom(20)).decode("ascii").rstrip("=")


def otpauth_uri(email: str, secret: str) -> str:
    issuer = "QingMengGPT"
    label = urllib.parse.quote(f"{issuer}:{email or 'user'}", safe="")
    return (
        f"otpauth://totp/{label}?secret={urllib.parse.quote(secret)}"
        f"&issuer={urllib.parse.quote(issuer)}&algorithm=SHA1&digits={TOTP_DIGITS}"
        f"&period={TOTP_STEP_SECONDS}"
    )


class UserTwoFactorService:
    def __init__(self) -> None:
        self._lock = threading.RLock()

    @staticmethod
    def _get(db: Any, user_id: str) -> UserTwoFactorModel | None:
        return db.get(UserTwoFactorModel, str(user_id))

    def status(self, user_id: object) -> dict[str, Any]:
        with portal.user_portal_service.Session() as db:
            row = self._get(db, str(user_id))
            return {
                "enabled": bool(row is not None and row.enabled),
                "confirmed_at": str(row.confirmed_at or "") if row is not None else "",
            }

    def is_enabled(self, user_id: object) -> bool:
        return bool(self.status(user_id)["enabled"])

    def begin_setup(self, user_id: object, email: object = "") -> dict[str, Any]:
        key = str(user_id or "").strip()
        with self._lock:
            with portal.user_portal_service.Session() as db:
                row = self._get(db, key)
                if row is not None and row.enabled:
                    raise TwoFactorError("两步验证已开启；如需重新设置请先关闭")
                secret = generate_secret()
                now = beijing_now_str()
                if row is None:
                    row = UserTwoFactorModel(
                        user_id=key, created_at=now, updated_at=now,
                        enabled=False, confirmed_at="", last_counter=0, secret=secret,
                    )
                    db.add(row)
                else:
                    row.secret = secret
                    row.enabled = False
                    row.confirmed_at = ""
                    row.last_counter = 0
                    row.updated_at = now
                db.commit()
        normalized_email = str(email or "").strip()
        return {"secret": secret, "otpauth_uri": otpauth_uri(normalized_email, secret), "step": 30}

    @staticmethod
    def _match_counter(secret: str, code: str, *, after: int = 0) -> int | None:
        now = _now_counter()
        for counter in (now, now - 1, now + 1):
            if counter > after and hmac.compare_digest(_hotp(secret, counter), code):
                return counter
        return None

    def enable(self, user_id: object, code: object) -> dict[str, Any]:
        key = str(user_id or "").strip()
        raw_code = _normalise_code(code)
        if not raw_code:
            raise TwoFactorError("请输入 6 位验证码")
        with self._lock:
            with portal.user_portal_service.Session() as db:
                row = self._get(db, key)
                if row is None or not row.secret or row.enabled:
                    raise TwoFactorError("请先开始设置两步验证")
                counter = self._match_counter(str(row.secret), raw_code)
                if counter is None:
                    raise TwoFactorError("验证码不正确或已过期，请确认设备时间后重试")
                row.enabled = True
                row.confirmed_at = beijing_now_str()
                row.updated_at = beijing_now_str()
                db.commit()
                return {"enabled": True, "confirmed_at": row.confirmed_at}

    def disable(self, user_id: object) -> dict[str, Any]:
        key = str(user_id or "").strip()
        with self._lock:
            with portal.user_portal_service.Session() as db:
                row = self._get(db, key)
                if row is None or not row.enabled:
                    raise TwoFactorError("两步验证未开启")
                row.enabled = False
                row.secret = ""
                row.confirmed_at = ""
                row.last_counter = 0
                row.updated_at = beijing_now_str()
                db.commit()
        return {"enabled": False}

    def verify_code(self, user_id: object, code: object) -> bool:
        key = str(user_id or "").strip()
        raw_code = _normalise_code(code)
        if not raw_code:
            return False
        with self._lock:
            with portal.user_portal_service.Session() as db:
                row = self._get(db, key)
                if row is None or not row.enabled or not row.secret:
                    return False
                # Never accept a time-step that already authenticated once.
                # The +-1 window still tolerates small clock drift, but a
                # code observed in an earlier challenge cannot be replayed.
                counter = self._match_counter(
                    str(row.secret), raw_code, after=int(row.last_counter or 0)
                )
                if counter is None:
                    return False
                row.last_counter = counter
                row.updated_at = beijing_now_str()
                db.commit()
                return True

    def issue_login_challenge(self, user_id: object) -> dict[str, Any]:
        key = str(user_id or "").strip()
        raw = secrets.token_urlsafe(32)
        with portal.user_portal_service.Session() as db:
            db.add(
                UserSecurityTokenModel(
                    token_hash=_token_hash(raw),
                    user_id=key,
                    purpose=LOGIN_CHALLENGE_PURPOSE,
                    expires_at=(beijing_now() + timedelta(seconds=LOGIN_CHALLENGE_TTL_SECONDS)).strftime(
                        "%Y-%m-%d %H:%M:%S"
                    ),
                    used_at="",
                    created_at=beijing_now_str(),
                )
            )
            db.commit()
        return {"challenge_token": raw, "expires_in": LOGIN_CHALLENGE_TTL_SECONDS}

    def usable_login_challenge_user(self, raw_token: object) -> str:
        """Return the challenge's user id when it is unused and unexpired.

        The login route checks this before touching the TOTP counter, so an
        expired/replayed challenge can never burn a valid code.
        """
        token = str(raw_token or "").strip()
        if not token:
            return ""
        with portal.user_portal_service.Session() as db:
            row = db.get(UserSecurityTokenModel, _token_hash(token))
            if (
                row is None
                or str(row.purpose or "") != LOGIN_CHALLENGE_PURPOSE
                or str(row.used_at or "")
                or not _future(row.expires_at)
            ):
                return ""
            return str(row.user_id or "")

    def consume_login_challenge(self, user_id: object, raw_token: object) -> bool:
        key = str(user_id or "").strip()
        token = str(raw_token or "").strip()
        if not key or not token:
            return False
        with portal.user_portal_service.Session() as db:
            row = db.get(UserSecurityTokenModel, _token_hash(token))
            if (
                row is None
                or str(row.user_id or "") != key
                or str(row.purpose or "") != LOGIN_CHALLENGE_PURPOSE
                or str(row.used_at or "")
                or not _future(row.expires_at)
            ):
                return False
            row.used_at = beijing_now_str()
            db.commit()
            return True


user_two_factor_service = UserTwoFactorService()
