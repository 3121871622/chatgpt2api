"""User portal accounts, sessions and route policy.

This module is intentionally separate from the admin auth service: a portal
session must never satisfy ``require_identity`` / ``require_admin`` and the
admin password or path must never be mixed with the user portal policy.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import uuid
from collections.abc import Mapping
from datetime import timedelta
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from services.application_database import (
    DEFAULT_DATA_DIR,
    initialize_application_database,
    resolve_database_url,
)
from services.storage.user_center_models import (
    UserAccountModel,
    UserGroupModel,
    UserSessionModel,
)
from utils.timezone import DATETIME_FORMAT, beijing_now, beijing_now_str, parse_to_beijing_naive


SESSION_COOKIE_NAME = "qm_user_session"
CSRF_HEADER_NAME = "X-CSRF-Token"

_PASSWORD_SCHEME = "pbkdf2_sha256"
_PASSWORD_ITERATIONS = 260_000
_PASSWORD_SALT_BYTES = 16
_PASSWORD_HASH_BYTES = 32
_PASSWORD_MIN_BOUND = 6
_PASSWORD_MAX_BOUND = 64
_PASSWORD_MAX_LENGTH = 200
_SESSION_TTL_HOURS_DEFAULT = 168
_SESSION_TTL_HOURS_MIN = 1
_SESSION_TTL_HOURS_MAX = 720
_DEFAULT_PORTAL_PATH = "/user"
_DEFAULT_PASSWORD_MIN_LENGTH = 8
_EMAIL_MAX_LENGTH = 320
_DISPLAY_NAME_MAX_LENGTH = 120

# Paths that already belong to the app, a public API, or a fixed server route.
# A portal path must never shadow any of these.
_RESERVED_PORTAL_PATHS = frozenset(
    {
        "/",
        "/api",
        "/api/admin",
        "/api/user",
        "/auth",
        "/v1",
        "/assets",
        "/images",
        "/image-thumbnails",
        "/login",
        "/status",
        "/admin-recover",
        "/favicon.ico",
        "/logo.svg",
        "/version",
        "/docs",
        "/redoc",
        "/openapi.json",
        "/index.html",
        "/user.html",
        "/user/index.html",
    }
)
_PATH_SEGMENT_RE = re.compile(r"^[A-Za-z0-9._~-]{1,64}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# A small, local deny-list so the policy works without any external service.
# Only new/changed passwords are checked; existing hashes are never revalidated.
_COMMON_WEAK_PASSWORDS = frozenset(
    {
        "password",
        "password1",
        "password12",
        "password123",
        "password1234",
        "passw0rd",
        "p@ssw0rd",
        "p@ssword",
        "qwerty123",
        "qwertyuiop",
        "q1w2e3r4",
        "1q2w3e4r",
        "1qaz2wsx",
        "12345678",
        "123456789",
        "1234567890",
        "11111111",
        "00000000",
        "88888888",
        "abc12345",
        "abc123456",
        "abcd1234",
        "a1234567",
        "a123456789",
        "aa123456",
        "qq123456",
        "woaini1314",
        "iloveyou",
        "admin123",
        "admin1234",
        "welcome1",
        "welcome123",
        "letmein1",
        "monkey123",
        "dragon123",
        "football1",
        "sunshine1",
        "princess1",
        "123123123",
        "abcdefgh",
        "abcdefgh1",
        "test1234",
        "test123456",
        "changeme",
        "changeme1",
    }
)


def _looks_like_weak_password(value: str) -> bool:
    """Reject trivial patterns in addition to the local common-password list."""
    folded = value.casefold()
    if folded in _COMMON_WEAK_PASSWORDS:
        return True
    if len(set(folded)) < 4:
        return True
    classes = (
        any(ch.isalpha() for ch in value)
        + any(ch.isdigit() for ch in value)
        + any(not ch.isalnum() for ch in value)
    )
    return classes < 2

_DEFAULT_SETTINGS: dict[str, Any] = {
    "enabled": True,
    "path": _DEFAULT_PORTAL_PATH,
    "registration_enabled": True,
    "email_verification_required": False,
    "email_domain_restriction_enabled": False,
    "email_domain_whitelist": [],
    "email_alias_restriction_enabled": False,
    "password_min_length": _DEFAULT_PASSWORD_MIN_LENGTH,
    "session_ttl_hours": _SESSION_TTL_HOURS_DEFAULT,
    "checkin_enabled": False,
    "checkin_reward_min_cents": 10,
    "checkin_reward_max_cents": 50,
    "invite_enabled": False,
    "invite_reward_inviter_cents": 0,
    "invite_reward_invitee_cents": 0,
    "updated_at": "",
}
_EDITABLE_SETTINGS = (
    "enabled",
    "path",
    "registration_enabled",
    "email_verification_required",
    "email_domain_restriction_enabled",
    "email_domain_whitelist",
    "email_alias_restriction_enabled",
    "password_min_length",
    "session_ttl_hours",
    "checkin_enabled",
    "checkin_reward_min_cents",
    "checkin_reward_max_cents",
    "invite_enabled",
    "invite_reward_inviter_cents",
    "invite_reward_invitee_cents",
)


class UserPortalError(ValueError):
    """A user-facing validation/auth failure (mapped to HTTP 400/401)."""


def _clean(value: object) -> str:
    return str(value or "").strip()


def _as_bool(value: object, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"1", "true", "yes", "on"}:
            return True
        if lowered in {"0", "false", "no", "off"}:
            return False
    if isinstance(value, (int, float)):
        return bool(value)
    return default


def _normalise_domain_whitelist(value: object) -> list[str]:
    if isinstance(value, str):
        items: list[object] = re.split(r"[\s,，;；]+", value)
    elif isinstance(value, (list, tuple, set)):
        items = list(value)
    else:
        raise UserPortalError("邮箱域名白名单必须是数组或逗号分隔字符串")
    domains: list[str] = []
    for item in items:
        domain = _clean(item).lower().lstrip("@")
        if not domain:
            continue
        if (
            len(domain) > 253
            or "." not in domain
            or not re.fullmatch(r"[a-z0-9.-]+", domain)
            or ".." in domain
            or domain.startswith(".")
            or domain.endswith(".")
        ):
            raise UserPortalError(f"邮箱域名格式无效：{domain}")
        if domain not in domains:
            domains.append(domain)
    return domains[:100]


def _clamped_int(value: object, default: int, minimum: int, maximum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


def _bare_path(value: object) -> str:
    return str(value or "").strip().strip("/").casefold()


def paths_overlap(left: object, right: object) -> bool:
    """True when two URL path bases collide (same or one is a prefix of the other)."""
    left_path = _bare_path(left)
    right_path = _bare_path(right)
    if not left_path or not right_path:
        return False
    return (
        left_path == right_path
        or left_path.startswith(right_path + "/")
        or right_path.startswith(left_path + "/")
    )


def normalize_portal_path(value: object) -> str:
    """Return the canonical user portal path or raise ``UserPortalError``."""
    raw = _clean(value)
    if not raw:
        raise UserPortalError("用户端路径不能为空")
    if not raw.startswith("/"):
        raw = "/" + raw
    raw = raw.rstrip("/") or "/"
    if "//" in raw:
        raise UserPortalError("用户端路径不能包含连续的斜杠")
    if raw in _RESERVED_PORTAL_PATHS:
        raise UserPortalError(f"用户端路径不能使用保留路径：{raw}")
    if len(raw) > 128:
        raise UserPortalError("用户端路径过长")
    segments = raw.strip("/").split("/")
    for segment in segments:
        if segment in {".", ".."}:
            raise UserPortalError("用户端路径不能包含 . 或 ..")
        if not _PATH_SEGMENT_RE.fullmatch(segment):
            raise UserPortalError("用户端路径只能包含字母、数字、点、下划线、~ 和 -")
    return raw


def normalize_email(value: object) -> str:
    email = _clean(value).lower()
    if not email or len(email) > _EMAIL_MAX_LENGTH or not _EMAIL_RE.fullmatch(email):
        raise UserPortalError("请输入有效的邮箱地址")
    return email


def hash_password(password: str, *, iterations: int = _PASSWORD_ITERATIONS) -> str:
    """PBKDF2-HMAC-SHA256, versioned as scheme$iterations$salt$digest."""
    salt = secrets.token_bytes(_PASSWORD_SALT_BYTES)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        str(password).encode("utf-8"),
        salt,
        max(10_000, int(iterations)),
        dklen=_PASSWORD_HASH_BYTES,
    )
    return f"{_PASSWORD_SCHEME}${int(iterations)}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    raw = _clean(encoded)
    parts = raw.split("$")
    if len(parts) != 4 or parts[0] != _PASSWORD_SCHEME:
        return False
    try:
        iterations = int(parts[1])
        salt = bytes.fromhex(parts[2])
        expected = bytes.fromhex(parts[3])
    except (ValueError, TypeError):
        return False
    if iterations < 10_000 or len(salt) < 8 or not expected:
        return False
    actual = hashlib.pbkdf2_hmac(
        "sha256",
        str(password).encode("utf-8"),
        salt,
        iterations,
        dklen=len(expected),
    )
    return hmac.compare_digest(actual, expected)


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(str(raw_token or "").encode("utf-8")).hexdigest()


def _expiry_is_future(value: object) -> bool:
    parsed = parse_to_beijing_naive(value)
    if parsed is None:
        return False
    return parsed > beijing_now().replace(tzinfo=None)


def user_to_dict(user: UserAccountModel) -> dict[str, Any]:
    return {
        "id": str(user.id or ""),
        "email": str(user.email or ""),
        "display_name": str(user.display_name or ""),
        "group_id": user.group_id,
        "status": str(user.status or ""),
        "email_verified_at": str(user.email_verified_at or ""),
        "created_at": str(user.created_at or ""),
        "last_login_at": str(user.last_login_at or ""),
    }


class UserPortalService:
    """File-backed portal policy + DB-backed portal users and sessions."""

    def __init__(
        self,
        data_dir: Path | str | None = None,
        database_url: str | None = None,
        *,
        password_iterations: int = _PASSWORD_ITERATIONS,
    ) -> None:
        self._data_dir = Path(data_dir) if data_dir is not None else Path(DEFAULT_DATA_DIR)
        self._settings_path = self._data_dir / "user_portal.json"
        self._lock = threading.RLock()
        self._cache: dict[str, Any] | None = None
        self._cache_marker: tuple[int, int] | None = None
        self._password_iterations = max(10_000, int(password_iterations))
        self._database_url = database_url or resolve_database_url()
        self._engine = initialize_application_database(self._database_url)
        self.Session = sessionmaker(bind=self._engine, expire_on_commit=False)

    # ------------------------------------------------------------------ policy
    def _default_settings(self) -> dict[str, Any]:
        return dict(_DEFAULT_SETTINGS)

    def _load_from_disk(self) -> dict[str, Any]:
        state = self._default_settings()
        try:
            raw = json.loads(self._settings_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = None
        if isinstance(raw, Mapping):
            if "enabled" in raw:
                state["enabled"] = _as_bool(raw.get("enabled"), state["enabled"])
            if "registration_enabled" in raw:
                state["registration_enabled"] = _as_bool(
                    raw.get("registration_enabled"), state["registration_enabled"]
                )
            if "email_verification_required" in raw:
                state["email_verification_required"] = _as_bool(
                    raw.get("email_verification_required"),
                    state["email_verification_required"],
                )
            if "email_domain_restriction_enabled" in raw:
                state["email_domain_restriction_enabled"] = _as_bool(
                    raw.get("email_domain_restriction_enabled"),
                    state["email_domain_restriction_enabled"],
                )
            if "email_alias_restriction_enabled" in raw:
                state["email_alias_restriction_enabled"] = _as_bool(
                    raw.get("email_alias_restriction_enabled"),
                    state["email_alias_restriction_enabled"],
                )
            if "email_domain_whitelist" in raw:
                try:
                    state["email_domain_whitelist"] = _normalise_domain_whitelist(
                        raw.get("email_domain_whitelist")
                    )
                except UserPortalError:
                    state["email_domain_whitelist"] = []
            if "path" in raw:
                try:
                    state["path"] = normalize_portal_path(raw.get("path"))
                except UserPortalError:
                    state["path"] = _DEFAULT_PORTAL_PATH
            state["password_min_length"] = _clamped_int(
                raw.get("password_min_length"),
                state["password_min_length"],
                _PASSWORD_MIN_BOUND,
                _PASSWORD_MAX_BOUND,
            )
            state["session_ttl_hours"] = _clamped_int(
                raw.get("session_ttl_hours"),
                state["session_ttl_hours"],
                _SESSION_TTL_HOURS_MIN,
                _SESSION_TTL_HOURS_MAX,
            )
            state["checkin_enabled"] = _as_bool(
                raw.get("checkin_enabled"), state["checkin_enabled"]
            )
            state["checkin_reward_min_cents"] = _clamped_int(
                raw.get("checkin_reward_min_cents"),
                state["checkin_reward_min_cents"],
                0,
                1000000,
            )
            state["checkin_reward_max_cents"] = _clamped_int(
                raw.get("checkin_reward_max_cents"),
                state["checkin_reward_max_cents"],
                0,
                1000000,
            )
            state["invite_enabled"] = _as_bool(
                raw.get("invite_enabled"), state["invite_enabled"]
            )
            state["invite_reward_inviter_cents"] = _clamped_int(
                raw.get("invite_reward_inviter_cents"),
                state["invite_reward_inviter_cents"],
                0,
                1000000,
            )
            state["invite_reward_invitee_cents"] = _clamped_int(
                raw.get("invite_reward_invitee_cents"),
                state["invite_reward_invitee_cents"],
                0,
                1000000,
            )
            state["updated_at"] = _clean(raw.get("updated_at"))
        return state

    def _refresh_cache_locked(self) -> None:
        try:
            stat = self._settings_path.stat()
            marker: tuple[int, int] | None = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            marker = None
        if self._cache is None or marker != self._cache_marker:
            self._cache = self._load_from_disk()
            self._cache_marker = marker

    def settings(self) -> dict[str, Any]:
        with self._lock:
            self._refresh_cache_locked()
            return dict(self._cache or self._default_settings())

    def is_enabled(self) -> bool:
        return bool(self.settings().get("enabled"))

    def settings_view(self) -> dict[str, Any]:
        settings = self.settings()
        admin_path = self._current_admin_path()
        settings["conflict_with_admin_path"] = bool(
            admin_path and paths_overlap(settings["path"], admin_path)
        )
        return settings

    def public_config(self) -> dict[str, Any]:
        settings = self.settings()
        return {
            "enabled": bool(settings["enabled"]),
            "path": settings["path"],
            "registration_enabled": bool(settings["registration_enabled"]),
            "password_min_length": int(settings["password_min_length"]),
            "email_verification_required": self.email_verification_required(settings),
            "email_domain_restriction_enabled": bool(
                settings.get("email_domain_restriction_enabled")
            ),
            "email_domain_whitelist": list(settings.get("email_domain_whitelist") or []),
            "email_alias_restriction_enabled": bool(
                settings.get("email_alias_restriction_enabled")
            ),
            "invite_enabled": bool(settings.get("invite_enabled")),
            "invite_reward_inviter_cents": int(settings.get("invite_reward_inviter_cents") or 0),
            "invite_reward_invitee_cents": int(settings.get("invite_reward_invitee_cents") or 0),
        }

    @staticmethod
    def _env_requires_email_verification() -> bool:
        raw = os.environ.get("QINGMENG_AUTH_REQUIRE_EMAIL_VERIFICATION", "")
        return raw.strip().lower() in {"1", "true", "yes", "on"}

    def email_verification_required(
        self, settings: Mapping[str, Any] | None = None
    ) -> bool:
        """Effective "email verification required" policy.

        The admin setting wins normally; ``QINGMENG_AUTH_REQUIRE_EMAIL_VERIFICATION``
        can force it on (never off) without editing the settings file.  It is
        also reflected in the public config so the signup form keeps showing
        the e-mail code field when the override is active.
        """
        current = settings if settings is not None else self.settings()
        return bool(current.get("email_verification_required")) or self._env_requires_email_verification()

    @staticmethod
    def _current_admin_path() -> str:
        # Lazy import avoids an import cycle with admin_auth_service (which may
        # later call back into this module for path conflict validation).
        try:
            from services.admin_auth_service import admin_auth_service

            return str(admin_auth_service.current_admin_path() or "")
        except Exception:
            return ""

    def current_portal_path(self, *, admin_path: str | None = None) -> str:
        """Effective user portal path for serve_web; empty when disabled/conflicting."""
        settings = self.settings()
        if not settings["enabled"]:
            return ""
        if admin_path is None:
            admin_path = self._current_admin_path()
        if admin_path and paths_overlap(settings["path"], admin_path):
            return ""
        return str(settings["path"])

    def update_settings(
        self,
        patch: Mapping[str, Any],
        *,
        admin_path: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            self._refresh_cache_locked()
            state = dict(self._cache or self._default_settings())
            for key in _EDITABLE_SETTINGS:
                if key not in patch or patch[key] is None:
                    continue
                if key in {
                    "enabled",
                    "registration_enabled",
                    "email_verification_required",
                    "email_domain_restriction_enabled",
                    "email_alias_restriction_enabled",
                    "checkin_enabled",
                    "invite_enabled",
                }:
                    state[key] = _as_bool(patch[key], bool(state.get(key)))
                elif key == "path":
                    state[key] = normalize_portal_path(patch[key])
                elif key == "email_domain_whitelist":
                    state[key] = _normalise_domain_whitelist(patch[key])
                else:
                    state[key] = patch[key]
            state["password_min_length"] = _clamped_int(
                state.get("password_min_length"),
                _DEFAULT_PASSWORD_MIN_LENGTH,
                _PASSWORD_MIN_BOUND,
                _PASSWORD_MAX_BOUND,
            )
            state["session_ttl_hours"] = _clamped_int(
                state.get("session_ttl_hours"),
                _SESSION_TTL_HOURS_DEFAULT,
                _SESSION_TTL_HOURS_MIN,
                _SESSION_TTL_HOURS_MAX,
            )
            state["checkin_reward_min_cents"] = _clamped_int(
                state.get("checkin_reward_min_cents"),
                10,
                0,
                1000000,
            )
            state["checkin_reward_max_cents"] = _clamped_int(
                state.get("checkin_reward_max_cents"),
                50,
                0,
                1000000,
            )
            if int(state["checkin_reward_min_cents"]) > int(state["checkin_reward_max_cents"]):
                raise UserPortalError("每日签到奖励下限不能大于上限")
            if state.get("checkin_enabled") and int(state["checkin_reward_min_cents"]) <= 0:
                raise UserPortalError("开启每日签到时，奖励下限和上限都必须大于 0 分")
            state["invite_reward_inviter_cents"] = _clamped_int(
                state.get("invite_reward_inviter_cents"),
                0,
                0,
                1000000,
            )
            state["invite_reward_invitee_cents"] = _clamped_int(
                state.get("invite_reward_invitee_cents"),
                0,
                0,
                1000000,
            )
            state["path"] = normalize_portal_path(state.get("path"))
            if (
                state.get("email_domain_restriction_enabled")
                and not state.get("email_domain_whitelist")
            ):
                raise UserPortalError("开启邮箱域名限制前请先填写允许的邮箱域名")
            if admin_path is None:
                admin_path = self._current_admin_path()
            # A conflicting path is never served (current_portal_path returns
            # ""), but an operator must still be able to switch the portal off
            # while resolving an accidental collision; enabling or saving a
            # conflicting path is rejected.
            if state["enabled"] and admin_path and paths_overlap(state["path"], admin_path):
                raise UserPortalError("用户端路径不能与后台路径相同或互为前缀")
            state["updated_at"] = beijing_now_str()
            payload = {key: state[key] for key in _EDITABLE_SETTINGS}
            payload["updated_at"] = state["updated_at"]
            self._write_locked(payload)
            self._cache = dict(payload)
            try:
                stat = self._settings_path.stat()
                self._cache_marker = (stat.st_mtime_ns, stat.st_size)
            except OSError:
                self._cache_marker = None
            return self.settings_view()

    def _write_locked(self, payload: Mapping[str, Any]) -> None:
        self._settings_path.parent.mkdir(parents=True, exist_ok=True)
        temp = self._settings_path.with_name(self._settings_path.name + ".tmp")
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            os.chmod(temp, 0o600)
        except OSError:
            pass
        os.replace(temp, self._settings_path)

    # ------------------------------------------------------------------- users
    def _user_by_email(self, db: Any, email: str) -> UserAccountModel | None:
        return db.scalar(select(UserAccountModel).where(UserAccountModel.email == email))

    def get_user(self, user_id: object) -> dict[str, Any] | None:
        key = _clean(user_id)
        if not key:
            return None
        with self.Session() as db:
            user = db.get(UserAccountModel, key)
            return user_to_dict(user) if user is not None else None

    def register_user(
        self,
        email: str,
        password: str,
        display_name: str | None = None,
    ) -> tuple[dict[str, Any], bool]:
        """Create a portal account.

        Returns ``(user, pending_email_verification)``.  When verification is
        not required the caller creates a session; otherwise the account stays
        ``pending`` until an email-verification flow (future) activates it.
        """
        settings = self.settings()
        if not settings["enabled"]:
            raise UserPortalError("用户端暂未开放")
        if not settings["registration_enabled"]:
            raise UserPortalError("注册暂未开放")
        email_normalized = self.validate_registration_email(email)
        raw_password = self.validate_password(password)
        name = _clean(display_name) or email_normalized.split("@", 1)[0]
        if len(name) > _DISPLAY_NAME_MAX_LENGTH:
            raise UserPortalError("显示名称过长")
        verification_required = self.email_verification_required(settings)
        now = beijing_now_str()
        with self.Session() as db:
            if self._user_by_email(db, email_normalized) is not None:
                raise UserPortalError("该邮箱已注册")
            default_group = db.scalar(
                select(UserGroupModel)
                .where(UserGroupModel.is_default.is_(True), UserGroupModel.enabled.is_(True))
                .order_by(UserGroupModel.id.asc())
                .limit(1)
            )
            user = UserAccountModel(
                id=uuid.uuid4().hex,
                email=email_normalized,
                display_name=name,
                password_hash=hash_password(raw_password, iterations=self._password_iterations),
                group_id=default_group.id if default_group is not None else None,
                status="pending" if verification_required else "active",
                email_verified_at="",
                created_at=now,
                updated_at=now,
                last_login_at="",
            )
            db.add(user)
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
                raise UserPortalError("该邮箱已注册") from None
            db.refresh(user)
            return user_to_dict(user), verification_required

    def validate_registration_email(self, email: object) -> str:
        """Normalize + enforce the admin's optional domain/alias restrictions."""
        email_normalized = normalize_email(email)
        settings = self.settings()
        local, _, domain = email_normalized.partition("@")
        if settings.get("email_alias_restriction_enabled") and (
            "+" in local or "." in local
        ):
            raise UserPortalError("该邮箱地址不符合管理员设置的邮箱规则（不允许别名）")
        if settings.get("email_domain_restriction_enabled"):
            allowed = [str(item).lower() for item in settings.get("email_domain_whitelist") or []]
            if domain not in allowed:
                raise UserPortalError("该邮箱域名不在管理员设置的允许列表中")
        return email_normalized

    def email_registered(self, email: object) -> bool:
        try:
            email_normalized = normalize_email(email)
        except UserPortalError:
            return False
        with self.Session() as db:
            return self._user_by_email(db, email_normalized) is not None

    def validate_password(self, password: object) -> str:
        """Apply the same password policy to signup, reset and password changes."""
        raw_password = str(password or "")
        minimum = int(self.settings()["password_min_length"])
        if len(raw_password) < minimum:
            raise UserPortalError(f"密码至少需要 {minimum} 位")
        if len(raw_password) > _PASSWORD_MAX_LENGTH:
            raise UserPortalError("密码过长")
        if _looks_like_weak_password(raw_password):
            raise UserPortalError("密码过于简单，请使用不常见的字母、数字和符号组合")
        return raw_password

    def get_user_by_email(self, email: object) -> dict[str, Any] | None:
        try:
            email_normalized = normalize_email(email)
        except UserPortalError:
            return None
        with self.Session() as db:
            user = self._user_by_email(db, email_normalized)
            return user_to_dict(user) if user is not None else None

    def set_password(
        self, user_id: object, new_password: object, *, revoke_sessions: bool = True
    ) -> dict[str, Any]:
        """Set a new login password and optionally revoke all existing sessions."""
        key = _clean(user_id)
        raw_password = self.validate_password(new_password)
        with self.Session() as db:
            user = db.get(UserAccountModel, key)
            if user is None:
                raise UserPortalError("用户不存在")
            user.password_hash = hash_password(
                raw_password, iterations=self._password_iterations
            )
            user.updated_at = beijing_now_str()
            db.commit()
            db.refresh(user)
            result = user_to_dict(user)
        if revoke_sessions:
            self.revoke_all_sessions(key)
        return result

    def activate_email(self, user_id: object) -> dict[str, Any] | None:
        """Mark a pending registration verified and active; idempotent."""
        key = _clean(user_id)
        with self.Session() as db:
            user = db.get(UserAccountModel, key)
            if user is None:
                return None
            if str(user.status or "") != "active":
                user.status = "active"
            if not _clean(user.email_verified_at):
                user.email_verified_at = beijing_now_str()
            user.updated_at = beijing_now_str()
            db.commit()
            db.refresh(user)
            return user_to_dict(user)

    def authenticate(self, email: str, password: str) -> dict[str, Any] | None:
        """Verify email/password. Returns the user dict or None; no status leak."""
        try:
            email_normalized = normalize_email(email)
        except UserPortalError:
            return None
        raw_password = str(password or "")
        with self.Session() as db:
            user = self._user_by_email(db, email_normalized)
            if user is None or not user.password_hash:
                return None
            if not verify_password(raw_password, user.password_hash):
                return None
            if str(user.status or "") != "active":
                return None
            now = beijing_now_str()
            user.last_login_at = now
            user.updated_at = now
            db.commit()
            db.refresh(user)
            return user_to_dict(user)

    def update_profile(self, user_id: object, display_name: str | None) -> dict[str, Any]:
        key = _clean(user_id)
        if not key:
            raise UserPortalError("用户不存在")
        if display_name is None:
            current = self.get_user(key)
            if current is None:
                raise UserPortalError("用户不存在")
            return current
        name = _clean(display_name)
        if len(name) > _DISPLAY_NAME_MAX_LENGTH:
            raise UserPortalError("显示名称过长")
        with self.Session() as db:
            user = db.get(UserAccountModel, key)
            if user is None:
                raise UserPortalError("用户不存在")
            user.display_name = name
            user.updated_at = beijing_now_str()
            db.commit()
            db.refresh(user)
            return user_to_dict(user)

    # ---------------------------------------------------------------- sessions
    def create_session(self, user_id: object) -> tuple[str, str, int]:
        key = _clean(user_id)
        if not key:
            raise UserPortalError("用户不存在")
        settings = self.settings()
        ttl_hours = int(settings["session_ttl_hours"])
        now = beijing_now()
        expires = now + timedelta(hours=ttl_hours)
        raw_token = secrets.token_urlsafe(32)
        csrf_token = secrets.token_urlsafe(32)
        with self.Session() as db:
            user = db.get(UserAccountModel, key)
            if user is None or str(user.status or "") != "active":
                raise UserPortalError("用户不存在或不可用")
            session = UserSessionModel(
                id=_hash_token(raw_token),
                user_id=key,
                csrf_token=csrf_token,
                created_at=now.strftime(DATETIME_FORMAT),
                expires_at=expires.strftime(DATETIME_FORMAT),
                revoked_at="",
                last_seen_at=now.strftime(DATETIME_FORMAT),
            )
            db.add(session)
            db.commit()
        return raw_token, csrf_token, ttl_hours * 3600

    def get_session(self, raw_token: object) -> dict[str, Any] | None:
        """Return ``{"user": ..., "csrf_token": ..., "expires_at": ...}`` or None."""
        token = _clean(raw_token)
        if not token:
            return None
        session_id = _hash_token(token)
        with self.Session() as db:
            session = db.get(UserSessionModel, session_id)
            if session is None or _clean(session.revoked_at):
                return None
            if not _expiry_is_future(session.expires_at):
                return None
            user = db.get(UserAccountModel, session.user_id)
            if user is None or str(user.status or "") != "active":
                return None
            now = beijing_now_str()
            previous_seen = _clean(session.last_seen_at)
            if not previous_seen or previous_seen <= (
                beijing_now() - timedelta(seconds=60)
            ).strftime(DATETIME_FORMAT):
                session.last_seen_at = now
                try:
                    db.commit()
                except Exception:
                    db.rollback()
            return {
                "user": user_to_dict(user),
                "csrf_token": str(session.csrf_token or ""),
                "expires_at": str(session.expires_at or ""),
                "session_id": session_id,
            }

    def revoke_session(self, raw_token: object) -> None:
        token = _clean(raw_token)
        if not token:
            return
        with self.Session() as db:
            session = db.get(UserSessionModel, _hash_token(token))
            if session is not None and not _clean(session.revoked_at):
                session.revoked_at = beijing_now_str()
                db.commit()

    def revoke_all_sessions(self, user_id: object) -> None:
        key = _clean(user_id)
        if not key:
            return
        from sqlalchemy import update

        with self.Session() as db:
            db.execute(
                update(UserSessionModel)
                .where(
                    UserSessionModel.user_id == key,
                    UserSessionModel.revoked_at == "",
                )
                .values(revoked_at=beijing_now_str())
            )
            db.commit()


