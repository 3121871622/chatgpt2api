from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import uuid
from datetime import datetime, timezone
from ipaddress import ip_address, ip_network
from threading import Lock
from time import monotonic
from typing import Literal
from services.config import config
from services.storage.base import (
    StorageBackend,
    StorageMutation,
    StorageRevisionConflictError,
)
from services.user_key_secret import seal_user_key, unseal_user_key

AuthRole = Literal["admin", "user"]
_CAS_ATTEMPTS = 4
_AUTH_SNAPSHOT_REFRESH_INTERVAL_SECONDS = 5.0
_AUTH_SNAPSHOT_MAX_STALE_SECONDS = 30.0


def normalize_allowed_ips(value: object) -> list[str]:
    """Normalize a user-entered IP/CIDR whitelist; empty means unrestricted."""
    if isinstance(value, str):
        raw: list[object] = re.split(r"[\s,，;；]+", value)
    elif isinstance(value, (list, tuple, set)):
        raw = list(value)
    else:
        return []
    out: list[str] = []
    for item in raw:
        text = str(item or "").strip()
        if not text:
            continue
        try:
            network = ip_network(text, strict=False)
        except ValueError:
            raise ValueError("IP 白名单格式无效，请填写 IP 或 CIDR，例如 1.2.3.4 或 10.0.0.0/24") from None
        normalized = (
            str(network.network_address) if network.num_addresses == 1 else str(network)
        )
        if normalized not in out:
            out.append(normalized)
        if len(out) >= 50:
            break
    return out


def client_ip_allowed(client_ip: object, allowed_ips: object) -> bool:
    if not allowed_ips:
        return True
    try:
        address = ip_address(str(client_ip or "").strip())
    except ValueError:
        return False
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        address = mapped
    entries = allowed_ips if isinstance(allowed_ips, (list, tuple, set)) else [allowed_ips]
    for item in entries:
        try:
            network = ip_network(str(item), strict=False)
        except ValueError:
            continue
        if address.version == network.version and address in network:
            return True
    return False


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _hash_key(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class AuthService:
    def __init__(self, storage: StorageBackend):
        self.storage = storage
        self._lock = Lock()
        self._snapshot_refresh_lock = Lock()
        self._items: list[dict[str, object]] = []
        self._revision: str | None = None
        self._last_used_flush_at: dict[str, datetime] = {}
        self._last_snapshot_refresh_attempt_at = 0.0
        self._last_snapshot_refresh_success_at = 0.0
        self._reload_locked(suppress_errors=True)

    @staticmethod
    def _clean(value: object) -> str:
        return str(value or "").strip()

    @staticmethod
    def _default_name(role: object) -> str:
        return "管理员密钥" if str(role or "").strip().lower() == "admin" else "普通用户"

    def _normalize_item(self, raw: object) -> dict[str, object] | None:
        if not isinstance(raw, dict):
            return None
        role = self._clean(raw.get("role")).lower()
        if role not in {"admin", "user"}:
            return None
        key_hash = self._clean(raw.get("key_hash"))
        if not key_hash:
            return None
        item_id = self._clean(raw.get("id"))
        if not item_id:
            return None
        name = self._clean(raw.get("name")) or self._default_name(role)
        created_at = self._clean(raw.get("created_at")) or _now_iso()
        last_used_at = self._clean(raw.get("last_used_at")) or None
        return {
            "id": item_id,
            "name": name,
            "role": role,
            "key_hash": key_hash,
            "key_secret": self._clean(raw.get("key_secret")),
            "owner_user_id": self._clean(raw.get("owner_user_id")),
            "enabled": bool(raw.get("enabled", True)),
            "created_at": created_at,
            "last_used_at": last_used_at,
            "image_daily_limit": self._limit_value(raw.get("image_daily_limit")),
            "image_monthly_limit": self._limit_value(raw.get("image_monthly_limit")),
            "image_daily_used": self._limit_value(raw.get("image_daily_used")),
            "image_monthly_used": self._limit_value(raw.get("image_monthly_used")),
            "image_quota_day": self._clean(raw.get("image_quota_day")),
            "image_quota_month": self._clean(raw.get("image_quota_month")),
            "model_limits": self._model_limits(raw.get("model_limits")),
            "expires_at": self._clean(raw.get("expires_at")) or None,
            "quota_cents": self._limit_value(raw.get("quota_cents")),
            "allowed_ips": self._allowed_ips(raw.get("allowed_ips")),
            "image_usage_events": self._usage_events(raw.get("image_usage_events")),
        }

    @staticmethod
    def _usage_events(value: object) -> list[dict[str, object]]:
        if not isinstance(value, list):
            return []
        events: list[dict[str, object]] = []
        for raw in value[-100:]:
            if not isinstance(raw, dict):
                continue
            events.append({
                "request_id": str(raw.get("request_id") or "")[:64],
                "action": str(raw.get("action") or "")[:16],
                "count": max(0, int(raw.get("count") or 0)),
                "model": str(raw.get("model") or "")[:80],
                "at": str(raw.get("at") or "")[:40],
            })
        return events

    @staticmethod
    def _limit_value(value: object) -> int:
        try:
            return max(0, int(value or 0))
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _model_limits(value: object) -> list[str]:
        if isinstance(value, str):
            raw = value.split(",")
        elif isinstance(value, (list, tuple, set)):
            raw = list(value)
        else:
            return []
        limits: list[str] = []
        for item in raw:
            text = str(item or "").strip()
            if text and text not in limits and len(text) <= 200:
                limits.append(text)
        return limits[:100]

    @staticmethod
    def _allowed_ips(value: object) -> list[str]:
        try:
            return normalize_allowed_ips(value)
        except ValueError:
            return []

    @staticmethod
    def _item_expired(item: dict[str, object], now: datetime) -> bool:
        raw = str(item.get("expires_at") or "").strip()
        if not raw:
            return False
        try:
            expiry = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
            return now >= expiry
        except ValueError:
            return False

    def _load_snapshot(self) -> tuple[list[dict[str, object]], str]:
        snapshot = self.storage.load_auth_keys_snapshot()
        items = snapshot.items if isinstance(snapshot.items, list) else []
        normalized = [
            normalized_item
            for item in items
            if (normalized_item := self._normalize_item(item)) is not None
        ]
        return normalized, snapshot.revision

    def _reload_locked(self, *, suppress_errors: bool = False) -> bool:
        try:
            items, revision = self._load_snapshot()
        except Exception:
            if suppress_errors:
                return False
            raise
        self._items = items
        self._revision = revision
        refreshed_at = monotonic()
        self._last_snapshot_refresh_attempt_at = refreshed_at
        self._last_snapshot_refresh_success_at = refreshed_at
        return True

    def _snapshot_is_usable(self, now: float | None = None) -> bool:
        checked_at = monotonic() if now is None else now
        return (
            self._last_snapshot_refresh_success_at > 0
            and checked_at - self._last_snapshot_refresh_success_at
            <= _AUTH_SNAPSHOT_MAX_STALE_SECONDS
        )

    def _refresh_snapshot_if_due(self) -> bool:
        now = monotonic()
        if (
            now - self._last_snapshot_refresh_attempt_at
            < _AUTH_SNAPSHOT_REFRESH_INTERVAL_SECONDS
        ):
            return self._snapshot_is_usable(now)
        if not self._snapshot_refresh_lock.acquire(blocking=False):
            return self._snapshot_is_usable(now)
        try:
            now = monotonic()
            if (
                now - self._last_snapshot_refresh_attempt_at
                < _AUTH_SNAPSHOT_REFRESH_INTERVAL_SECONDS
            ):
                return self._snapshot_is_usable(now)
            self._last_snapshot_refresh_attempt_at = now
            with self._lock:
                expected_local_revision = self._revision
            try:
                items, revision = self._load_snapshot()
            except Exception:
                return self._snapshot_is_usable()
            with self._lock:
                if self._revision != expected_local_revision:
                    return self._snapshot_is_usable()
                self._items = items
                self._revision = revision
                self._last_snapshot_refresh_success_at = monotonic()
                active_ids = {self._clean(item.get("id")) for item in items}
                self._last_used_flush_at = {
                    item_id: flushed_at
                    for item_id, flushed_at in self._last_used_flush_at.items()
                    if item_id in active_ids
                }
                return True
        finally:
            self._snapshot_refresh_lock.release()

    def _set_cached_item_locked(self, item: dict[str, object], revision: str) -> None:
        item_id = self._clean(item.get("id"))
        self._items = [
            current
            for current in self._items
            if self._clean(current.get("id")) != item_id
        ]
        self._items.append(item)
        self._revision = revision

    def _delete_cached_item_locked(self, item_id: str, revision: str) -> None:
        self._items = [
            item
            for item in self._items
            if self._clean(item.get("id")) != item_id
        ]
        self._revision = revision

    def _find_item_index_locked(
        self,
        item_id: str,
        *,
        role: AuthRole | None = None,
    ) -> int | None:
        for index, item in enumerate(self._items):
            if self._clean(item.get("id")) != item_id:
                continue
            if role is not None and item.get("role") != role:
                return None
            return index
        return None

    def _find_hash_index_locked(self, candidate_hash: str) -> int | None:
        for index, item in enumerate(self._items):
            if not bool(item.get("enabled", True)):
                continue
            stored_hash = self._clean(item.get("key_hash"))
            if stored_hash and hmac.compare_digest(stored_hash, candidate_hash):
                return index
        return None

    def _public_item(self, item: dict[str, object]) -> dict[str, object]:
        return {
            "id": item.get("id"),
            "name": item.get("name"),
            "role": item.get("role"),
            "enabled": bool(item.get("enabled", True)),
            "created_at": item.get("created_at"),
            "last_used_at": item.get("last_used_at"),
            "image_daily_limit": self._limit_value(item.get("image_daily_limit")),
            "image_monthly_limit": self._limit_value(item.get("image_monthly_limit")),
            "image_daily_used": self._limit_value(item.get("image_daily_used")),
            "image_monthly_used": self._limit_value(item.get("image_monthly_used")),
            "image_quota_day": self._clean(item.get("image_quota_day")),
            "image_quota_month": self._clean(item.get("image_quota_month")),
            "model_limits": list(item.get("model_limits") or []),
            "expires_at": item.get("expires_at"),
            "quota_cents": self._limit_value(item.get("quota_cents")),
            "allowed_ips": list(item.get("allowed_ips") or []),
            "key_available": bool(self._clean(item.get("key_secret"))),
            "owner_user_id": self._clean(item.get("owner_user_id")),
        }

    def list_keys(
        self,
        role: AuthRole | None = None,
        *,
        owner_user_id: str | None = None,
    ) -> list[dict[str, object]]:
        with self._lock:
            self._reload_locked(suppress_errors=True)
            items = [
                item
                for item in self._items
                if (role is None or item.get("role") == role)
                and (
                    owner_user_id is None
                    or self._clean(item.get("owner_user_id")) == self._clean(owner_user_id)
                )
            ]
            return [self._public_item(item) for item in items]

    def get_key_usage(self, key_id: str) -> dict[str, object] | None:
        normalized_id = self._clean(key_id)
        if not normalized_id:
            return None
        with self._lock:
            self._reload_locked(suppress_errors=True)
            index = self._find_item_index_locked(normalized_id)
            if index is None:
                return None
            item = self._items[index]
            return {
                "id": normalized_id,
                "image_daily_used": self._limit_value(item.get("image_daily_used")),
                "image_monthly_used": self._limit_value(item.get("image_monthly_used")),
                "events": self._usage_events(item.get("image_usage_events")),
            }

    def get_key_secret(
        self,
        key_id: str,
        *,
        role: AuthRole | None = None,
    ) -> str | None:
        """Return the recoverable raw key for an explicit admin reveal action.

        Legacy records only have a one-way hash. They return a clear ValueError
        so the UI can ask the operator to reset that key instead of pretending
        it is recoverable.
        """
        normalized_id = self._clean(key_id)
        if not normalized_id:
            return None
        with self._lock:
            self._reload_locked(suppress_errors=True)
            index = self._find_item_index_locked(normalized_id, role=role)
            if index is None:
                return None
            sealed = self._clean(self._items[index].get("key_secret"))
        if not sealed:
            raise ValueError("旧密钥只保存了校验指纹；请编辑并更换密钥后，才能再次查看。")
        raw_key = unseal_user_key(sealed)
        if not raw_key:
            raise ValueError("密钥密文无法解密；请编辑并更换密钥后重试。")
        return raw_key

    def _has_key_hash_locked(self, key_hash: str, *, exclude_id: str = "") -> bool:
        for item in self._items:
            item_id = self._clean(item.get("id"))
            if exclude_id and item_id == exclude_id:
                continue
            stored_hash = self._clean(item.get("key_hash"))
            if stored_hash and hmac.compare_digest(stored_hash, key_hash):
                return True
        return False

    def _build_key_hash_locked(self, raw_key: str, *, exclude_id: str = "") -> str:
        candidate = self._clean(raw_key)
        if not candidate:
            raise ValueError("请输入新的专用密钥")
        admin_key = self._clean(config.auth_key)
        if admin_key and hmac.compare_digest(candidate, admin_key):
            raise ValueError("这个密钥和管理员密钥冲突了，请换一个新的密钥")
        key_hash = _hash_key(candidate)
        if self._has_key_hash_locked(key_hash, exclude_id=exclude_id):
            raise ValueError("这个专用密钥已经存在，请换一个新的密钥")
        return key_hash

    def _has_name_locked(
        self,
        name: str,
        *,
        role: AuthRole | None = None,
        exclude_id: str = "",
        owner_scope: str | None = None,
    ) -> bool:
        candidate = self._clean(name)
        if not candidate:
            return False
        for item in self._items:
            item_id = self._clean(item.get("id"))
            if exclude_id and item_id == exclude_id:
                continue
            if role is not None and item.get("role") != role:
                continue
            if owner_scope is not None and self._clean(item.get("owner_user_id")) != owner_scope:
                continue
            if self._clean(item.get("name")) == candidate:
                return True
        return False

    def _build_default_name_locked(
        self,
        role: AuthRole,
        *,
        exclude_id: str = "",
        owner_scope: str | None = None,
    ) -> str:
        base_name = self._default_name(role)
        if not self._has_name_locked(
            base_name, role=role, exclude_id=exclude_id, owner_scope=owner_scope
        ):
            return base_name
        suffix = 2
        while True:
            candidate = f"{base_name} {suffix}"
            if not self._has_name_locked(
                candidate, role=role, exclude_id=exclude_id, owner_scope=owner_scope
            ):
                return candidate
            suffix += 1

    def _build_name_locked(
        self,
        name: str,
        *,
        role: AuthRole,
        exclude_id: str = "",
        owner_scope: str | None = None,
    ) -> str:
        candidate = self._clean(name)
        if not candidate:
            return self._build_default_name_locked(
                role, exclude_id=exclude_id, owner_scope=owner_scope
            )
        if self._has_name_locked(
            candidate, role=role, exclude_id=exclude_id, owner_scope=owner_scope
        ):
            raise ValueError("这个名称已经在使用中了，换一个更容易区分的名称吧")
        return candidate

    def create_key(
        self,
        *,
        role: AuthRole,
        name: str = "",
        image_daily_limit: int = 0,
        image_monthly_limit: int = 0,
        model_limits: object = None,
        expires_at: str | None = None,
        quota_cents: int = 0,
        allowed_ips: object = None,
        owner_user_id: str = "",
    ) -> tuple[dict[str, object], str]:
        # User portal keys are named per account: two accounts may both have a
        # "测试" key, but one account may not own two keys with that name.
        # Admin/role-only callers keep the historical global-per-role naming.
        owner_scope = self._clean(owner_user_id) if role == "user" else None
        with self._lock:
            for attempt in range(_CAS_ATTEMPTS):
                self._reload_locked()
                normalized_name = self._build_name_locked(
                    name, role=role, owner_scope=owner_scope
                )
                while True:
                    raw_key = f"sk-{secrets.token_urlsafe(24)}"
                    try:
                        key_hash = self._build_key_hash_locked(raw_key)
                        break
                    except ValueError:
                        continue
                existing_ids = {self._clean(item.get("id")) for item in self._items}
                while True:
                    item_id = uuid.uuid4().hex[:12]
                    if item_id not in existing_ids:
                        break
                item = {
                    "id": item_id,
                    "name": normalized_name,
                    "role": role,
                    "key_hash": key_hash,
                    "key_secret": seal_user_key(raw_key),
                    "owner_user_id": self._clean(owner_user_id),
                    "enabled": True,
                    "created_at": _now_iso(),
                    "last_used_at": None,
                    "image_daily_limit": self._limit_value(image_daily_limit),
                    "image_monthly_limit": self._limit_value(image_monthly_limit),
                    "image_daily_used": 0,
                    "image_monthly_used": 0,
                    "image_quota_day": "",
                    "image_quota_month": "",
                    "model_limits": self._model_limits(model_limits),
                    "expires_at": self._clean(expires_at) or None,
                    "quota_cents": self._limit_value(quota_cents),
                    "allowed_ips": normalize_allowed_ips(allowed_ips),
                }
                try:
                    result = self.storage.mutate_auth_keys(
                        StorageMutation(
                            upserts=(item,),
                            expected_revision=self._revision,
                        )
                    )
                except StorageRevisionConflictError:
                    if attempt + 1 >= _CAS_ATTEMPTS:
                        raise
                    continue
                self._set_cached_item_locked(item, result.revision)
                return self._public_item(item), raw_key
        raise RuntimeError("auth key mutation retry exhausted")

    def update_key(
        self,
        key_id: str,
        updates: dict[str, object],
        *,
        role: AuthRole | None = None,
    ) -> dict[str, object] | None:
        normalized_id = self._clean(key_id)
        if not normalized_id:
            return None
        with self._lock:
            for attempt in range(_CAS_ATTEMPTS):
                self._reload_locked()
                index = self._find_item_index_locked(normalized_id, role=role)
                if index is None:
                    return None
                next_item = dict(self._items[index])
                next_role = "admin" if str(next_item.get("role") or "").strip().lower() == "admin" else "user"
                if "name" in updates and updates.get("name") is not None:
                    owner_scope = (
                        self._clean(next_item.get("owner_user_id"))
                        if next_role == "user"
                        else None
                    )
                    next_item["name"] = self._build_name_locked(
                        str(updates.get("name") or ""),
                        role=next_role,
                        exclude_id=normalized_id,
                        owner_scope=owner_scope,
                    )
                if "enabled" in updates and updates.get("enabled") is not None:
                    next_item["enabled"] = bool(updates.get("enabled"))
                if "key" in updates and updates.get("key") is not None:
                    next_item["key_hash"] = self._build_key_hash_locked(str(updates.get("key") or ""), exclude_id=normalized_id)
                    next_item["key_secret"] = seal_user_key(str(updates.get("key") or ""))
                for field in ("image_daily_limit", "image_monthly_limit"):
                    if field in updates and updates.get(field) is not None:
                        next_item[field] = self._limit_value(updates.get(field))
                if "model_limits" in updates:
                    next_item["model_limits"] = self._model_limits(updates.get("model_limits"))
                if "expires_at" in updates:
                    next_item["expires_at"] = self._clean(updates.get("expires_at")) or None
                if "quota_cents" in updates and updates.get("quota_cents") is not None:
                    next_item["quota_cents"] = self._limit_value(updates.get("quota_cents"))
                if "allowed_ips" in updates:
                    next_item["allowed_ips"] = normalize_allowed_ips(updates.get("allowed_ips"))
                try:
                    result = self.storage.mutate_auth_keys(
                        StorageMutation(
                            upserts=(next_item,),
                            expected_revision=self._revision,
                        )
                    )
                except StorageRevisionConflictError:
                    if attempt + 1 >= _CAS_ATTEMPTS:
                        raise
                    continue
                self._set_cached_item_locked(next_item, result.revision)
                return self._public_item(next_item)
        return None

    def reserve_image_quota(
        self,
        key_id: str,
        count: int = 1,
        *,
        request_id: str = "",
        model: str = "",
    ) -> tuple[bool, str]:
        """Atomically consume image quota for a user key.

        Returns ``(allowed, reason)``. Admin keys are handled by the caller.
        """
        normalized_id = self._clean(key_id)
        amount = max(1, int(count or 1))
        if not normalized_id:
            return False, "missing key"
        now = datetime.now(timezone.utc)
        day = now.strftime("%Y-%m-%d")
        month = now.strftime("%Y-%m")
        with self._lock:
            for attempt in range(_CAS_ATTEMPTS):
                self._reload_locked()
                index = self._find_item_index_locked(normalized_id)
                if index is None:
                    return False, "key not found"
                item = dict(self._items[index])
                if not bool(item.get("enabled", True)):
                    return False, "key disabled"
                expires_at = self._clean(item.get("expires_at"))
                if expires_at:
                    try:
                        expiry = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
                        if expiry.tzinfo is None:
                            expiry = expiry.replace(tzinfo=timezone.utc)
                        if now >= expiry:
                            return False, "key expired"
                    except ValueError:
                        pass
                if self._clean(item.get("image_quota_day")) != day:
                    item["image_quota_day"] = day
                    item["image_daily_used"] = 0
                if self._clean(item.get("image_quota_month")) != month:
                    item["image_quota_month"] = month
                    item["image_monthly_used"] = 0
                daily_limit = self._limit_value(item.get("image_daily_limit"))
                monthly_limit = self._limit_value(item.get("image_monthly_limit"))
                daily_used = self._limit_value(item.get("image_daily_used"))
                monthly_used = self._limit_value(item.get("image_monthly_used"))
                if daily_limit and daily_used + amount > daily_limit:
                    return False, f"daily image limit {daily_limit}"
                if monthly_limit and monthly_used + amount > monthly_limit:
                    return False, f"monthly image limit {monthly_limit}"
                item["image_daily_used"] = daily_used + amount
                item["image_monthly_used"] = monthly_used + amount
                events = self._usage_events(item.get("image_usage_events"))
                events.append({
                    "request_id": str(request_id or "")[:64],
                    "action": "reserve",
                    "count": amount,
                    "model": str(model or "")[:80],
                    "at": now.isoformat(),
                })
                item["image_usage_events"] = events[-100:]
                try:
                    result = self.storage.mutate_auth_keys(
                        StorageMutation(
                            upserts=(item,),
                            expected_revision=self._revision,
                        )
                    )
                except StorageRevisionConflictError:
                    if attempt + 1 >= _CAS_ATTEMPTS:
                        return False, "quota update conflict"
                    continue
                self._set_cached_item_locked(item, result.revision)
                return True, ""
        return False, "quota update failed"

    def refund_image_quota(
        self,
        key_id: str,
        count: int = 1,
        *,
        request_id: str = "",
        model: str = "",
    ) -> None:
        normalized_id = self._clean(key_id)
        amount = max(1, int(count or 1))
        if not normalized_id:
            return
        now = datetime.now(timezone.utc)
        with self._lock:
            for attempt in range(_CAS_ATTEMPTS):
                self._reload_locked()
                index = self._find_item_index_locked(normalized_id)
                if index is None:
                    return
                item = dict(self._items[index])
                item["image_daily_used"] = max(
                    0, self._limit_value(item.get("image_daily_used")) - amount
                )
                item["image_monthly_used"] = max(
                    0, self._limit_value(item.get("image_monthly_used")) - amount
                )
                events = self._usage_events(item.get("image_usage_events"))
                events.append({
                    "request_id": str(request_id or "")[:64],
                    "action": "refund",
                    "count": amount,
                    "model": str(model or "")[:80],
                    "at": now.isoformat(),
                })
                item["image_usage_events"] = events[-100:]
                try:
                    result = self.storage.mutate_auth_keys(
                        StorageMutation(
                            upserts=(item,),
                            expected_revision=self._revision,
                        )
                    )
                except StorageRevisionConflictError:
                    if attempt + 1 >= _CAS_ATTEMPTS:
                        return
                    continue
                self._set_cached_item_locked(item, result.revision)
                return

    def delete_key(self, key_id: str, *, role: AuthRole | None = None) -> bool:
        normalized_id = self._clean(key_id)
        if not normalized_id:
            return False
        with self._lock:
            for attempt in range(_CAS_ATTEMPTS):
                self._reload_locked()
                if self._find_item_index_locked(normalized_id, role=role) is None:
                    return False
                try:
                    result = self.storage.mutate_auth_keys(
                        StorageMutation(
                            delete_keys=(normalized_id,),
                            expected_revision=self._revision,
                        )
                    )
                except StorageRevisionConflictError:
                    if attempt + 1 >= _CAS_ATTEMPTS:
                        raise
                    continue
                self._delete_cached_item_locked(normalized_id, result.revision)
                self._last_used_flush_at.pop(normalized_id, None)
                return result.deleted > 0
        return False

    def authenticate(self, raw_key: str) -> dict[str, object] | None:
        candidate = self._clean(raw_key)
        if not candidate:
            return None
        candidate_hash = _hash_key(candidate)
        if not self._refresh_snapshot_if_due():
            return None
        with self._lock:
            now = datetime.now(timezone.utc)
            for attempt in range(_CAS_ATTEMPTS):
                index = self._find_hash_index_locked(candidate_hash)
                if index is None:
                    return None
                next_item = dict(self._items[index])
                if self._item_expired(next_item, now):
                    return None
                next_item["last_used_at"] = now.isoformat()
                item_id = self._clean(next_item.get("id"))
                last_flush_at = self._last_used_flush_at.get(item_id)
                if last_flush_at is not None and (now - last_flush_at).total_seconds() < 60:
                    self._items[index] = next_item
                    return self._public_item(next_item)
                if self._revision is None:
                    self._items[index] = next_item
                    return self._public_item(next_item)
                try:
                    result = self.storage.mutate_auth_keys(
                        StorageMutation(
                            upserts=(next_item,),
                            expected_revision=self._revision,
                        )
                    )
                except StorageRevisionConflictError:
                    try:
                        self._reload_locked()
                    except Exception:
                        return None
                    refreshed_index = self._find_hash_index_locked(candidate_hash)
                    if refreshed_index is None:
                        return None
                    if attempt + 1 >= _CAS_ATTEMPTS:
                        validated_item = dict(self._items[refreshed_index])
                        validated_item["last_used_at"] = now.isoformat()
                        self._items[refreshed_index] = validated_item
                        return self._public_item(validated_item)
                    continue
                except Exception:
                    self._items[index] = next_item
                    return self._public_item(next_item)
                self._set_cached_item_locked(next_item, result.revision)
                self._last_used_flush_at[item_id] = now
                return self._public_item(next_item)
        return None


auth_service = AuthService(config.get_storage_backend())