def require_portal_user(request: Request) -> dict[str, Any]:
    """FastAPI dependency: cookie-only portal session + CSRF for mutations.

    Never accepts an Authorization bearer token; admin passwords/sessions and
    legacy user keys are deliberately not portal credentials.
    """
    raw_token = request.cookies.get(SESSION_COOKIE_NAME, "")
    if not raw_token:
        raise HTTPException(status_code=401, detail={"error": "请先登录"})
    identity = user_portal_service.get_session(raw_token)
    if identity is None:
        raise HTTPException(status_code=401, detail={"error": "登录已失效，请重新登录"})
    if request.method.upper() not in {"GET", "HEAD", "OPTIONS"}:
        provided = request.headers.get(CSRF_HEADER_NAME, "")
        expected = str(identity.get("csrf_token") or "")
        if not provided or not expected or not hmac.compare_digest(
            provided.encode("utf-8"), expected.encode("utf-8")
        ):
            raise HTTPException(
                status_code=403,
                detail={"error": "请求校验失败，请刷新页面后重试"},
            )
    return identity["user"]


user_portal_service = UserPortalService()

__all__ = [
    "CSRF_HEADER_NAME",
    "SESSION_COOKIE_NAME",
    "UserPortalError",
    "UserPortalService",
    "hash_password",
    "normalize_email",
    "normalize_portal_path",
    "paths_overlap",
    "require_portal_user",
    "user_portal_service",
    "user_to_dict",
    "verify_password",
]
