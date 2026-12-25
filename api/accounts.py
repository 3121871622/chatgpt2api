from __future__ import annotations

import asyncio
import io
import json
import re
import threading
import time
import uuid
import zipfile
from datetime import datetime
from functools import lru_cache
from typing import Any, Literal

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from contracts.auth import (
    UserKeyBatchUpdateRequest,
    UserKeyCreateRequest,
    UserKeyCreateResult,
    UserKeyDeleteResult,
    UserKeyListView,
    UserKeyUpdateRequest,
    UserKeyUpdateResult,
)
from contracts.account_test import AccountTestRequest, AccountTestResult
from services.auth_service import auth_service

from api.support import (
    require_admin,
    sanitize_cpa_pool,
    sanitize_cpa_pools,
    sanitize_sub2api_server,
    sanitize_sub2api_servers,
)
from services.account_operation_events import (
    normalize_account_operation_events,
    project_account_operation_presentation,
)
from services.account_check_queue import KIND_CHECK, KIND_REFRESH, KIND_SYNC, job_queue
from services.account_memory_service import account_memory_service
from services.account_import_job import RemoteImportJobConflictError
from services.account_credentials import (
    access_token_timestamps,
    current_credential_minute_bucket,
    project_upstream_credential_availability,
    project_upstream_credential_availability_cached,
)
from services.account_test_service import account_test_service
from services.account_service import account_service
from services.account_view import account_detail, account_row, account_status_category
from services.audit_service import audit_service
from services.config import config
from services.cpa_service import cpa_config, cpa_import_service, list_remote_files
from services.log_service import LoggedCall
from services.oauth_login_service import OAuthLoginError, oauth_login_service
from services.proxy_management_service import project_proxy_assignment, proxy_management_service
from services.sub2api_service import (
    list_remote_accounts as sub2api_list_remote_accounts,
    list_remote_groups as sub2api_list_remote_groups,
    sub2api_config,
    sub2api_import_service,
)
from utils.diagnostics import sanitize_diagnostic_text
from utils.helper import anonymize_token


_ACCOUNT_OPERATION_TASKS: set[asyncio.Task[Any]] = set()

# 大批量操作的可观测性预算：逐账号事件只保留前 N 条，其余合并为一条汇总事件；
# 进度轮询只回传有限的 ID 列表，避免万级批次每次轮询传输十几 MB。
MUTATION_EVENT_LIMIT = 200
PROGRESS_PAYLOAD_ID_LIMIT = 500
LARGE_BATCH_THRESHOLD = 200


def _schedule_account_operation(coroutine: Any) -> Any:
    task = asyncio.create_task(coroutine)
    if isinstance(task, asyncio.Task):
        _ACCOUNT_OPERATION_TASKS.add(task)
        task.add_done_callback(_ACCOUNT_OPERATION_TASKS.discard)
    return task


class AccountSelectionScope(BaseModel):
    mode: Literal["explicit", "filter", "all"] = "explicit"
    account_ids: list[str] = Field(default_factory=list)
    excluded_account_ids: list[str] = Field(default_factory=list)
    keyword: str = ""
    # 默认不扫描 access_token（JWT 级长字符串逐账号 .lower() 会把 8k 池的
    # 关键词/状态筛选拖到秒级）；需要按 Token 搜索时显式传 true。
    search_token: bool = False
    status: str = "all"
    group_id: str = "all"
    credential: str = "all"


class AccountSelectionPreviewRequest(BaseModel):
    selection: AccountSelectionScope


class AccountCreateRequest(BaseModel):
    tokens: list[str] = Field(default_factory=list)
    accounts: list[dict[str, Any]] = Field(default_factory=list)
    sync_after_import: bool | None = None
    refresh: bool | None = None
    restore: bool = False
    return_items: bool = True
    target_group_id: str | None = None


class AccountDeleteRequest(BaseModel):
    account_ids: list[str] = Field(default_factory=list)
    tokens: list[str] = Field(default_factory=list)
    selection: AccountSelectionScope | None = None


class AccountImportCleanupRequest(BaseModel):
    access_tokens: list[str] = Field(default_factory=list)
    account_ids: list[str] = Field(default_factory=list)
    remove: bool = False


class CredentialCleanupRequest(BaseModel):
    """删除「AT 已失效且 RT 不可用」的账号；默认只预检，真实删除需二次确认。

    ``scope="strict"``（默认）只处理 AT 失效且 RT **已被确认失效** 的账号；
    RT 缺失（从未拿到 refresh token）属于策略问题，只有显式 ``scope="all"``
    才会一并清理。
    """

    dry_run: bool = True
    confirm: bool = False
    scope: Literal["strict", "all"] = "strict"


class AccountOperationRequest(BaseModel):
    account_ids: list[str] = Field(default_factory=list)
    access_tokens: list[str] = Field(default_factory=list)
    selection: AccountSelectionScope | None = None


class AccountCheckRequest(BaseModel):
    selection: AccountSelectionScope | None = None
    account_ids: list[str] = Field(default_factory=list)
    access_tokens: list[str] = Field(default_factory=list)


class AccountMemoryDisableRequest(BaseModel):
    selection: AccountSelectionScope | None = None
    account_ids: list[str] = Field(default_factory=list)
    access_tokens: list[str] = Field(default_factory=list)
    action: Literal["enable", "disable", "clear"] = "disable"


class AccountExportRequest(BaseModel):
    account_ids: list[str] = Field(default_factory=list)
    access_tokens: list[str] = Field(default_factory=list)
    format: Literal["json", "zip", "txt"] = "json"
    # 显式字段集；None 保持旧行为（json=full，zip=compact，txt 仅 Token）。
    fields: Literal["full", "compact"] | None = None
    selection: AccountSelectionScope | None = None


class AccountUpdateRequest(BaseModel):
    id: str = ""
    access_token: str = ""
    refresh_token: str = ""
    type: str | None = None
    source_type: str | None = None
    quota: int | None = None
    proxy: str | None = None
    group_id: str | None = None


class AccountBatchUpdateRequest(BaseModel):
    account_ids: list[str] = Field(default_factory=list)
    access_tokens: list[str] = Field(default_factory=list)
    selection: AccountSelectionScope | None = None
    status: Literal["正常", "限流", "异常", "禁用"] | None = None
    operation: Literal["update", "enable", "disable", "reset"] | None = None


class AccountGroupBindRequest(BaseModel):
    account_ids: list[str] = Field(default_factory=list)
    access_tokens: list[str] = Field(default_factory=list)
    selection: AccountSelectionScope | None = None
    group_id: str = ""


class AccountGroupRequest(BaseModel):
    id: str = ""
    name: str = ""
    proxy: str = ""
    proxy_group_id: str = ""
    enabled: bool = True
    notes: str = ""
    create_only: bool = False


class CPAPoolCreateRequest(BaseModel):
    name: str = ""
    base_url: str = ""
    secret_key: str = ""


class CPAPoolUpdateRequest(BaseModel):
    name: str | None = None
    base_url: str | None = None
    secret_key: str | None = None


class CPAImportRequest(BaseModel):
    names: list[str] = Field(default_factory=list)
    target_group_id: str | None = None


class Sub2APIServerCreateRequest(BaseModel):
    name: str = ""
    base_url: str = ""
    email: str = ""
    password: str = ""
    api_key: str = ""
    group_id: str = ""


class Sub2APIServerUpdateRequest(BaseModel):
    name: str | None = None
    base_url: str | None = None
    email: str | None = None
    password: str | None = None
    api_key: str | None = None
    group_id: str | None = None


class Sub2APIImportGroupBinding(BaseModel):
    remote_group_id: str = ""
    name: str = ""
    account_ids: list[str] = Field(default_factory=list)


class Sub2APIImportRequest(BaseModel):
    account_ids: list[str] = Field(default_factory=list)
    group_bindings: list[Sub2APIImportGroupBinding] = Field(default_factory=list)
    create_account_groups: bool = True
    target_group_id: str | None = None


class OAuthLoginStartRequest(BaseModel):
    """起始 OAuth 桥。email_hint 可选，仅用于让 OpenAI 登录页预填邮箱。"""
    email_hint: str = ""


class OAuthLoginFinishRequest(BaseModel):
    """提交 callback。callback 既可以是完整 URL 也可以只填 code。"""
    session_id: str = ""
    callback: str = ""
    target_group_id: str | None = None


def _account_payload_token(item: dict[str, Any]) -> str:
    return str(item.get("access_token") or item.get("accessToken") or "").strip()


def _unique_tokens(tokens: list[str]) -> list[str]:
    return list(dict.fromkeys(str(token or "").strip() for token in tokens if str(token or "").strip()))


def _download_timestamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def _safe_export_name(value: str, fallback: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "-", value.strip()).strip("-._")
    return (clean or fallback)[:80]


def _clean_text(value: object) -> str:
    return str(value or "").strip()


def _slug_id(value: object) -> str:
    raw = _clean_text(value).lower()
    chars: list[str] = []
    for char in raw:
        if char.isalnum() or char in {"-", "_"}:
            chars.append(char)
        elif char.isspace():
            chars.append("-")
    return "".join(chars).strip("-_")


def _config_dict_list(key: str) -> list[dict[str, Any]]:
    raw = config.get().get(key)
    if not isinstance(raw, list):
        return []
    return [dict(item) for item in raw if isinstance(item, dict)]


def _account_group_id(value: object) -> str:
    return _slug_id(value)


def _target_account_group_id(value: str | None) -> str | None:
    if value is None:
        return None
    group_id = _account_group_id(value)
    if not group_id:
        return ""
    if not any(group.get("id") == group_id for group in _account_group_payload()["groups"]):
        raise HTTPException(status_code=400, detail={"error": "account group not found"})
    return group_id


_ACCOUNT_GROUP_CACHE: dict[str, Any] = {"at": 0.0, "payload": None}
_ACCOUNT_GROUP_CACHE_TTL_SECONDS = 2.0


def _invalidate_account_group_cache() -> None:
    _ACCOUNT_GROUP_CACHE["payload"] = None
    _ACCOUNT_GROUP_CACHE["at"] = 0.0


_CREDENTIAL_SUMMARY_CACHE_TTL_SECONDS = 5.0
# (service, (store_version, account_count, store_identity), cached_at, scan payload)
# The whole-pool scan is O(pool) (~0.7s for 8k accounts) and the account page
# polls it next to the list request.  A short TTL collapses bursts; store_version
# makes account mutations invalidate immediately instead of serving stale counts.
_CREDENTIAL_SUMMARY_CACHE: tuple[Any, tuple[int, int, int], float, dict[str, Any]] | None = None
_CREDENTIAL_SUMMARY_REFRESH_LOCK = threading.Lock()
_CREDENTIAL_SUMMARY_REFRESH_ACTIVE = False
_CREDENTIAL_SUMMARY_GENERATION = 0


def _invalidate_credential_summary_cache() -> None:
    global _CREDENTIAL_SUMMARY_CACHE, _CREDENTIAL_SUMMARY_GENERATION
    _CREDENTIAL_SUMMARY_CACHE = None
    _CREDENTIAL_SUMMARY_GENERATION += 1


def _credential_summary_store_key() -> tuple[int, int, int] | None:
    """Cache key derived from the account store; None when unsupported.

    Test doubles that only implement ``iter_account_records`` bypass the cache
    entirely, so they always observe their current records.
    """
    version_getter = getattr(account_service, "store_version", None)
    if not callable(version_getter):
        return None
    try:
        version = int(version_getter())
    except Exception:
        return None
    count_getter = getattr(account_service, "account_count", None)
    try:
        count = int(count_getter()) if callable(count_getter) else -1
    except Exception:
        count = -1
    store = getattr(account_service, "_accounts", None)
    store_identity = id(store) if store is not None else -1
    return version, count, store_identity


def _scan_credential_summary() -> dict[str, Any]:
    """Credential health matrix over the whole pool (raw scan, no cache)."""
    availability = {"usable": 0, "recoverable": 0, "unavailable": 0}
    access_counts = {"valid": 0, "expiring": 0, "invalid": 0}
    refresh_counts = {"valid": 0, "missing": 0, "invalid": 0}
    matrix: dict[str, int] = {}
    cleanup_tokens: list[str] = []
    total = 0
    minute_bucket = current_credential_minute_bucket()
    for account in account_service.iter_account_records():
        total += 1
        projection = project_upstream_credential_availability_cached(
            str(account.get("access_token") or ""),
            str(account.get("refresh_token") or ""),
            access_confirmed_invalid=(
                str(account.get("last_remote_check_result") or "").strip().lower() == "invalid"
            ),
            refresh_confirmed_invalid=bool(account.get("refresh_token_invalid_at")),
            minute_bucket=minute_bucket,
        )
        availability[projection.status] += 1
        access_counts[projection.access.status] += 1
        refresh_counts[projection.refresh_status] += 1
        key = f"at_{projection.access.status}__rt_{projection.refresh_status}"
        matrix[key] = matrix.get(key, 0) + 1
        if projection.status == "unavailable":
            token = str(account.get("access_token") or "").strip()
            if token:
                cleanup_tokens.append(token)
    return {
        "total": total,
        "availability": availability,
        "access": access_counts,
        "refresh": refresh_counts,
        "matrix": matrix,
        "cleanup_candidates": len(cleanup_tokens),
        "cleanup_tokens": cleanup_tokens,
    }


def _credential_summary_payload(
    scan: dict[str, Any],
    *,
    include_tokens: bool,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "total": scan["total"],
        "availability": dict(scan["availability"]),
        "access": dict(scan["access"]),
        "refresh": dict(scan["refresh"]),
        "matrix": dict(scan["matrix"]),
        "cleanup_candidates": scan["cleanup_candidates"],
    }
    if include_tokens:
        payload["cleanup_tokens"] = list(scan.get("cleanup_tokens") or [])
    return payload


def _refresh_credential_summary_in_background(
    service: Any,
    cache_key: tuple[int, int, int],
) -> None:
    """Single-flight stale-while-revalidate refresh of the whole-pool scan.

    Every minute bucket triggers a fresh credential projection for ~8.4k
    accounts (~100-300ms).  Returning the expired snapshot immediately and
    recomputing off the request thread keeps the summary endpoint at cache-hit
    latency even on the first call after a minute/hour boundary.  Store-version
    changes are still handled synchronously by :func:`_credential_summary`, so
    mutations never observe the old snapshot.
    """
    global _CREDENTIAL_SUMMARY_REFRESH_ACTIVE
    with _CREDENTIAL_SUMMARY_REFRESH_LOCK:
        if _CREDENTIAL_SUMMARY_REFRESH_ACTIVE:
            return
        _CREDENTIAL_SUMMARY_REFRESH_ACTIVE = True
    generation = _CREDENTIAL_SUMMARY_GENERATION

    def run() -> None:
        global _CREDENTIAL_SUMMARY_CACHE, _CREDENTIAL_SUMMARY_REFRESH_ACTIVE
        try:
            scan = _scan_credential_summary()
            try:
                current_key = _credential_summary_store_key()
            except Exception:
                current_key = None
            if (
                generation == _CREDENTIAL_SUMMARY_GENERATION
                and account_service is service
                and current_key == cache_key
            ):
                _CREDENTIAL_SUMMARY_CACHE = (
                    service,
                    cache_key,
                    time.monotonic(),
                    scan,
                )
        except Exception:
            # Keep the stale snapshot on a failed background refresh; the next
            # stale read retries.  A read must never fail because of a refresh.
            pass
        finally:
            with _CREDENTIAL_SUMMARY_REFRESH_LOCK:
                _CREDENTIAL_SUMMARY_REFRESH_ACTIVE = False

    threading.Thread(
        target=run,
        name="credential-summary-refresh",
        daemon=True,
    ).start()


def _credential_summary(*, include_tokens: bool = False) -> dict[str, Any]:
    """Credential health matrix over the whole pool.

    ``usable``      AT 未失效（还能请求；RT 失效只影响续期）
    ``recoverable`` AT 已失效但 RT 可用（下轮刷新即可恢复）
    ``unavailable`` AT 已失效且 RT 失效/缺失（彻底不可用）

    Results are cached for 5s and invalidated as soon as the account store
    version changes (import/delete/update/refresh/snapshot reload).  Callers get
    a fresh copy so mutating the response cannot corrupt the cached scan.
    After the TTL the cached snapshot is served once while a single background
    thread refreshes it (stale-while-revalidate); a store-version mismatch
    always rescans synchronously before returning.
    """
    global _CREDENTIAL_SUMMARY_CACHE
    cache_key = _credential_summary_store_key()
    now = time.monotonic()
    cached = _CREDENTIAL_SUMMARY_CACHE
    if (
        cache_key is not None
        and cached is not None
        and cached[0] is account_service
        and cached[1] == cache_key
    ):
        scan = cached[3]
        if now - cached[2] >= _CREDENTIAL_SUMMARY_CACHE_TTL_SECONDS:
            _refresh_credential_summary_in_background(account_service, cache_key)
    else:
        scan = _scan_credential_summary()
        if cache_key is not None:
            _CREDENTIAL_SUMMARY_CACHE = (account_service, cache_key, now, scan)
    return _credential_summary_payload(scan, include_tokens=include_tokens)


CREDENTIAL_CLEANUP_ID_LIMIT = 5_000
CREDENTIAL_CLEANUP_ID_PREVIEW_LIMIT = 200


def _credential_cleanup_candidate_ids(scan: dict[str, Any], scope: str) -> list[str]:
    """Candidate ids for the requested scope, in scan order and deduplicated.

    ``strict`` is the default policy: only accounts whose access token and
    present refresh token are both confirmed invalid. ``all`` additionally
    includes accounts without any refresh token ("RT missing").
    """
    ids = [
        _clean_text(item)
        for item in (scan.get("strict_cleanup_ids") or [])
        if _clean_text(item)
    ]
    if _clean_text(scope).lower() == "all":
        ids.extend(
            _clean_text(item)
            for item in (scan.get("refresh_missing_ids") or [])
            if _clean_text(item)
        )
    return list(dict.fromkeys(ids))


def _credential_cleanup_tokens(candidate_ids: list[str], scope: str) -> list[str]:
    """Resolve access tokens and re-verify every candidate against live state.

    ``scan_credential_cleanup_candidates`` provides the authoritative candidate
    ids. Right before deleting, each id is projected again: a credential that
    recovered (or no longer matches the scope) since the scan is skipped, so a
    stale preview can never delete a live account.
    """
    candidates = {_clean_text(account_id).lower() for account_id in candidate_ids}
    strict = _clean_text(scope).lower() != "all"
    tokens: list[str] = []
    for account in account_service.iter_account_records():
        account_id = _clean_text(account.get("management_id")).lower()
        if not account_id or account_id not in candidates:
            continue
        availability, refresh_status = _account_credential_bucket(account)
        if availability != "unavailable":
            continue
        if strict and refresh_status != "invalid":
            continue
        token = _clean_text(account.get("access_token"))
        if token:
            tokens.append(token)
    return _unique_tokens(tokens)


def _credential_cleanup_plan(scope: str) -> dict[str, Any]:
    scan = account_service.scan_credential_cleanup_candidates(
        limit=CREDENTIAL_CLEANUP_ID_LIMIT,
    )
    candidate_ids = _credential_cleanup_candidate_ids(scan, scope)
    return {
        "scope": scope,
        "scan": scan,
        "candidate_ids": candidate_ids,
        "tokens": _credential_cleanup_tokens(candidate_ids, scope),
    }


def _credential_cleanup_payload(plan: dict[str, Any], *, dry_run: bool) -> dict[str, Any]:
    scan = plan["scan"]
    candidate_ids = plan["candidate_ids"]
    strict_scope = _clean_text(plan["scope"]).lower() != "all"
    refresh_missing = int(scan.get("refresh_missing") or 0)
    return {
        "dry_run": dry_run,
        "scope": plan["scope"],
        "candidates": len(plan["tokens"]),
        "strict_candidates": int(scan.get("strict_cleanup") or 0),
        "refresh_missing_candidates": refresh_missing,
        "rt_missing_excluded": refresh_missing if strict_scope else 0,
        "candidate_ids": candidate_ids[:CREDENTIAL_CLEANUP_ID_PREVIEW_LIMIT],
        "candidate_ids_truncated": (
            len(candidate_ids) > CREDENTIAL_CLEANUP_ID_PREVIEW_LIMIT
            or bool(scan.get("id_list_truncated"))
        ),
    }


def _account_group_payload(groups: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    # The account page calls this on every load next to the list request.
    # Projection is in-memory but not free (config snapshot + proxy groups), so
    # cache it briefly; every group mutation invalidates the cache explicitly.
    if groups is None:
        cached = _ACCOUNT_GROUP_CACHE.get("payload")
        if cached is not None and (
            time.monotonic() - float(_ACCOUNT_GROUP_CACHE.get("at") or 0.0)
            < _ACCOUNT_GROUP_CACHE_TTL_SECONDS
        ):
            return cached
    # Counts come from the account store's incrementally maintained index;
    # scanning every account here made the account page's group call O(pool).
    counts = account_service.group_counts()
    proxy_groups = [
        group.model_dump(mode="json")
        for group in proxy_management_service.list_groups().groups
    ]
    proxy_group_names = {
        _clean_text(group.get("id")): _clean_text(group.get("name"))
        for group in proxy_groups
        if _clean_text(group.get("id"))
    }
    normalized_groups = []
    for group in groups if groups is not None else _config_dict_list("account_groups"):
        group_id = _account_group_id(group.get("id"))
        if not group_id:
            continue
        projection = project_proxy_assignment(
            group.get("proxy"),
            legacy_group_id=group.get("proxy_group_id"),
            group_names=proxy_group_names,
        )
        normalized_groups.append(
            {
                "id": group_id,
                "name": _clean_text(group.get("name")) or group_id,
                "proxy": projection.reference,
                "proxy_group_id": projection.group_id,
                "proxy_mode": projection.mode,
                "proxy_label": projection.label,
                "enabled": bool(group.get("enabled", True)),
                "notes": _clean_text(group.get("notes")),
                "account_count": counts.get(group_id, 0),
            }
        )
    payload = {
        "groups": normalized_groups,
        "proxy_groups": proxy_groups,
    }
    if groups is None:
        _ACCOUNT_GROUP_CACHE["payload"] = payload
        _ACCOUNT_GROUP_CACHE["at"] = time.monotonic()
    return payload


def _upsert_account_group(body: AccountGroupRequest) -> dict[str, Any]:
    group_id = _account_group_id(body.id or body.name)
    if not group_id:
        raise ValueError("account group id is required")

    def persist(normalized_references: list[str]) -> dict[str, Any]:
        groups = _config_dict_list("account_groups")
        exists = any(_account_group_id(group.get("id")) == group_id for group in groups)
        if body.create_only and exists:
            raise ValueError("account group already exists")
        projection = project_proxy_assignment(normalized_references[0])
        item = {
            "id": group_id,
            "name": body.name.strip() or group_id,
            "proxy": projection.reference,
            "proxy_group_id": projection.group_id,
            "enabled": body.enabled,
            "notes": body.notes.strip(),
        }
        next_groups = [
            group
            for group in groups
            if _account_group_id(group.get("id")) != group_id
        ]
        next_groups.append(item)
        updated = config.update({"account_groups": next_groups})
        _invalidate_account_group_cache()
        payload = _account_group_payload(updated.get("account_groups", []))
        projected_group = next(
            group for group in payload["groups"]
            if group["id"] == group_id
        )
        return {
            "group": projected_group,
            **payload,
        }

    return proxy_management_service.mutate_assignment_references(
        [(body.proxy, body.proxy_group_id)],
        persist,
    )


def _account_status_category(account: dict[str, Any]) -> Literal["normal", "limited", "abnormal", "disabled"]:
    return account_status_category(account)


def _account_group_names() -> dict[str, str]:
    return {
        group_id: _clean_text(group.get("name")) or group_id
        for group in _config_dict_list("account_groups")
        if (group_id := _account_group_id(group.get("id")))
    }


def _account_available(account: dict[str, Any]) -> bool:
    checker = getattr(account_service, "is_image_account_available", None)
    if callable(checker):
        return bool(checker(account))
    return _account_status_category(account) == "normal" and account.get("last_remote_check_result") != "pending"


def _account_unlimited_quota(account: dict[str, Any]) -> bool:
    checker = getattr(account_service, "is_unlimited_image_quota_account", None)
    return bool(checker(account)) if callable(checker) else False


def _account_for_api(
        account: dict[str, Any],
        group_names: dict[str, str] | None = None,
) -> dict[str, Any]:
    group_id = _clean_text(account.get("group_id"))
    return account_row(
        account,
        available=_account_available(account),
        unlimited_quota=_account_unlimited_quota(account),
        group_name=(group_names or {}).get(group_id, group_id),
    )


def _account_detail_for_api(account: dict[str, Any]) -> dict[str, Any]:
    group_id = _clean_text(account.get("group_id"))
    group_names = _account_group_names()
    return account_detail(
        account,
        available=_account_available(account),
        unlimited_quota=_account_unlimited_quota(account),
        group_name=group_names.get(group_id, group_id),
    )


def _get_account_by_id(account_id: str) -> dict[str, Any] | None:
    getter = getattr(account_service, "get_account_by_id", None)
    if callable(getter):
        return getter(account_id)
    normalized = _clean_text(account_id).lower()
    return next(
        (
            account for account in account_service.list_accounts()
            if _clean_text(account.get("management_id")).lower() == normalized
        ),
        None,
    )


def _get_account_by_token_identity(access_token: str) -> dict[str, Any] | None:
    getter = getattr(account_service, "get_account_by_token_identity", None)
    if callable(getter):
        return getter(access_token)
    return account_service.get_account(access_token)


def _accounts_for_tokens(tokens: list[str]) -> dict[str, dict[str, Any] | None]:
    """Resolve many tokens without one global account-lock acquisition per token."""
    reader = getattr(account_service, "accounts_for_tokens", None)
    if callable(reader):
        return reader(tokens)
    return {
        token: account_service.get_account(token)
        for token in _unique_tokens(tokens)
    }


def _accounts_for_token_identities(
    tokens: list[str],
) -> dict[str, dict[str, Any] | None]:
    """Batch version of ``_get_account_by_token_identity`` for import/export."""
    reader = getattr(account_service, "accounts_for_token_identities", None)
    if callable(reader):
        return reader(tokens)
    return {
        token: _get_account_by_token_identity(token)
        for token in _unique_tokens(tokens)
    }


def _accounts_by_id() -> dict[str, dict[str, Any]]:
    return {
        account_id: account
        for account in account_service.list_accounts()
        if (account_id := _clean_text(account.get("management_id")).lower())
    }


def _partition_account_ids(account_ids: list[str]) -> tuple[list[str], list[str]]:
    requested = list(dict.fromkeys(
        _clean_text(account_id).lower()
        for account_id in account_ids
        if _clean_text(account_id)
    ))
    existing_ids = set(_accounts_by_id())
    return (
        [account_id for account_id in requested if account_id in existing_ids],
        [account_id for account_id in requested if account_id not in existing_ids],
    )


def _resolve_account_targets(
        account_ids: list[str],
        legacy_tokens: list[str] | None = None,
) -> tuple[list[str], list[str], list[str]]:
    ids = list(dict.fromkeys(_clean_text(item).lower() for item in account_ids if _clean_text(item)))
    tokens: list[str] = []
    missing_ids: list[str] = []
    resolved_ids: list[str] = []
    resolver = getattr(account_service, "resolve_account_ids", None)
    if ids and callable(resolver):
        tokens, missing_ids = resolver(ids)
        missing = set(missing_ids)
        resolved_ids = [item for item in ids if item not in missing]
    elif ids:
        for account_id in ids:
            account = _get_account_by_id(account_id)
            token = _clean_text((account or {}).get("access_token"))
            if token:
                tokens.append(token)
                resolved_ids.append(account_id)
            else:
                missing_ids.append(account_id)

    legacy_token_list = _unique_tokens(legacy_tokens or [])
    legacy_accounts = _accounts_for_tokens(legacy_token_list) if legacy_token_list else {}
    for token in legacy_token_list:
        account = legacy_accounts.get(token)
        if account is None:
            continue
        tokens.append(_clean_text(account.get("access_token")) or token)
        account_id = _clean_text(account.get("management_id"))
        if account_id:
            resolved_ids.append(account_id)
    return _unique_tokens(tokens), list(dict.fromkeys(resolved_ids)), missing_ids


def _account_not_found_errors(account_ids: list[str]) -> list[dict[str, str]]:
    return [
        {"id": account_id, "code": "account_not_found", "message": "account not found"}
        for account_id in dict.fromkeys(
            _clean_text(item) for item in account_ids if _clean_text(item)
        )
    ]


def _account_targets(
        account_ids: list[str],
        legacy_tokens: list[str] | None = None,
) -> tuple[list[tuple[str, str]], list[str]]:
    tokens, _resolved_ids, missing_ids = _resolve_account_targets(account_ids, legacy_tokens)
    accounts = _accounts_for_tokens(tokens)
    targets: list[tuple[str, str]] = []
    seen_ids: set[str] = set()
    for token in tokens:
        account = accounts.get(token)
        account_id = _clean_text((account or {}).get("management_id"))
        current_token = _clean_text((account or {}).get("access_token")) or token
        if not account_id or account_id in seen_ids:
            continue
        seen_ids.add(account_id)
        targets.append((current_token, account_id))
    return targets, missing_ids


def _refresh_error_id_map(targets: list[tuple[str, str]]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for token, account_id in targets:
        if not token or not account_id:
            continue
        mapping[token] = account_id
        mapping[anonymize_token(token)] = account_id
    return mapping


def _refresh_error_context() -> tuple[dict[str, str], list[str], list[str]]:
    targets: list[tuple[str, str]] = []
    sensitive_values: list[str] = []
    proxy_values: list[str] = []
    for account in account_service.list_accounts():
        token = _clean_text(account.get("access_token"))
        account_id = _clean_text(account.get("management_id"))
        if token and account_id:
            targets.append((token, account_id))
        for key in ("access_token", "refresh_token", "id_token"):
            value = _clean_text(account.get(key))
            if value:
                sensitive_values.append(value)
        proxy = _clean_text(account.get("proxy"))
        if proxy:
            proxy_values.append(proxy)
    return (
        _refresh_error_id_map(targets),
        _unique_tokens(sensitive_values),
        _unique_tokens(proxy_values),
    )


def _selected_refresh_context(
    targets: list[tuple[str, str]],
) -> tuple[list[str], list[str], dict[str, str], list[str], list[str]]:
    access_tokens = [token for token, _account_id in targets]
    target_ids = [account_id for _token, account_id in targets]
    id_by_token_hint = _refresh_error_id_map(targets)
    sensitive_values = list(access_tokens)
    proxy_values: list[str] = []
    # One snapshot instead of get_account() per target: the account page may
    # select the whole 8k pool, and each get_account() acquires the global lock.
    accounts = _accounts_for_tokens(access_tokens)
    for token, _account_id in targets:
        account = accounts.get(token) or {}
        for key in ("refresh_token", "id_token"):
            value = _clean_text(account.get(key))
            if value:
                sensitive_values.append(value)
        proxy = _clean_text(account.get("proxy"))
        if proxy:
            proxy_values.append(proxy)
    return access_tokens, target_ids, id_by_token_hint, sensitive_values, proxy_values


def _progress_error_context(
    result: dict[str, Any],
) -> tuple[dict[str, str], list[str], list[str]]:
    """Scoped redaction context for one operation's errors.

    Scanning the whole pool here was O(pool) per progress poll; the errors
    already carry their own token hints, so the projection only needs those.
    """
    id_by_token_hint: dict[str, str] = {}
    for error in result.get("errors") or []:
        if not isinstance(error, dict):
            continue
        token_hint = _clean_text(error.get("token"))
        account_id = _clean_text(error.get("id") or error.get("account_id"))
        if token_hint:
            id_by_token_hint[token_hint] = account_id
    return id_by_token_hint, [], []


def _sanitize_refresh_errors(
        errors: object,
        *,
        id_by_token_hint: dict[str, str] | None = None,
        sensitive_values: list[str] | None = None,
        proxy_values: list[str] | None = None,
) -> list[dict[str, Any]]:
    if not isinstance(errors, list):
        return []
    result: list[dict[str, Any]] = []
    id_by_token_hint = id_by_token_hint or {}
    sensitive_values = [value for value in (sensitive_values or []) if value]
    proxy_values = [value for value in (proxy_values or []) if value]
    diagnostic_keys = (
        "failure_code",
        "failure_scope",
        "failure_capability",
        "failure_retryable",
        "failure_account_failure",
        "failure_retry_after",
        "status_code",
        "error_type",
    )
    for error in errors:
        if isinstance(error, dict):
            token_hint = _clean_text(error.get("token"))
            message = _clean_text(error.get("error") or error.get("message")) or "account refresh failed"
            code = _clean_text(error.get("code") or error.get("failure_code")) or "account_refresh_failed"
            item: dict[str, Any] = {
                "id": _clean_text(error.get("id")) or id_by_token_hint.get(token_hint, ""),
                "code": code,
                "message": message,
            }
            for key in diagnostic_keys:
                if key in error and error.get(key) is not None:
                    item[key] = error.get(key)
        else:
            item = {
                "id": "",
                "code": "account_refresh_failed",
                "message": _clean_text(error) or "account refresh failed",
            }
        item["message"] = sanitize_diagnostic_text(
            item["message"],
            sensitive_values=sensitive_values,
            proxy_values=proxy_values,
            limit=2000,
        )
        for key in diagnostic_keys:
            value = item.get(key)
            if isinstance(value, str):
                item[key] = sanitize_diagnostic_text(
                    value,
                    sensitive_values=sensitive_values,
                    proxy_values=proxy_values,
                    limit=500,
                )
        result.append(item)
    return result


def _project_accounts(account_ids: list[str]) -> list[dict[str, Any]]:
    requested_ids = list(dict.fromkeys(
        _clean_text(account_id).lower()
        for account_id in account_ids
        if _clean_text(account_id)
    ))
    if not requested_ids:
        return []
    accounts_by_id = _accounts_by_id()
    group_names = _account_group_names()
    return [
        _account_for_api(accounts_by_id[account_id], group_names)
        for account_id in requested_ids
        if account_id in accounts_by_id
    ]


def _account_operation_labels(
    targets: list[tuple[str, str]],
) -> dict[str, str]:
    labels: dict[str, str] = {}
    # Large batches only publish a bounded number of events, so resolving a
    # label for every account is wasted work (and a lock per account).
    limited_targets = targets[:MUTATION_EVENT_LIMIT]
    accounts = _accounts_for_tokens([token for token, _account_id in limited_targets])
    for token, account_id in limited_targets:
        normalized_id = _clean_text(account_id)
        if not normalized_id:
            continue
        account = accounts.get(token) or {}
        labels[normalized_id] = _clean_text(account.get("email")) or normalized_id
    return labels


def _account_status_operation(
    status: str | None,
    operation: str | None,
) -> tuple[str, str, str]:
    requested = _clean_text(operation).lower()
    expected_status = {
        "enable": "正常",
        "disable": "禁用",
        "reset": "正常",
    }
    if requested in expected_status and status != expected_status[requested]:
        raise HTTPException(
            status_code=400,
            detail={"error": f"operation {requested} requires status {expected_status[requested]}"},
        )
    resolved = requested or "update"
    return {
        "enable": ("enable_account", "账号已启用", "账号启用失败"),
        "disable": ("disable_account", "账号已禁用", "账号禁用失败"),
        "reset": ("reset_account", "账号状态已重置", "账号状态重置失败"),
        "update": ("update_account", "账号已更新", "账号更新失败"),
    }[resolved]


def _account_mutation_events(
    *,
    action: str,
    success_ids: list[str] | None = None,
    removed_ids: list[str] | None = None,
    errors: list[dict[str, Any]] | None = None,
    labels: dict[str, str] | None = None,
    success_message: str,
    removed_message: str = "",
) -> list[dict[str, Any]]:
    labels = labels or {}
    normalized_errors = [
        item for item in (errors or []) if isinstance(item, dict)
    ]
    error_ids = {
        _clean_text(item.get("id"))
        for item in normalized_errors
        if _clean_text(item.get("id"))
    }
    raw_events: list[dict[str, Any]] = []
    sequence = 0
    success_ids = list(dict.fromkeys(success_ids or []))
    removed_ids = list(dict.fromkeys(removed_ids or []))
    truncated = max(0, len(success_ids) + len(removed_ids) - MUTATION_EVENT_LIMIT)
    for account_id in success_ids[:MUTATION_EVENT_LIMIT]:
        normalized_id = _clean_text(account_id)
        if not normalized_id or normalized_id in error_ids:
            continue
        sequence += 1
        raw_events.append({
            "sequence": sequence,
            "account_id": normalized_id,
            "account_label": labels.get(normalized_id, normalized_id),
            "action": action,
            "status": "success",
            "message": success_message,
        })
    for account_id in removed_ids[:MUTATION_EVENT_LIMIT]:
        normalized_id = _clean_text(account_id)
        if not normalized_id or normalized_id in error_ids:
            continue
        sequence += 1
        raw_events.append({
            "sequence": sequence,
            "account_id": normalized_id,
            "account_label": labels.get(normalized_id, normalized_id),
            "action": action,
            "status": "success" if action == "delete_account" else "failed",
            "message": removed_message or success_message,
        })
    for raw_error in normalized_errors:
        account_id = _clean_text(raw_error.get("id"))
        error_code = _clean_text(raw_error.get("code") or raw_error.get("failure_code"))
        error_message = _clean_text(raw_error.get("message") or raw_error.get("error"))
        if error_code and error_message:
            event_message = f"{error_code} · {error_message}"
        else:
            event_message = error_message or error_code or "account operation failed"
        sequence += 1
        raw_events.append({
            "sequence": sequence,
            "account_id": account_id,
            "account_label": labels.get(account_id, account_id),
            "action": action,
            "status": "failed",
            "message": event_message,
        })
    if truncated:
        sequence += 1
        raw_events.append({
            "sequence": sequence,
            "account_id": "",
            "account_label": "",
            "action": action,
            "status": "info",
            "message": f"其余 {truncated} 个账号已处理（事件仅展示前 {MUTATION_EVENT_LIMIT} 条）",
        })
    return normalize_account_operation_events(raw_events)


def _account_mutation_payload(
        *,
        updated_ids: list[str] | None = None,
        removed_ids: list[str] | None = None,
        errors: list[dict[str, Any]] | None = None,
        events: list[dict[str, Any]] | None = None,
        include_items: bool = True,
        **counts: Any,
) -> dict[str, Any]:
    updated = list(dict.fromkeys(_clean_text(item) for item in (updated_ids or []) if _clean_text(item)))
    removed = list(dict.fromkeys(_clean_text(item) for item in (removed_ids or []) if _clean_text(item)))
    removed_set = set(removed)
    updated = [account_id for account_id in updated if account_id not in removed_set]
    if "updated" in counts:
        counts["updated"] = len(updated)
    if "removed" in counts:
        counts["removed"] = len(removed)
    payload = {
        **counts,
        "updated_ids": updated,
        "removed_ids": removed,
        "errors": list(errors or []),
        "events": normalize_account_operation_events(events or []),
        "items": _project_accounts(updated) if include_items else [],
    }
    return payload


def _account_mutation_response(**mutation: Any) -> dict[str, Any]:
    payload = _account_mutation_payload(**mutation)
    total = len({
        *payload["updated_ids"],
        *payload["removed_ids"],
        *(
            _clean_text(item.get("id"))
            for item in payload["errors"]
            if isinstance(item, dict) and _clean_text(item.get("id"))
        ),
    })
    payload.update(project_account_operation_presentation({
        "total": total,
        "processed": total,
        "done": True,
        "events": payload["events"],
        "result": payload,
    }))
    return payload


def _init_account_mutation_progress(
    progress_id: str,
    *,
    total: int,
    missing_ids: list[str],
    action: str,
) -> None:
    account_service.init_refresh_progress(progress_id, total)
    for missing_id in missing_ids:
        account_service.update_refresh_progress(
            progress_id,
            missing_id,
            account_id=missing_id,
            account_label=missing_id,
            action=action,
            event_status="failed",
            event_message="account_not_found · 账号不存在",
        )


def _publish_account_mutation_stage(
    progress_id: str,
    stage: str,
    total: int,
) -> None:
    count = max(0, int(total or 0))
    labels = {
        "prepare_accounts": f"\u6b63\u5728\u51c6\u5907 {count} \u4e2a\u8d26\u53f7",
        "save_accounts": f"\u6b63\u5728\u4fdd\u5b58 {count} \u4e2a\u8d26\u53f7",
        "publish_results": "\u8d26\u53f7\u53d8\u66f4\u5df2\u4fdd\u5b58\uff0c\u6b63\u5728\u6574\u7406\u7ed3\u679c",
    }
    account_service.update_refresh_progress_stage(
        progress_id,
        stage,
        labels.get(stage, "\u6b63\u5728\u5904\u7406\u8d26\u53f7"),
    )


def _publish_account_mutation_progress(
    progress_id: str,
    *,
    targets: list[tuple[str, str]],
    labels: dict[str, str],
    events: list[dict[str, Any]],
    status: str = "",
) -> None:
    """Publish mutation progress.

    Small batches keep per-account events.  Large batches publish the (already
    capped) sample events once and then advance the counters in a single lock,
    because one locked event append per account blocks the event loop and
    stalls every other request.
    """
    if len(targets) > LARGE_BATCH_THRESHOLD:
        published = 0
        for event in events[:MUTATION_EVENT_LIMIT]:
            account_id = _clean_text(event.get("account_id"))
            if not account_id:
                continue
            event_status = _clean_text(event.get("status")) or "info"
            account_service.update_refresh_progress(
                progress_id,
                "",
                {
                    "management_id": account_id,
                    "email": labels.get(account_id, account_id),
                    "status": status or ("异常" if event_status == "failed" else "正常"),
                    "quota": 0,
                },
                account_id=account_id,
                account_label=labels.get(account_id, account_id),
                action=_clean_text(event.get("action")),
                event_status=event_status,
                event_message=_clean_text(event.get("message")),
            )
            published += 1
        account_service.advance_refresh_progress(
            progress_id,
            max(0, len(targets) - published),
            status=status,
        )
        return

    events_by_id = {
        _clean_text(event.get("account_id")): event
        for event in events
        if isinstance(event, dict) and _clean_text(event.get("account_id"))
    }
    account_snapshots = _accounts_for_tokens([token for token, _account_id in targets])
    for token, account_id in targets:
        event = events_by_id.get(account_id, {})
        event_status = _clean_text(event.get("status")) or "info"
        account = account_snapshots.get(token) or {
            "management_id": account_id,
            "email": labels.get(account_id, account_id),
            "status": "异常" if event_status == "failed" else "正常",
            "quota": 0,
        }
        account_service.update_refresh_progress(
            progress_id,
            token,
            account,
            account_id=account_id,
            account_label=labels.get(account_id, account_id),
            action=_clean_text(event.get("action")),
            event_status=event_status,
            event_message=_clean_text(event.get("message")),
        )


def _account_operation_progress_for_api(
    progress: dict[str, Any],
    *,
    legacy_sync_alias: bool = False,
) -> dict[str, Any]:
    payload = {
        key: progress.get(key)
        for key in (
            "total",
            "processed",
            "done",
            "stage",
            "stage_label",
            "status_counts",
            "total_quota",
            "job_id",
        )
        if key in progress
    }
    payload["events"] = normalize_account_operation_events(progress.get("events"))
    payload["error"] = "账号操作失败" if progress.get("error") else None
    result = progress.get("result")
    if not isinstance(result, dict):
        payload["result"] = None
        payload.update(project_account_operation_presentation(payload))
        return payload
    id_by_token_hint, sensitive_values, proxy_values = _progress_error_context(result)
    updated_ids = [
        _clean_text(item) for item in result.get("updated_ids", []) if _clean_text(item)
    ]
    removed_ids = [
        _clean_text(item) for item in result.get("removed_ids", []) if _clean_text(item)
    ]
    # Polling a 10k-account operation used to return every id and project every
    # account row (16 MB per poll).  The UI only needs counts + a bounded sample.
    updated_total = len(updated_ids)
    removed_total = len(removed_ids)
    updated_ids = updated_ids[:PROGRESS_PAYLOAD_ID_LIMIT]
    removed_ids = removed_ids[:PROGRESS_PAYLOAD_ID_LIMIT]
    result_counts: dict[str, int] = {
        "skipped": max(0, int(result.get("skipped") or 0)),
    }
    if "synced" in result:
        synced = max(0, int(result.get("synced") or 0))
        if legacy_sync_alias:
            result_counts["refreshed"] = synced
        else:
            result_counts["synced"] = synced
    elif "refreshed" in result:
        result_counts["refreshed"] = max(0, int(result.get("refreshed") or 0))
    for key in ("updated", "removed", "added", "disabled", "enabled", "cleared", "failed"):
        if key in result:
            result_counts[key] = max(0, int(result.get(key) or 0))
    payload["result"] = _account_mutation_payload(
        **result_counts,
        updated_ids=updated_ids,
        removed_ids=removed_ids,
        errors=_sanitize_refresh_errors(
            result.get("errors"),
            id_by_token_hint=id_by_token_hint,
            sensitive_values=sensitive_values,
            proxy_values=proxy_values,
        ),
        events=normalize_account_operation_events(result.get("events"))[:MUTATION_EVENT_LIMIT],
        include_items=False,
    )
    # Full counts stay available even when the id sample is truncated.
    payload["result"]["updated_total"] = updated_total
    payload["result"]["removed_total"] = removed_total
    payload["result"]["ids_truncated"] = (
        updated_total > len(updated_ids) or removed_total > len(removed_ids)
    )
    payload.update(project_account_operation_presentation(
        payload,
        legacy_sync_alias=legacy_sync_alias,
    ))
    return payload


def _status_matches_filter(account: dict[str, Any], status_filter: str) -> bool:
    status_filter = status_filter.strip().lower()
    if not status_filter or status_filter == "all":
        return True
    if status_filter in {"normal", "limited", "abnormal", "disabled"}:
        return _account_status_category(account) == status_filter
    status = _clean_text(account.get("status"))
    status_map = {
        "normal": "\u6b63\u5e38",
        "limited": "\u9650\u6d41",
        "abnormal": "\u5f02\u5e38",
        "disabled": "\u7981\u7528",
    }
    expected = status_map.get(status_filter)
    return status == expected if expected else status.lower() == status_filter


_KEYWORD_HAYSTACK_FIELDS: tuple[str, ...] = (
    "email",
    "management_id",
    "display_name",
    "user_id",
    "account_id",
    "type",
    "plan_type",
    "source_type",
    "status",
    "proxy",
    "group_id",
)
_KEYWORD_HAYSTACK_SEPARATOR = "\x1f"


@lru_cache(maxsize=16384)
def _cached_keyword_haystack(values: tuple[Any, ...]) -> str:
    """Lower-cased search haystack for one account, cached by field values.

    List/search filters scan the whole pool; rebuilding ``str(value).strip().lower()``
    for eleven fields per account on every request made ``status=normal`` /
    keyword queries take ~0.3s on an 8k pool even though the fields rarely
    change.  The tuple only holds references to existing field values, so an
    updated account simply produces a new cache key and the LRU drops the old
    haystack.
    """
    return _KEYWORD_HAYSTACK_SEPARATOR.join(
        str(value or "").strip().lower() for value in values
    )


def _keyword_haystack(
    account: dict[str, Any],
    *,
    search_token: bool = False,
) -> str:
    values = tuple(account.get(name) for name in _KEYWORD_HAYSTACK_FIELDS)
    if search_token:
        # JWT-sized tokens change rarely enough to be cached separately, but
        # their scan is opt-in; keep the simple direct path for it.
        values = (*values, account.get("access_token"))
        return _KEYWORD_HAYSTACK_SEPARATOR.join(
            str(value or "").strip().lower() for value in values
        )
    try:
        return _cached_keyword_haystack(values)
    except TypeError:
        # Defensive: an unexpected unhashable field value must not break search.
        return _KEYWORD_HAYSTACK_SEPARATOR.join(
            str(value or "").strip().lower() for value in values
        )


def _account_matches_keyword(
    account: dict[str, Any],
    keyword: str,
    *,
    search_token: bool = False,
) -> bool:
    """Keyword match for the account list / selection filter.

    Short identity and metadata fields come first.  ``access_token`` is only
    scanned when the caller explicitly asks for ``search_token=true``: JWT-sized
    tokens need a full ``.lower()`` per account, which made keyword/status
    listing tail latency seconds on an 8k pool.
    """
    needle = keyword.strip().lower()
    if not needle:
        return True
    return needle in _keyword_haystack(account, search_token=search_token)


def _account_matches_group(account: dict[str, Any], group_id: str) -> bool:
    group_id = group_id.strip()
    if not group_id or group_id == "all":
        return True
    current = _clean_text(account.get("group_id"))
    if group_id == "__ungrouped__":
        return not current
    return current == group_id


@lru_cache(maxsize=16384)
def _cached_credential_status(
    access_token: str,
    refresh_token: str,
    access_confirmed_invalid: bool,
    refresh_confirmed_invalid: bool,
    minute_bucket: int,
) -> tuple[str, str, str]:
    """(availability, refresh_status, access_status) for one credential pair.

    Access-token status depends on the current time (valid/expiring/invalid),
    so the minute bucket is part of the key: a value is reused for at most one
    minute and then recomputed, matching the 24h expiry skew semantics closely
    without decoding/projecting every token on every list filter.
    """
    projection = project_upstream_credential_availability(
        access_token,
        refresh_token,
        access_confirmed_invalid=access_confirmed_invalid,
        refresh_confirmed_invalid=refresh_confirmed_invalid,
        now_seconds=minute_bucket * 60,
    )
    return projection.status, projection.refresh_status, projection.access.status


def _credential_status_snapshot(account: dict[str, Any]) -> tuple[str, str, str]:
    return _cached_credential_status(
        str(account.get("access_token") or ""),
        str(account.get("refresh_token") or ""),
        str(account.get("last_remote_check_result") or "").strip().lower() == "invalid",
        bool(account.get("refresh_token_invalid_at")),
        int(time.time()) // 60,
    )


def _account_credential_bucket(account: dict[str, Any]) -> tuple[str, str]:
    """(availability, refresh_status) for filtering by credential health."""
    availability, refresh_status, _access_status = _credential_status_snapshot(account)
    return availability, refresh_status


def _account_credential_projection(account: dict[str, Any]) -> Any:
    return project_upstream_credential_availability(
        str(account.get("access_token") or ""),
        str(account.get("refresh_token") or ""),
        access_confirmed_invalid=(
            str(account.get("last_remote_check_result") or "").strip().lower() == "invalid"
        ),
        refresh_confirmed_invalid=bool(account.get("refresh_token_invalid_at")),
    )


def _credential_matches_filter(account: dict[str, Any], credential: str) -> bool:
    normalized = str(credential or "").strip().lower()
    if normalized in {"", "all"}:
        return True
    availability, refresh_status, access_status = _credential_status_snapshot(account)
    if normalized in {"usable", "recoverable", "unavailable"}:
        return availability == normalized
    if normalized == "at_expiring":
        # Same definition as credential-summary's access.expiring bucket.
        return access_status == "expiring"
    if normalized == "rt_missing":
        return refresh_status == "missing"
    if normalized == "rt_invalid":
        return refresh_status == "invalid"
    if normalized == "at_valid_rt_invalid":
        return availability == "usable" and refresh_status == "invalid"
    if normalized == "at_valid_rt_missing":
        return availability == "usable" and refresh_status == "missing"
    return True


def _account_matches_filters(
        account: dict[str, Any],
        *,
        keyword: str,
        status: str,
        group_id: str,
        credential: str = "all",
        search_token: bool = False,
) -> bool:
    return (
        _account_matches_keyword(account, keyword, search_token=search_token)
        and _status_matches_filter(account, status)
        and _account_matches_group(account, group_id)
        and _credential_matches_filter(account, credential)
    )


def _filtered_accounts(
        accounts: list[dict[str, Any]],
        *,
        keyword: str,
        status: str,
        group_id: str,
        credential: str = "all",
        search_token: bool = False,
) -> list[dict[str, Any]]:
    return [
        account
        for account in accounts
        if _account_matches_filters(
            account,
            keyword=keyword,
            status=status,
            group_id=group_id,
            credential=credential,
            search_token=search_token,
        )
    ]


def _account_selection_members(
        selection: AccountSelectionScope,
) -> list[tuple[str, str]]:
    # Live records instead of list_accounts(): the latter copies every account
    # dict, which costs seconds on a 7k+ pool and is pure waste here.
    accounts = account_service.iter_account_records()
    if selection.mode == "filter":
        accounts = _filtered_accounts(
            accounts,
            keyword=selection.keyword,
            status=selection.status,
            group_id=selection.group_id,
            credential=selection.credential,
            search_token=selection.search_token,
        )

    members: list[tuple[str, str]] = []
    seen_ids: set[str] = set()
    for account in accounts:
        account_id = _clean_text(account.get("management_id")).lower()
        access_token = _clean_text(account.get("access_token"))
        if not account_id or not access_token or account_id in seen_ids:
            continue
        seen_ids.add(account_id)
        members.append((access_token, account_id))
    return members


def _account_selection_targets(
        selection: AccountSelectionScope | None,
        account_ids: list[str] | None = None,
        legacy_tokens: list[str] | None = None,
        *,
        default_all: bool = False,
) -> tuple[list[tuple[str, str]], list[str]]:
    legacy_ids = list(account_ids or [])
    legacy_tokens = list(legacy_tokens or [])
    mode = selection.mode if selection is not None else ("all" if default_all and not legacy_ids and not legacy_tokens else "explicit")

    if mode == "explicit":
        selected_ids = [*(selection.account_ids if selection is not None else []), *legacy_ids]
        return _account_targets(selected_ids, legacy_tokens)

    excluded_ids = {
        _clean_text(account_id).lower()
        for account_id in (selection.excluded_account_ids if selection is not None else [])
        if _clean_text(account_id)
    }
    scope = selection or AccountSelectionScope(mode="all")
    targets = [
        (access_token, account_id)
        for access_token, account_id in _account_selection_members(scope)
        if account_id not in excluded_ids
    ]
    return targets, []


def _audit_actor(identity: dict[str, Any] | None) -> str:
    """Human-readable operator label for audit entries (never a token/key)."""
    item = identity or {}
    account_id = _clean_text(item.get("id"))
    name = _clean_text(item.get("name"))
    # Keep the historical audit label for the bootstrap admin key ("admin"),
    # which is also what every existing account.* entry records.
    if account_id == "admin":
        return "admin"
    if name and account_id and name != account_id:
        return f"{name} ({account_id})"[:80]
    return (name or account_id or "admin")[:80]


def _selection_audit_detail(
    selection: AccountSelectionScope | None,
    *,
    account_ids: list[str] | None = None,
    access_tokens: list[str] | None = None,
    targets_count: int = 0,
    missing_count: int = 0,
    default_all: bool = False,
) -> dict[str, Any]:
    """Auditable selection summary: scope + counts, never keyword/token text.

    Operators can paste a token into the keyword box, so the audit log records
    only whether a keyword was present, not its value.
    """
    legacy_ids = list(account_ids or [])
    legacy_tokens = list(access_tokens or [])
    if selection is None:
        mode = "all" if default_all and not legacy_ids and not legacy_tokens else "explicit"
    else:
        mode = selection.mode
    detail: dict[str, Any] = {
        "mode": mode,
        "targets": max(0, int(targets_count)),
        "missing": max(0, int(missing_count)),
    }
    if mode == "explicit":
        selected_ids = list(selection.account_ids) if selection is not None else []
        detail["requested"] = len(selected_ids) + len(legacy_ids) + len(legacy_tokens)
    else:
        detail["requested"] = detail["targets"] + detail["missing"]
        excluded = list(selection.excluded_account_ids) if selection is not None else []
        if excluded:
            detail["excluded"] = len(excluded)
    if selection is not None and mode == "filter":
        detail["filter_status"] = selection.status
        detail["filter_group_id"] = selection.group_id
        detail["filter_credential"] = selection.credential
        detail["filter_search_token"] = bool(selection.search_token)
        detail["keyword_present"] = bool(_clean_text(selection.keyword))
    return detail


def _account_selection_preview(selection: AccountSelectionScope) -> dict[str, Any]:
    if selection.mode == "explicit":
        targets, missing_ids = _account_selection_targets(selection)
        return {
            "matching_count": len(targets),
            "selected_count": len(targets),
            "excluded_account_ids": [],
            "errors": _account_not_found_errors(missing_ids),
        }

    excluded_ids = {
        _clean_text(account_id).lower()
        for account_id in selection.excluded_account_ids
        if _clean_text(account_id)
    }
    matching_ids = [account_id for _access_token, account_id in _account_selection_members(selection)]
    matching_set = set(matching_ids)
    valid_excluded_ids = [
        account_id for account_id in selection.excluded_account_ids
        if _clean_text(account_id).lower() in matching_set
    ]
    valid_excluded_ids = list(dict.fromkeys(
        _clean_text(account_id).lower()
        for account_id in valid_excluded_ids
        if _clean_text(account_id).lower() in excluded_ids
    ))
    return {
        "matching_count": len(matching_ids),
        "selected_count": max(0, len(matching_ids) - len(valid_excluded_ids)),
        "excluded_account_ids": valid_excluded_ids,
        "errors": [],
    }


ACCOUNT_PAGE_SIZE_MAX = 10_000

ACCOUNT_SORT_DEFAULT = "default"
ACCOUNT_SORT_KEYS = (
    "default",
    "quota_asc",
    "quota_desc",
    "last_used_desc",
    "last_used_asc",
    "failures_desc",
    "created_desc",
    "created_asc",
    "expires_asc",
)


def _resolve_account_sort(value: object) -> str:
    key = _clean_text(value).lower()
    return key if key in ACCOUNT_SORT_KEYS else ACCOUNT_SORT_DEFAULT


def _epoch_sort_value(value: object) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    text = _clean_text(value)
    if not text:
        return 0
    try:
        return int(float(text))
    except ValueError:
        pass
    try:
        return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return 0


def _access_token_expiry_sort_value(account: dict[str, Any]) -> int | None:
    try:
        _issued, expires = access_token_timestamps(str(account.get("access_token") or ""))
    except Exception:
        return None
    return int(expires) if expires is not None else None


def _account_sort_key(account: dict[str, Any], sort_key: str) -> tuple[Any, ...]:
    """Sort key over raw account records (before API-row projection).

    Unknown/unlimited quotas and missing expiry timestamps sort last instead of
    masquerading as a low value, so operators looking for low-quota or expiring
    accounts do not page past unclassified rows.
    """
    if sort_key == "quota_asc":
        if _account_unlimited_quota(account):
            return (2, 0, 0)
        if bool(account.get("image_quota_unknown")):
            return (1, 0, 0)
        return (0, max(0, int(account.get("quota") or 0)), 0)
    if sort_key == "quota_desc":
        if _account_unlimited_quota(account):
            return (0, 0, 0)
        if bool(account.get("image_quota_unknown")):
            return (2, 0, 0)
        return (1, -max(0, int(account.get("quota") or 0)), 0)
    if sort_key in {"last_used_desc", "last_used_asc"}:
        ts = _epoch_sort_value(account.get("last_used_at"))
        return (-ts if sort_key.endswith("desc") else ts,)
    if sort_key == "failures_desc":
        return (
            -max(0, int(account.get("fail") or 0)),
            -_epoch_sort_value(account.get("last_used_at")),
        )
    if sort_key in {"created_desc", "created_asc"}:
        ts = _epoch_sort_value(account.get("created_at"))
        return (-ts if sort_key.endswith("desc") else ts,)
    if sort_key == "expires_asc":
        expires = _access_token_expiry_sort_value(account)
        return (1, 0) if expires is None else (0, expires)
    return (0,)


def _accounts_page(
        *,
        page: int,
        page_size: int,
        keyword: str,
        status: str,
        group_id: str,
        credential: str = "all",
        search_token: bool = False,
        sort: str = ACCOUNT_SORT_DEFAULT,
) -> dict[str, Any]:
    """Project one page without copying the whole account pool.

    The previous implementation materialised a list of every account (plus one
    dict copy per account) before slicing it, which is what made a large pool
    unusable.  Unfiltered pages now slice insertion order directly; filtered
    pages stream the live records and project only the requested window.

    ``sort`` (1.9.80) requests a derived order.  That path scans matching
    records once, sorts lightweight keys, then projects only the requested
    window; the default order keeps the O(page) fast path.
    """
    safe_page = max(1, page)
    safe_page_size = max(1, min(page_size, ACCOUNT_PAGE_SIZE_MAX))
    start = (safe_page - 1) * safe_page_size
    end = start + safe_page_size
    group_names = _account_group_names()
    all_total = account_service.account_count()
    resolved_sort = _resolve_account_sort(sort)
    has_sort = resolved_sort != ACCOUNT_SORT_DEFAULT
    has_filter = bool(
        keyword.strip()
        or (status and status.strip().lower() not in {"", "all"})
        or (group_id and group_id.strip() not in {"", "all"})
        or (credential and credential.strip().lower() not in {"", "all"})
    )
    if not has_filter and not has_sort:
        window = account_service.iter_account_window(start, end)
        return {
            "items": [_account_for_api(item, group_names) for item in window],
            "total": all_total,
            "all_total": all_total,
            "page": safe_page,
            "page_size": safe_page_size,
        }

    if has_sort:
        matches: list[tuple[tuple[Any, ...], int, dict[str, Any]]] = []
        for index, record in enumerate(account_service.iter_account_records()):
            if not _account_matches_filters(
                record,
                keyword=keyword,
                status=status,
                group_id=group_id,
                credential=credential,
                search_token=search_token,
            ):
                continue
            matches.append((_account_sort_key(record, resolved_sort), index, record))
        matches.sort(key=lambda item: (item[0], item[1]))
        total = len(matches)
        window = matches[start:end]
        return {
            "items": [
                _account_for_api(record, group_names)
                for _sort_key, _index, record in window
            ],
            "total": total,
            "all_total": all_total,
            "page": safe_page,
            "page_size": safe_page_size,
        }

    total = 0
    items: list[dict[str, Any]] = []
    for record in account_service.iter_account_records():
        if not _account_matches_filters(
            record,
            keyword=keyword,
            status=status,
            group_id=group_id,
            credential=credential,
            search_token=search_token,
        ):
            continue
        if start <= total < end:
            items.append(_account_for_api(record, group_names))
        total += 1
    return {
        "items": items,
        "total": total,
        "all_total": all_total,
        "page": safe_page,
        "page_size": safe_page_size,
    }


def _account_zip_bytes(items: list[dict[str, Any]]) -> bytes:
    buf = io.BytesIO()
    used_names: set[str] = set()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        for index, item in enumerate(items, start=1):
            raw_name = item.get("email") or item.get("account_id") or f"account-{index:03d}"
            base_name = _safe_export_name(raw_name, f"account-{index:03d}")
            name = base_name
            suffix = 2
            while name in used_names:
                name = f"{base_name}-{suffix}"
                suffix += 1
            used_names.add(name)
            archive.writestr(
                f"{name}.json",
                json.dumps(item, ensure_ascii=False, indent=2) + "\n",
            )
    return buf.getvalue()


def _account_export_summary(requested: int, exported: int) -> dict[str, int]:
    requested = max(0, int(requested))
    exported = max(0, int(exported))
    return {
        "requested": requested,
        "exported": exported,
        "skipped": max(0, requested - exported),
    }


def _account_export_headers(summary: dict[str, int]) -> dict[str, str]:
    return {
        "X-Export-Requested": str(summary["requested"]),
        "X-Exported": str(summary["exported"]),
        "X-Skipped": str(summary["skipped"]),
    }


def create_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/auth/users", response_model=UserKeyListView)
    async def list_user_keys(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        items = await run_in_threadpool(auth_service.list_keys, role="user")
        return {"items": items}

    @router.post("/api/auth/users", response_model=UserKeyCreateResult)
    async def create_user_key(body: UserKeyCreateRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        try:
            item, raw_key = await run_in_threadpool(
                auth_service.create_key,
                role="user",
                name=body.name,
                image_daily_limit=body.image_daily_limit,
                image_monthly_limit=body.image_monthly_limit,
                expires_at=body.expires_at,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        return {"item": item, "raw_key": raw_key}

    @router.get("/api/auth/users/{key_id}/usage")
    async def get_user_key_usage(
        key_id: str,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        usage = await run_in_threadpool(auth_service.get_key_usage, key_id)
        if usage is None:
            raise HTTPException(status_code=404, detail={"error": "这条用户密钥不存在"})
        return usage

    @router.get("/api/auth/users/{key_id}/secret")
    async def get_user_key_secret(
        key_id: str,
        response: Response,
        authorization: str | None = Header(default=None),
    ):
        """Admin-only reveal for the copy button in the user-key list.

        The raw value is stored encrypted (install-local data key) instead of
        exposing the one-way hash; no-store keeps it out of shared/browser
        response caches. Legacy keys without a recoverable copy return 409 and
        the UI asks the operator to reset that key.
        """
        require_admin(authorization)
        try:
            raw_key = await run_in_threadpool(
                auth_service.get_key_secret, key_id, role="user"
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail={"error": str(exc)}) from exc
        if raw_key is None:
            raise HTTPException(status_code=404, detail={"error": "这条用户密钥不存在，可能已经被删除"})
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
        return {"raw_key": raw_key}

    @router.post("/api/auth/users/batch")
    async def batch_user_keys(
        body: UserKeyBatchUpdateRequest,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        ids = list(dict.fromkeys(str(item).strip() for item in body.ids if str(item).strip()))
        if not ids:
            raise HTTPException(status_code=400, detail={"error": "请选择密钥"})
        updates = {
            key: value
            for key, value in {
                "enabled": body.enabled,
                "image_daily_limit": body.image_daily_limit,
                "image_monthly_limit": body.image_monthly_limit,
                "expires_at": body.expires_at,
            }.items()
            if value is not None
        }
        if not updates and not body.delete:
            raise HTTPException(status_code=400, detail={"error": "没有需要更新的字段"})
        updated: list[dict[str, object]] = []
        deleted: list[str] = []
        for key_id in ids:
            if body.delete:
                if await run_in_threadpool(auth_service.delete_key, key_id, role="user"):
                    deleted.append(key_id)
                continue
            item = await run_in_threadpool(auth_service.update_key, key_id, updates, role="user")
            if item is not None:
                updated.append(item)
        return {"updated": updated, "deleted": deleted}

    @router.post("/api/auth/users/{key_id}", response_model=UserKeyUpdateResult)
    async def update_user_key(
            key_id: str,
            body: UserKeyUpdateRequest,
            authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        updates = {
            key: value
            for key, value in {
                "name": body.name,
                "enabled": body.enabled,
                "key": body.key,
                "image_daily_limit": body.image_daily_limit,
                "image_monthly_limit": body.image_monthly_limit,
                "expires_at": body.expires_at,
            }.items()
            if value is not None
        }
        if not updates:
            raise HTTPException(status_code=400, detail={"error": "还没有检测到改动，请修改后再保存"})
        try:
            item = await run_in_threadpool(auth_service.update_key, key_id, updates, role="user")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        if item is None:
            raise HTTPException(status_code=404, detail={"error": "这条用户密钥不存在，可能已经被删除"})
        return {"item": item}

    @router.delete("/api/auth/users/{key_id}", response_model=UserKeyDeleteResult)
    async def delete_user_key(key_id: str, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        deleted = await run_in_threadpool(auth_service.delete_key, key_id, role="user")
        if not deleted:
            raise HTTPException(status_code=404, detail={"error": "这条用户密钥不存在，可能已经被删除"})
        return {"deleted_id": key_id}

    @router.get("/api/accounts")
    async def get_accounts(
            page: int = Query(default=1, ge=1),
            page_size: int = Query(default=500, ge=1, le=10000),
            keyword: str = "",
            search_token: bool = Query(default=False),
            status: str = "all",
            group_id: str = "all",
            credential: str = "all",
            sort: str = ACCOUNT_SORT_DEFAULT,
            authorization: str | None = Header(default=None),
    ):
        """List accounts with filters.

        ``keyword`` matches short fields (email / management_id / display_name /
        user_id / account_id / plan / source / status / group / proxy) by
        default.  Pass ``search_token=true`` to also scan ``access_token``; it is
        opt-in because a JWT-sized token needs a full lowercase scan per account.
        ``credential`` accepts the summary buckets plus ``at_expiring`` (same
        semantics as ``credential-summary.access.expiring``).
        ``sort`` orders the full filtered set before pagination: quota asc/desc,
        last_used asc/desc, failures_desc, created asc/desc, expires_asc;
        unknown values fall back to the default insertion order.
        """
        require_admin(authorization)
        # Projection does pool-scale work: keep it off the event loop so page
        # reads never block concurrent API traffic.
        return await run_in_threadpool(
            _accounts_page,
            page=page,
            page_size=page_size,
            keyword=keyword,
            search_token=search_token,
            status=status,
            group_id=group_id,
            credential=credential,
            sort=sort,
        )

    @router.post("/api/accounts/selection-preview")
    async def preview_account_selection(
        body: AccountSelectionPreviewRequest,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        return await run_in_threadpool(_account_selection_preview, body.selection)

    @router.get("/api/accounts/credential-summary")
    async def get_credential_summary(authorization: str | None = Header(default=None)):
        """AT / RT 状态矩阵：哪些账号还能请求，哪些已经彻底失效。"""
        require_admin(authorization)
        return await run_in_threadpool(_credential_summary)

    @router.get("/api/accounts/duplicates")
    async def get_account_duplicates(
        max_groups: int = Query(default=100, ge=1, le=1000),
        max_members: int = Query(default=20, ge=1, le=200),
        authorization: str | None = Header(default=None),
    ):
        """只读查重：按 email / upstream subject / refresh token 分组，不做任何修改。"""
        require_admin(authorization)
        return await run_in_threadpool(
            account_service.scan_account_duplicates,
            max_groups=max_groups,
            max_members=max_members,
        )

    @router.get("/api/accounts/credential-cleanup/candidates")
    async def get_credential_cleanup_candidates(
        limit: int = Query(
            default=CREDENTIAL_CLEANUP_ID_PREVIEW_LIMIT,
            ge=1,
            le=CREDENTIAL_CLEANUP_ID_LIMIT,
        ),
        authorization: str | None = Header(default=None),
    ):
        """只读候选清单：strict（AT+RT 都确认失效）与 RT 缺失分开返回。"""
        require_admin(authorization)
        return await run_in_threadpool(
            account_service.scan_credential_cleanup_candidates,
            limit=limit,
        )

    @router.post("/api/accounts/credential-cleanup")
    async def cleanup_unavailable_accounts(
        body: CredentialCleanupRequest,
        authorization: str | None = Header(default=None),
    ):
        """清理死号（默认只预检；默认只删 AT+RT 双确认失效的 strict 账号）。"""
        require_admin(authorization)
        if not body.dry_run and not body.confirm:
            raise HTTPException(
                status_code=400,
                detail={
                    "error": {
                        "message": "deleting unavailable accounts requires confirm=true",
                        "type": "invalid_request_error",
                        "code": "confirmation_required",
                    }
                },
            )
        plan = await run_in_threadpool(_credential_cleanup_plan, body.scope)
        payload = _credential_cleanup_payload(plan, dry_run=body.dry_run)
        if body.dry_run:
            payload["removed"] = 0
            payload["summary"] = await run_in_threadpool(_credential_summary)
            return payload
        tokens = plan["tokens"]
        if not tokens:
            payload.update({"removed": 0, "missing_tokens": 0})
            payload["summary"] = await run_in_threadpool(_credential_summary)
            return payload
        result = await run_in_threadpool(
            account_service.delete_accounts,
            tokens,
            return_items=False,
        )
        removed = int(result.get("removed") or 0)
        audit_service.record(
            "account.credential_cleanup",
            target=f"{removed} 个死号",
            detail={
                "scope": body.scope,
                "candidates": len(tokens),
                "removed": removed,
            },
        )
        payload.update(
            {
                "removed": removed,
                "missing_tokens": len(result.get("missing_tokens") or []),
            }
        )
        payload["summary"] = await run_in_threadpool(_credential_summary)
        return payload

    @router.get("/api/accounts/{account_id}")
    async def get_account_detail(account_id: str, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        account = _get_account_by_id(account_id)
        if account is None:
            raise HTTPException(status_code=404, detail={"error": "account not found"})
        return {"item": _account_detail_for_api(account)}

    @router.post(
        "/api/accounts/{account_id}/test",
        response_model=AccountTestResult,
    )
    async def test_account(
        account_id: str,
        body: AccountTestRequest,
        authorization: str | None = Header(default=None),
    ):
        identity = require_admin(authorization)
        if _get_account_by_id(account_id) is None:
            raise HTTPException(status_code=404, detail={"error": "account not found"})
        payload = {**body.model_dump(), "account_id": account_id}
        call = LoggedCall(
            identity,
            "/api/accounts/{account_id}/test",
            body.model,
            "账号画图测试" if body.mode == "image" else "账号对话测试",
            request_text=body.prompt,
            image_request=body.mode == "image",
        )
        return await call.run(account_test_service.execute, payload)

    @router.get("/api/accounts/{account_id}/access-token")
    async def get_account_access_token(
        account_id: str,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        account = _get_account_by_id(account_id)
        if account is None:
            raise HTTPException(status_code=404, detail={"error": "account not found"})
        access_token = _clean_text(account.get("access_token"))
        if not access_token:
            raise HTTPException(status_code=404, detail={"error": "access token not found"})
        return JSONResponse(
            {"access_token": access_token},
            headers={"Cache-Control": "no-store"},
        )

    @router.get("/api/accounts/{account_id}/refresh-token")
    async def get_account_refresh_token(
        account_id: str,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        account = _get_account_by_id(account_id)
        if account is None:
            raise HTTPException(status_code=404, detail={"error": "account not found"})
        refresh_token = _clean_text(account.get("refresh_token"))
        if not refresh_token:
            raise HTTPException(status_code=404, detail={"error": "refresh token not found"})
        return JSONResponse(
            {"refresh_token": refresh_token},
            headers={"Cache-Control": "no-store"},
        )


    @router.get("/api/account-groups")
    async def list_account_groups(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return _account_group_payload()

    @router.post("/api/account-groups")
    async def save_account_group(body: AccountGroupRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        try:
            return _upsert_account_group(body)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    @router.delete("/api/account-groups/{group_id}")
    async def delete_account_group(group_id: str, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        normalized = _account_group_id(group_id)
        groups = _config_dict_list("account_groups")
        next_groups = [group for group in groups if _account_group_id(group.get("id")) != normalized]
        if len(next_groups) == len(groups):
            raise HTTPException(status_code=404, detail={"error": "account group not found"})
        updated = config.update({"account_groups": next_groups})
        _invalidate_account_group_cache()
        targets = [
            (
                _clean_text(account.get("access_token")),
                _clean_text(account.get("management_id")),
            )
            for account in account_service.list_accounts()
            if _clean_text(account.get("group_id")) == normalized
            and _clean_text(account.get("access_token"))
            and _clean_text(account.get("management_id"))
        ]
        if targets:
            result = await run_in_threadpool(
                account_service.update_accounts,
                [token for token, _account_id in targets],
                {"group_id": ""},
                quiet=True,
            )
        else:
            result = {
                "updated_ids": [],
                "removed_ids": [],
                "missing_tokens": [],
            }
        updated_ids = list(result.get("updated_ids") or [])
        removed_ids = list(result.get("removed_ids") or [])
        id_by_token = {token: account_id for token, account_id in targets}
        removed_ids.extend(
            id_by_token[token]
            for token in result.get("missing_tokens") or []
            if token in id_by_token
        )
        return {
            "deleted": normalized,
            **_account_group_payload(updated.get("account_groups", [])),
            **_account_mutation_payload(
                updated_ids=updated_ids,
                removed_ids=removed_ids,
            ),
        }

    @router.post("/api/accounts")
    async def create_accounts(body: AccountCreateRequest, authorization: str | None = Header(default=None)):
        identity = require_admin(authorization)
        actor = _audit_actor(identity)
        started_at = time.monotonic()
        target_group_id = _target_account_group_id(body.target_group_id)
        account_payloads = [
            {**item, **({"group_id": target_group_id} if target_group_id is not None else {})}
            for item in body.accounts
            if isinstance(item, dict)
        ]
        # Entries without a usable token used to be dropped silently (the
        # request still returned 200).  Surface the count so an operator can
        # tell "payload was malformed" apart from "token already existed".
        invalid_payloads = sum(
            1
            for item in body.accounts
            if not isinstance(item, dict) or not _account_payload_token(item)
        )
        payload_tokens = [_account_payload_token(item) for item in account_payloads]
        tokens = _unique_tokens([*body.tokens, *payload_tokens])
        if not tokens:
            raise HTTPException(status_code=400, detail={"error": "tokens is required"})
        try:
            if account_payloads:
                result = await run_in_threadpool(
                    account_service.add_account_items,
                    account_payloads,
                    return_items=False,
                    restore=body.restore,
                )
                payload_token_set = set(_unique_tokens(payload_tokens))
                extra_tokens = [token for token in tokens if token not in payload_token_set]
                if extra_tokens:
                    if target_group_id is None:
                        extra_result = await run_in_threadpool(
                            account_service.add_accounts,
                            extra_tokens,
                            return_items=False,
                        )
                    else:
                        extra_result = await run_in_threadpool(
                            account_service.add_account_items,
                            [{"access_token": token, "group_id": target_group_id} for token in extra_tokens],
                            return_items=False,
                        )
                    result["added"] = int(result.get("added") or 0) + int(extra_result.get("added") or 0)
                    result["skipped"] = int(result.get("skipped") or 0) + int(extra_result.get("skipped") or 0)
            else:
                if target_group_id is None:
                    result = await run_in_threadpool(
                        account_service.add_accounts,
                        tokens,
                        return_items=False,
                    )
                else:
                    result = await run_in_threadpool(
                        account_service.add_account_items,
                        [{"access_token": token, "group_id": target_group_id} for token in tokens],
                        return_items=False,
                    )
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail={"error": str(exc)},
            ) from exc

        targets: list[tuple[str, str]] = []
        sensitive_values = list(tokens)
        proxy_values: list[str] = []
        # One identity snapshot for the whole import.  Calling
        # get_account_by_token_identity() per token took the global account lock
        # once per account even when sync_after_import=false.
        identity_accounts = _accounts_for_token_identities(tokens)
        for token in tokens:
            account = identity_accounts.get(token)
            account_id = _clean_text((account or {}).get("management_id"))
            active_token = _clean_text((account or {}).get("access_token")) or token
            if account_id:
                targets.append((active_token, account_id))
            for key in ("refresh_token", "id_token"):
                value = _clean_text((account or {}).get(key))
                if value:
                    sensitive_values.append(value)
            proxy = _clean_text((account or {}).get("proxy"))
            if proxy:
                proxy_values.append(proxy)

        sync_after_import = (
            bool(body.sync_after_import)
            if body.sync_after_import is not None
            else bool(body.refresh)
            if body.refresh is not None
            else True
        )
        if not sync_after_import:
            updated_ids = [account_id for _token, account_id in targets]
            labels = _account_operation_labels(targets)
            added = max(0, int(result.get("added") or 0))
            skipped = max(0, int(result.get("skipped") or 0))
            updated = max(0, int(result.get("updated") or 0))
            payload = _account_mutation_response(
                added=added,
                skipped=skipped,
                synced=0,
                removed=0,
                invalid=invalid_payloads,
                updated_ids=updated_ids,
                events=_account_mutation_events(
                    action="import_account",
                    success_ids=updated_ids,
                    labels=labels,
                    success_message="\u8d26\u53f7\u5df2\u4fdd\u5b58",
                ),
                include_items=body.return_items,
            )
            payload["updated"] = updated
            if body.sync_after_import is None and body.refresh is not None:
                payload["refreshed"] = payload["synced"]
            audit_service.record(
                "account.import",
                actor=actor,
                target=f"{added} 个账号",
                detail={
                    "requested": len(tokens),
                    "added": added,
                    "skipped": skipped,
                    "updated": updated,
                    "synced": 0,
                    "still_present": len(updated_ids),
                    "removed": 0,
                    "sync_after_import": False,
                    "invalid_payloads": invalid_payloads,
                    "duration_ms": int((time.monotonic() - started_at) * 1000),
                    "target_group_id": target_group_id or "",
                    "restore": bool(body.restore),
                },
            )
            return payload

        sync_crashed = False
        try:
            refresh_result = await run_in_threadpool(
                account_service.sync_accounts_and_quota,
                _unique_tokens([active_token for active_token, _account_id in targets]),
                # An import must not delete what it just wrote.  A transient
                # validation failure (or an AT-only row whose RT refresh fails)
                # used to trip auto_remove_invalid_accounts and silently drop the
                # account inside the same request, leaving `added=N` but a pool
                # that never grew.  Keep the row (marked 异常) for an explicit
                # credential cleanup instead.
                remove_invalid=False,
            )
        except (KeyboardInterrupt, SystemExit):
            raise
        except Exception as exc:
            # The import has already been committed to storage.  A crash in the
            # post-import sync must not turn the response into a 500: the caller
            # would retry (seeing added=0/skipped=N) or assume nothing was
            # written.  Report the saved counts plus one sync error instead.
            sync_crashed = True
            refresh_result = {
                "synced": 0,
                "errors": [
                    {
                        "id": "",
                        "code": "import_sync_failed",
                        "error": f"账号已保存，但导入后同步异常: {exc}",
                    }
                ],
                "items": [],
            }
        updated_ids, removed_ids = _partition_account_ids([
            account_id for _token, account_id in targets
        ])
        sanitized_errors = _sanitize_refresh_errors(
            refresh_result.get("errors"),
            id_by_token_hint=_refresh_error_id_map(targets),
            sensitive_values=sensitive_values,
            proxy_values=proxy_values,
        )
        labels = _account_operation_labels(targets)
        added = max(0, int(result.get("added") or 0))
        skipped = max(0, int(result.get("skipped") or 0))
        updated = max(0, int(result.get("updated") or 0))
        synced = max(0, int(refresh_result.get("synced") or 0))
        payload = _account_mutation_response(
            added=added,
            skipped=skipped,
            synced=synced,
            removed=len(removed_ids),
            invalid=invalid_payloads,
            updated_ids=updated_ids,
            removed_ids=removed_ids,
            errors=sanitized_errors,
            events=_account_mutation_events(
                action="import_account",
                success_ids=updated_ids,
                removed_ids=removed_ids,
                errors=sanitized_errors,
                labels=labels,
                success_message="\u8d26\u53f7\u5df2\u4fdd\u5b58",
                removed_message="\u8d26\u53f7\u4fdd\u5b58\u540e\u5df2\u88ab\u79fb\u9664",
            ),
            include_items=body.return_items,
        )
        payload["updated"] = updated
        if body.sync_after_import is None and body.refresh is not None:
            payload["refreshed"] = payload["synced"]
        audit_service.record(
            "account.import",
            actor=actor,
            target=f"{added} 个账号",
            detail={
                "requested": len(tokens),
                "added": added,
                "skipped": skipped,
                "updated": updated,
                "synced": synced,
                "sync_error": sync_crashed,
                "still_present": len(updated_ids),
                "removed": len(removed_ids),
                "sync_after_import": True,
                "invalid_payloads": invalid_payloads,
                "auto_remove_invalid": False,
                "duration_ms": int((time.monotonic() - started_at) * 1000),
                "target_group_id": target_group_id or "",
                "restore": bool(body.restore),
            },
        )
        return payload

    @router.delete("/api/accounts")
    async def delete_accounts(body: AccountDeleteRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        if not body.selection and not body.account_ids and not body.tokens:
            raise HTTPException(status_code=400, detail={"error": "account_ids is required"})
        targets, missing_ids = _account_selection_targets(
            body.selection,
            body.account_ids,
            body.tokens,
        )
        if not targets:
            raise HTTPException(status_code=400, detail={"error": "no valid accounts selected"})
        labels = _account_operation_labels(targets)
        tokens = [token for token, _account_id in targets]
        target_ids = [account_id for _token, account_id in targets]
        id_by_token = {token: account_id for token, account_id in targets}
        progress_id = str(uuid.uuid4())
        initial_errors = _account_not_found_errors(missing_ids)
        _init_account_mutation_progress(
            progress_id,
            total=len(targets) + len(missing_ids),
            missing_ids=missing_ids,
            action="delete_account",
        )
        _publish_account_mutation_stage(progress_id, "prepare_accounts", len(targets))

        async def _do_delete_accounts() -> None:
            try:
                raw_result = await run_in_threadpool(
                    account_service.delete_accounts,
                    tokens,
                    return_items=False,
                    progress_callback=lambda stage, total: _publish_account_mutation_stage(
                        progress_id,
                        stage,
                        total,
                    ),
                )
                removed_ids = list(raw_result.get("removed_ids") or [])
                missing_target_ids = [
                    id_by_token[token]
                    for token in raw_result.get("missing_tokens") or []
                    if token in id_by_token
                ]
                errors = _account_not_found_errors([
                    *missing_ids,
                    *missing_target_ids,
                ])
                events = _account_mutation_events(
                    action="delete_account",
                    removed_ids=removed_ids,
                    errors=errors,
                    labels=labels,
                    success_message="\u8d26\u53f7\u5df2\u5220\u9664",
                )
                result = _account_mutation_payload(
                    removed=max(0, int(raw_result.get("removed") or 0)),
                    removed_ids=removed_ids,
                    errors=errors,
                    events=events,
                    include_items=False,
                )
                _publish_account_mutation_progress(
                    progress_id,
                    targets=targets,
                    labels=labels,
                    events=events,
                )
                account_service.finish_refresh_progress(progress_id, result)
                audit_service.record(
                    "account.delete",
                    target=f"{len(removed_ids)} 个账号",
                    detail={
                        "removed": len(removed_ids),
                        "missing": len(missing_target_ids),
                    },
                )
            except Exception:
                account_service.finish_refresh_progress(
                    progress_id,
                    error="account deletion failed",
                )

        _schedule_account_operation(_do_delete_accounts())
        return {
            "progress_id": progress_id,
            "target_ids": target_ids,
            "errors": initial_errors,
        }

    @router.post("/api/accounts/import-cleanup")
    async def cleanup_imported_abnormal_accounts(
            body: AccountImportCleanupRequest,
            authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        requested_ids = list(dict.fromkeys(
            _clean_text(item).lower() for item in body.account_ids if _clean_text(item)
        ))
        legacy_tokens = _unique_tokens(body.access_tokens)
        if not requested_ids and not legacy_tokens:
            raise HTTPException(status_code=400, detail={"error": "account_ids is required"})
        targets, missing_ids = _account_targets(requested_ids, legacy_tokens)
        target_accounts = _accounts_for_tokens([token for token, _account_id in targets])
        abnormal_targets = [
            (token, account_id)
            for token, account_id in targets
            if _status_matches_filter(target_accounts.get(token) or {}, "abnormal")
        ]
        labels = _account_operation_labels(abnormal_targets)
        removed_ids: list[str] = []
        deletion_missing_ids: list[str] = []
        if body.remove and abnormal_targets:
            delete_result = account_service.delete_accounts(
                [token for token, _account_id in abnormal_targets],
                return_items=False,
            )
            removed_ids = list(delete_result.get("removed_ids") or [])
            id_by_token = {token: account_id for token, account_id in abnormal_targets}
            deletion_missing_ids = [
                id_by_token[token]
                for token in delete_result.get("missing_tokens") or []
                if token in id_by_token
            ]
        return _account_mutation_payload(
            checked=len(targets),
            abnormal=len(abnormal_targets),
            removed=len(removed_ids),
            removed_ids=removed_ids,
            errors=_account_not_found_errors([*missing_ids, *deletion_missing_ids]),
            events=(
                _account_mutation_events(
                    action="delete_account",
                    removed_ids=removed_ids,
                    errors=_account_not_found_errors([*missing_ids, *deletion_missing_ids]),
                    labels=labels,
                    success_message="账号已删除",
                    removed_message="导入后异常账号已删除",
                )
                if body.remove
                else []
            ),
            include_items=False,
        )

    @router.post("/api/accounts/refresh-access-token")
    async def refresh_access_tokens(
        body: AccountOperationRequest,
        authorization: str | None = Header(default=None),
    ):
        """Force RT-to-AT exchange only; no account metadata or quota request.

        The job is capped at ``account_batch_concurrency`` active tokens so a
        whole-pool refresh cannot occupy every queue worker on the global lock.
        """
        identity = require_admin(authorization)
        actor = _audit_actor(identity)
        targets, missing_ids = _account_selection_targets(
            body.selection,
            body.account_ids,
            body.access_tokens,
            default_all=False,
        )
        if not targets:
            raise HTTPException(
                status_code=400,
                detail={
                    "error": "no valid accounts selected",
                    "errors": _account_not_found_errors(missing_ids),
                },
            )

        progress_id = str(uuid.uuid4())
        (
            access_tokens,
            target_ids,
            id_by_token_hint,
            sensitive_values,
            proxy_values,
        ) = _selected_refresh_context(targets)
        account_service.init_refresh_progress(
            progress_id,
            len(access_tokens) + len(missing_ids),
        )
        for missing_id in missing_ids:
            account_service.update_refresh_progress(
                progress_id,
                missing_id,
                account_id=missing_id,
                action="refresh_access_token",
                event_status="failed",
                event_message="account_not_found · \u8d26\u53f7\u4e0d\u5b58\u5728",
            )

        refresh_errors: list[dict[str, Any]] = []
        refreshed_tokens: list[str] = []

        def run_refresh(token: str) -> None:
            account_before = account_service.get_account(token) or {}
            account_id, account_label = account_service._account_operation_identity(
                account_before,
            )
            try:
                account_service.force_refresh_access_token(
                    token,
                    event="refresh_access_tokens",
                )
                account = account_service.get_account(token)
                event_status = "success"
                event_message = "AT 已刷新"
            except Exception as exc:
                account = account_service.get_account(token)
                refresh_errors.append({
                    "token": anonymize_token(token),
                    "id": account_id,
                    "account_label": account_label,
                    "error": account_service._credential_error_text(
                        exc,
                        account or account_before,
                        access_token=token,
                    ),
                })
                event_status = "failed"
                event_message = "AT 刷新失败"
            else:
                refreshed_tokens.append(token)
            account_service.update_refresh_progress(
                progress_id,
                token,
                account,
                account_id=account_id,
                account_label=account_label,
                action="refresh_access_token",
                event_status=event_status,
                event_message=event_message,
            )

        def finish_refresh(_job: Any, payload: dict[str, Any]) -> None:
            refreshed = len(refreshed_tokens)
            result = _account_mutation_payload(
                refreshed=refreshed,
                skipped=max(
                    0,
                    int(payload.get("processed") or 0)
                    - refreshed
                    - len(refresh_errors),
                ),
                updated_ids=target_ids,
                errors=[
                    *_account_not_found_errors(missing_ids),
                    *_sanitize_refresh_errors(
                        refresh_errors,
                        id_by_token_hint=id_by_token_hint,
                        sensitive_values=sensitive_values,
                        proxy_values=proxy_values,
                    ),
                ],
                include_items=False,
            )
            account_service.finish_refresh_progress(progress_id, result)

        try:
            max_active = config.account_batch_concurrency
            job = job_queue().submit(
                kind=KIND_REFRESH,
                tokens=access_tokens,
                worker=run_refresh,
                label="批量刷新 AT",
                on_finish=finish_refresh,
                max_active=max_active,
            )
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(status_code=429, detail={"error": str(exc)}) from exc
        account_service.attach_refresh_progress_job(progress_id, job["job_id"])
        audit_service.record(
            "account.refresh_access_token",
            actor=actor,
            target=f"{len(target_ids)} 个账号",
            detail={
                **_selection_audit_detail(
                    body.selection,
                    account_ids=body.account_ids,
                    access_tokens=body.access_tokens,
                    targets_count=len(target_ids),
                    missing_count=len(missing_ids),
                ),
                "job_id": job["job_id"],
                "progress_id": progress_id,
                "max_active": max_active,
            },
        )
        return {
            "progress_id": progress_id,
            "job_id": job["job_id"],
            "target_ids": target_ids,
            "errors": _account_not_found_errors(missing_ids),
        }

    @router.post("/api/accounts/sync")
    @router.post("/api/accounts/refresh")
    async def sync_accounts_and_quota(
        body: AccountOperationRequest,
        authorization: str | None = Header(default=None),
    ):
        """Synchronize remote account metadata and image quota.

        The /refresh path remains as a compatibility alias for existing clients.
        The job is capped at ``account_batch_concurrency`` active tokens.
        """
        identity = require_admin(authorization)
        actor = _audit_actor(identity)
        targets, missing_ids = _account_selection_targets(
            body.selection,
            body.account_ids,
            body.access_tokens,
            default_all=True,
        )
        if not targets:
            raise HTTPException(
                status_code=400,
                detail={
                    "error": "no valid accounts selected",
                    "errors": _account_not_found_errors(missing_ids),
                },
            )

        progress_id = str(uuid.uuid4())
        (
            access_tokens,
            target_ids,
            id_by_token_hint,
            sensitive_values,
            proxy_values,
        ) = _selected_refresh_context(targets)
        account_service.init_refresh_progress(
            progress_id,
            len(access_tokens) + len(missing_ids),
        )
        for missing_id in missing_ids:
            account_service.update_refresh_progress(
                progress_id,
                missing_id,
                account_id=missing_id,
                action="sync_account",
                event_status="failed",
                event_message="account_not_found · \u8d26\u53f7\u4e0d\u5b58\u5728",
            )

        sync_errors: list[dict[str, Any]] = []
        synced_tokens: list[str] = []

        def run_sync(token: str) -> None:
            account_before = account_service.get_account(token) or {}
            account_id, account_label = account_service._account_operation_identity(
                account_before,
            )
            try:
                account = account_service.fetch_remote_info(
                    token,
                    "sync_accounts_and_quota",
                    # Sync is a read/refresh action: it must not delete rows.
                    # Removal stays available through the explicit cleanup and
                    # account-check flows, so a transient validation failure
                    # during a post-import sync cannot wipe the imported batch.
                    remove_invalid=False,
                    preflight_refresh=False,
                )
            except Exception as exc:
                account = account_service.get_account(token)
                sync_errors.append({
                    "token": anonymize_token(token),
                    "id": account_id,
                    "account_label": account_label,
                    "error": account_service._credential_error_text(
                        exc,
                        account or account_before,
                        access_token=token,
                    ),
                })
                event_status = "failed"
                event_message = "账号与额度同步失败"
            else:
                event_status = "success" if account is not None else "failed"
                event_message = (
                    "账号与额度已同步" if account is not None else "账号与额度同步失败"
                )
                if account is not None:
                    synced_tokens.append(token)
            account_service.update_refresh_progress(
                progress_id,
                token,
                account,
                account_id=account_id,
                account_label=account_label,
                action="sync_account",
                event_status=event_status,
                event_message=event_message,
            )

        def finish_sync(_job: Any, payload: dict[str, Any]) -> None:
            updated_ids, removed_ids = _partition_account_ids(target_ids)
            result = _account_mutation_payload(
                synced=len(synced_tokens),
                updated_ids=updated_ids,
                removed_ids=removed_ids,
                errors=[
                    *_account_not_found_errors(missing_ids),
                    *_sanitize_refresh_errors(
                        sync_errors,
                        id_by_token_hint=id_by_token_hint,
                        sensitive_values=sensitive_values,
                        proxy_values=proxy_values,
                    ),
                ],
                include_items=False,
            )
            account_service.finish_refresh_progress(progress_id, result)

        try:
            max_active = config.account_batch_concurrency
            job = job_queue().submit(
                kind=KIND_SYNC,
                tokens=access_tokens,
                worker=run_sync,
                label="批量同步账号与额度",
                on_finish=finish_sync,
                max_active=max_active,
            )
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(status_code=429, detail={"error": str(exc)}) from exc
        account_service.attach_refresh_progress_job(progress_id, job["job_id"])
        audit_service.record(
            "account.sync",
            actor=actor,
            target=f"{len(target_ids)} 个账号",
            detail={
                **_selection_audit_detail(
                    body.selection,
                    account_ids=body.account_ids,
                    access_tokens=body.access_tokens,
                    targets_count=len(target_ids),
                    missing_count=len(missing_ids),
                    default_all=True,
                ),
                "job_id": job["job_id"],
                "progress_id": progress_id,
                "max_active": max_active,
            },
        )

        return {
            "progress_id": progress_id,
            "job_id": job["job_id"],
            "target_ids": target_ids,
            "errors": _account_not_found_errors(missing_ids),
        }

    async def get_account_operation_progress(
        progress_id: str,
        *,
        legacy_sync_alias: bool = False,
        after_sequence: int = 0,
    ) -> dict[str, Any]:
        progress = account_service.get_refresh_progress(progress_id)
        if progress is None:
            raise HTTPException(status_code=404, detail={"error": "progress not found"})
        if after_sequence > 0:
            events = progress.get("events")
            if isinstance(events, list):
                progress = {
                    **progress,
                    "events": [
                        event for event in events
                        if isinstance(event, dict)
                        and int(event.get("sequence") or 0) > after_sequence
                    ],
                }
        return _account_operation_progress_for_api(
            progress,
            legacy_sync_alias=legacy_sync_alias,
        )

    @router.get("/api/accounts/operations/{progress_id}")
    async def get_canonical_account_operation_progress(
        progress_id: str,
        after_sequence: int = Query(default=0, ge=0),
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        return await get_account_operation_progress(
            progress_id,
            after_sequence=after_sequence,
        )

    @router.get("/api/accounts/refresh/progress/{progress_id}")
    async def get_legacy_account_refresh_progress(
        progress_id: str,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        return await get_account_operation_progress(
            progress_id,
            legacy_sync_alias=True,
        )

    @router.post("/api/accounts/check")
    async def start_account_check(
        body: AccountCheckRequest,
        authorization: str | None = Header(default=None),
    ):
        """Batch-detect accounts through the bounded async queue.

        Detection used to allocate one future per selected account inside a
        throw-away thread pool.  A million-account sweep now enqueues tokens in
        one lane and is executed by the governor-sized worker pool.

        Active tokens are capped at ``account_check_batch_concurrency`` so a
        detection sweep cannot occupy every worker and starve foreground reads
        on the global account lock.
        """
        identity = require_admin(authorization)
        actor = _audit_actor(identity)
        if body.selection is None and not body.account_ids and not body.access_tokens:
            # An empty request used to mean "all accounts", so a malformed
            # client call could enqueue an 8,000-account remote sweep.
            raise HTTPException(
                status_code=400,
                detail={
                    "error": "account selection is required",
                    "code": "empty_selection",
                },
            )
        targets, missing_ids = _account_selection_targets(
            body.selection,
            body.account_ids,
            body.access_tokens,
            default_all=True,
        )
        if not targets:
            raise HTTPException(
                status_code=400,
                detail={
                    "error": "no valid accounts selected",
                    "errors": _account_not_found_errors(missing_ids),
                },
            )

        progress_id = str(uuid.uuid4())
        (
            access_tokens,
            target_ids,
            id_by_token_hint,
            sensitive_values,
            proxy_values,
        ) = _selected_refresh_context(targets)
        account_service.init_refresh_progress(
            progress_id,
            len(access_tokens) + len(missing_ids),
        )
        for missing_id in missing_ids:
            account_service.update_refresh_progress(
                progress_id,
                missing_id,
                account_id=missing_id,
                action="check_account",
                event_status="failed",
                event_message="account_not_found · 账号不存在",
            )

        error_rows: list[dict[str, Any]] = []

        def run_check(token: str) -> None:
            account_before = account_service.get_account(token) or {}
            account_id, account_label = account_service._account_operation_identity(
                account_before,
            )
            try:
                account = account_service.fetch_remote_info(
                    token,
                    "account_check_queue",
                    image_scope=False,
                    preflight_refresh=False,
                    remove_invalid=False,
                    light=True,
                )
            except Exception as exc:
                error_rows.append({
                    "token": anonymize_token(token),
                    "id": account_id,
                    "error": account_service._credential_error_text(
                        exc,
                        account_before,
                        access_token=token,
                    ),
                })
                account_service.update_refresh_progress(
                    progress_id,
                    token,
                    account_before or None,
                    account_id=account_id,
                    account_label=account_label,
                    action="check_account",
                    event_status="failed",
                    event_message="账号检测失败",
                )
                return
            account_service.update_refresh_progress(
                progress_id,
                token,
                account,
                account_id=account_id,
                account_label=account_label,
                action="check_account",
                event_status="success" if account is not None else "failed",
                event_message="账号检测通过" if account is not None else "账号检测未通过",
            )

        def finish_check(_job: Any, payload: dict[str, Any]) -> None:
            result = _account_mutation_payload(
                checked=max(0, int(payload.get("processed") or 0)),
                updated_ids=target_ids,
                errors=[
                    *_account_not_found_errors(missing_ids),
                    *_sanitize_refresh_errors(
                        error_rows,
                        id_by_token_hint=id_by_token_hint,
                        sensitive_values=sensitive_values,
                        proxy_values=proxy_values,
                    ),
                ],
                include_items=False,
            )
            account_service.finish_refresh_progress(progress_id, result)

        try:
            max_active = config.account_check_batch_concurrency
            job = job_queue().submit(
                kind=KIND_CHECK,
                tokens=access_tokens,
                worker=run_check,
                label="批量账号检测",
                on_finish=finish_check,
                max_active=max_active,
            )
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(status_code=429, detail={"error": str(exc)}) from exc
        account_service.attach_refresh_progress_job(progress_id, job["job_id"])
        audit_service.record(
            "account.check",
            actor=actor,
            target=f"{len(target_ids)} 个账号",
            detail={
                **_selection_audit_detail(
                    body.selection,
                    account_ids=body.account_ids,
                    access_tokens=body.access_tokens,
                    targets_count=len(target_ids),
                    missing_count=len(missing_ids),
                    default_all=True,
                ),
                "job_id": job["job_id"],
                "progress_id": progress_id,
                "max_active": max_active,
            },
        )

        return {
            "progress_id": progress_id,
            "job_id": job["job_id"],
            "target_ids": target_ids,
            "errors": _account_not_found_errors(missing_ids),
        }

    @router.post("/api/accounts/memory/update")
    @router.post("/api/accounts/memory/disable")
    async def start_account_memory_disable(
        body: AccountMemoryDisableRequest,
        authorization: str | None = Header(default=None),
    ):
        """Bulk enable/disable/clear ChatGPT web memory; 10 workers reserve image lanes."""
        require_admin(authorization)
        targets, missing_ids = _account_selection_targets(
            body.selection,
            body.account_ids,
            body.access_tokens,
            default_all=True,
        )
        if not targets:
            raise HTTPException(
                status_code=400,
                detail={
                    "error": "no valid accounts selected",
                    "errors": _account_not_found_errors(missing_ids),
                },
            )
        progress_id = str(uuid.uuid4())
        tokens = [token for token, _account_id in targets]
        count = account_memory_service.start_batch(
            tokens,
            progress_id=progress_id,
            action=body.action,
        )
        return {
            "progress_id": progress_id,
            "targets": count,
            "action": body.action,
            "missing": _account_not_found_errors(missing_ids),
        }

    @router.post("/api/accounts/memory/retry-failed")
    async def retry_failed_account_memory_disable(
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        progress_id = str(uuid.uuid4())
        count = account_memory_service.start_retry_failed(progress_id=progress_id)
        return {"progress_id": progress_id, "targets": count}

    @router.post("/api/accounts/export")
    async def export_accounts(body: AccountExportRequest, authorization: str | None = Header(default=None)):
        """Export selected accounts as JSON / ZIP / TXT.

        TXT takes the lightweight token-only path (``build_export_tokens``) and
        never materialises full account rows.  JSON defaults to ``fields=full``
        and ZIP to ``fields=compact`` (the pre-1.9.54 behaviour); callers may
        override either with ``fields=full|compact``.  ZIP returns one
        ``<account>.json`` per exported account and an attachment filename.
        Pool-scale construction, zipping and JSON serialisation run off the
        event loop.
        """
        identity = require_admin(authorization)
        actor = _audit_actor(identity)
        targets, missing_ids = await run_in_threadpool(
            _account_selection_targets,
            body.selection,
            body.account_ids,
            body.access_tokens,
            default_all=True,
        )
        legacy_tokens = _unique_tokens(body.access_tokens)
        if legacy_tokens:
            legacy_accounts = await run_in_threadpool(
                _accounts_for_token_identities,
                legacy_tokens,
            )
            missing_legacy_tokens = [
                token for token in legacy_tokens if legacy_accounts.get(token) is None
            ]
        else:
            missing_legacy_tokens = []
        if missing_ids or missing_legacy_tokens:
            raise HTTPException(
                status_code=400,
                detail={
                    "error": "one or more accounts were not found",
                    "errors": [
                        *_account_not_found_errors(missing_ids),
                        *[
                            {
                                "id": anonymize_token(token),
                                "code": "account_not_found",
                                "message": "legacy access token was not found",
                            }
                            for token in missing_legacy_tokens
                        ],
                    ],
                },
            )
        if not targets:
            raise HTTPException(status_code=400, detail={"error": "no valid accounts selected"})
        access_tokens = [token for token, _account_id in targets]
        resolved_fields = body.fields or ("compact" if body.format == "zip" else "full")
        selection_detail = _selection_audit_detail(
            body.selection,
            account_ids=body.account_ids,
            access_tokens=body.access_tokens,
            targets_count=len(targets),
            missing_count=len(missing_ids),
            default_all=True,
        )

        def _audit_export(*, exported: int, fields_used: str) -> None:
            audit_service.record(
                "account.export",
                actor=actor,
                target=f"{exported} 个账号",
                detail={
                    **selection_detail,
                    "format": body.format,
                    "fields": fields_used,
                    "exported": exported,
                },
            )

        timestamp = _download_timestamp()
        if body.format == "txt":
            exported_tokens = await run_in_threadpool(
                account_service.build_export_tokens,
                access_tokens,
            )
            if not exported_tokens:
                raise HTTPException(status_code=400, detail={"error": "没有可导出的账号"})
            summary = _account_export_summary(len(targets), len(exported_tokens))
            content = "\n".join(exported_tokens) + "\n"
            _audit_export(exported=len(exported_tokens), fields_used="token")
            return Response(
                content,
                media_type="text/plain; charset=utf-8",
                headers={
                    **_account_export_headers(summary),
                    "Content-Disposition": f'attachment; filename="codex-access-tokens-{timestamp}.txt"',
                },
            )

        items = await run_in_threadpool(
            account_service.build_export_items,
            access_tokens,
            full=resolved_fields == "full",
        )
        if not items:
            raise HTTPException(status_code=400, detail={"error": "没有可导出的账号"})
        summary = _account_export_summary(len(targets), len(items))
        export_headers = _account_export_headers(summary)

        if body.format == "zip":
            content = await run_in_threadpool(_account_zip_bytes, items)
            _audit_export(exported=len(items), fields_used=resolved_fields)
            return Response(
                content,
                media_type="application/zip",
                headers={
                    **export_headers,
                    "Content-Disposition": f'attachment; filename="codex-accounts-{timestamp}.zip"',
                },
            )

        payload: dict[str, Any] | list[dict[str, Any]] = items[0] if len(items) == 1 else items
        serialized = await run_in_threadpool(
            lambda: json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        )
        _audit_export(exported=len(items), fields_used=resolved_fields)
        return Response(
            serialized,
            media_type="application/json",
            headers={
                **export_headers,
                "Content-Disposition": f'attachment; filename="codex-accounts-{timestamp}.json"',
            },
        )

    @router.post("/api/accounts/update")
    async def update_account(body: AccountUpdateRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        account_id = _clean_text(body.id).lower()
        uses_management_id = bool(account_id)
        legacy_token = _clean_text(body.access_token)
        if account_id:
            current = _get_account_by_id(account_id)
        elif legacy_token:
            current = account_service.get_account(legacy_token)
            account_id = _clean_text((current or {}).get("management_id"))
        else:
            raise HTTPException(status_code=400, detail={"error": "account id is required"})
        if current is None or not account_id:
            raise HTTPException(status_code=404, detail={"error": "account not found"})
        updates = {
            key: value
            for key, value in {
                "type": body.type,
                "source_type": body.source_type,
                "quota": body.quota,
                "proxy": body.proxy,
                "group_id": body.group_id,
            }.items()
            if value is not None
        }
        if uses_management_id:
            replacement_access_token = _clean_text(body.access_token)
            replacement_refresh_token = _clean_text(body.refresh_token)
            if replacement_access_token:
                updates["access_token"] = replacement_access_token
            if replacement_refresh_token:
                updates["refresh_token"] = replacement_refresh_token
        if not updates:
            raise HTTPException(status_code=400, detail={"error": "no updates provided"})
        access_token = _clean_text(current.get("access_token"))
        labels = _account_operation_labels([(access_token, account_id)])
        try:
            account = account_service.update_account(access_token, updates)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail={"error": str(exc)},
            ) from exc
        if account is None:
            if _get_account_by_id(account_id) is None:
                payload = _account_mutation_response(
                    updated=0,
                    removed=1,
                    removed_ids=[account_id],
                    events=_account_mutation_events(
                        action="update_account",
                        removed_ids=[account_id],
                        labels=labels,
                        success_message="账号已更新",
                        removed_message="账号更新失败",
                    ),
                    include_items=False,
                )
                payload["item"] = None
                return payload
            raise HTTPException(status_code=404, detail={"error": "account not found"})
        payload = _account_mutation_response(
            updated=1,
            removed=0,
            updated_ids=[account_id],
            events=_account_mutation_events(
                action="update_account",
                success_ids=[account_id],
                labels=labels,
                success_message="账号已更新",
            ),
        )
        payload["item"] = _account_for_api(account, _account_group_names())
        return payload
    @router.post("/api/accounts/batch-update")
    async def batch_update_accounts(body: AccountBatchUpdateRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        if not body.selection and not body.account_ids and not body.access_tokens:
            raise HTTPException(status_code=400, detail={"error": "account_ids is required"})
        updates = {key: value for key, value in {"status": body.status}.items() if value is not None}
        if not updates:
            raise HTTPException(status_code=400, detail={"error": "no updates provided"})
        action, success_message, failure_message = _account_status_operation(
            body.status,
            body.operation,
        )
        targets, missing_ids = _account_selection_targets(
            body.selection,
            body.account_ids,
            body.access_tokens,
        )
        if not targets:
            raise HTTPException(status_code=400, detail={"error": "no valid accounts selected"})
        labels = _account_operation_labels(targets)
        tokens = [token for token, _account_id in targets]
        target_ids = [account_id for _token, account_id in targets]
        id_by_token = {token: account_id for token, account_id in targets}
        progress_id = str(uuid.uuid4())
        initial_errors = _account_not_found_errors(missing_ids)
        _init_account_mutation_progress(
            progress_id,
            total=len(targets) + len(missing_ids),
            missing_ids=missing_ids,
            action=action,
        )
        _publish_account_mutation_stage(progress_id, "prepare_accounts", len(targets))

        async def _do_batch_update_accounts() -> None:
            try:
                raw_result = await run_in_threadpool(
                    account_service.update_accounts,
                    tokens,
                    updates,
                    quiet=True,
                    progress_callback=lambda stage, total: _publish_account_mutation_stage(
                        progress_id,
                        stage,
                        total,
                    ),
                )
                updated_ids = list(raw_result.get("updated_ids") or [])
                removed_ids = list(raw_result.get("removed_ids") or [])
                removed_ids.extend(
                    id_by_token[token]
                    for token in raw_result.get("missing_tokens") or []
                    if token in id_by_token
                )
                errors = _account_not_found_errors([
                    *missing_ids,
                    *removed_ids,
                ])
                events = _account_mutation_events(
                    action=action,
                    success_ids=updated_ids,
                    removed_ids=removed_ids,
                    errors=errors,
                    labels=labels,
                    success_message=success_message,
                    removed_message=failure_message,
                )
                result = _account_mutation_payload(
                    updated=len(updated_ids),
                    removed=len(removed_ids),
                    updated_ids=updated_ids,
                    removed_ids=removed_ids,
                    errors=errors,
                    events=events,
                    include_items=False,
                )
                _publish_account_mutation_progress(
                    progress_id,
                    targets=targets,
                    labels=labels,
                    events=events,
                    status=str(updates.get("status") or ""),
                )
                account_service.finish_refresh_progress(progress_id, result)
                audit_service.record(
                    f"account.batch_{action}",
                    target=f"{len(updated_ids)} 个账号",
                    detail={
                        "status": updates.get("status"),
                        "updated": len(updated_ids),
                        "removed": len(removed_ids),
                    },
                )
            except Exception:
                account_service.finish_refresh_progress(
                    progress_id,
                    error="account batch update failed",
                )

        _schedule_account_operation(_do_batch_update_accounts())
        return {
            "progress_id": progress_id,
            "target_ids": target_ids,
            "errors": initial_errors,
        }
    @router.post("/api/accounts/group")
    async def bind_accounts_group(body: AccountGroupBindRequest, authorization: str | None = Header(default=None)):
        identity = require_admin(authorization)
        actor = _audit_actor(identity)
        if not body.selection and not body.account_ids and not body.access_tokens:
            raise HTTPException(status_code=400, detail={"error": "account_ids is required"})
        group_id = "" if body.group_id.strip() == "__ungrouped__" else _account_group_id(body.group_id)
        if group_id and not any(group.get("id") == group_id for group in _account_group_payload()["groups"]):
            raise HTTPException(status_code=404, detail={"error": "account group not found"})
        targets, missing_ids = _account_selection_targets(
            body.selection,
            body.account_ids,
            body.access_tokens,
        )
        if not targets:
            raise HTTPException(status_code=400, detail={"error": "no valid accounts selected"})
        labels = _account_operation_labels(targets)
        result = await run_in_threadpool(
            account_service.update_accounts,
            [token for token, _account_id in targets],
            {"group_id": group_id},
            quiet=True,
        )
        updated_ids = list(result.get("updated_ids") or [])
        removed_ids = list(result.get("removed_ids") or [])
        id_by_token = {token: account_id for token, account_id in targets}
        removed_ids.extend(
            id_by_token[token]
            for token in result.get("missing_tokens") or []
            if token in id_by_token
        )
        errors = _account_not_found_errors([
            *missing_ids,
            *removed_ids,
        ])
        audit_service.record(
            "account.group_bind",
            actor=actor,
            target=f"{len(updated_ids)} 个账号",
            detail={
                **_selection_audit_detail(
                    body.selection,
                    account_ids=body.account_ids,
                    access_tokens=body.access_tokens,
                    targets_count=len(targets),
                    missing_count=len(missing_ids),
                ),
                "group_id": group_id,
                "updated": len(updated_ids),
                "removed": len(removed_ids),
            },
        )
        return {
            "group_id": group_id,
            **_account_group_payload(),
            **_account_mutation_response(
                updated=len(updated_ids),
                removed=len(removed_ids),
                updated_ids=updated_ids,
                removed_ids=removed_ids,
                errors=errors,
                events=_account_mutation_events(
                    action="bind_account_group",
                    success_ids=updated_ids,
                    removed_ids=removed_ids,
                    errors=errors,
                    labels=labels,
                    success_message=(
                        "账号组已更新" if group_id else "账号已移出账号组"
                    ),
                    removed_message="账号组更新失败",
                ),
                include_items=False,
            ),
        }
    @router.post("/api/accounts/oauth/start")
    async def start_oauth_login(
            body: OAuthLoginStartRequest,
            authorization: str | None = Header(default=None),
    ):
        """登记一次 PKCE 会话，返回可让用户浏览器打开的 authorize URL。"""
        require_admin(authorization)
        try:
            return await run_in_threadpool(oauth_login_service.start, body.email_hint)
        except OAuthLoginError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    @router.post("/api/accounts/oauth/finish")
    async def finish_oauth_login(
            body: OAuthLoginFinishRequest,
            authorization: str | None = Header(default=None),
    ):
        """收用户从浏览器抓回的 callback URL / code，换出 token 三件套并落盘。"""
        require_admin(authorization)
        print(
            "[oauth-login] finish called: "
            f"session_present={bool(body.session_id)}, "
            f"callback_present={bool(body.callback)}, "
            f"callback_length={len(body.callback or '')}",
            flush=True,
        )
        try:
            tokens = await run_in_threadpool(oauth_login_service.finish, body.session_id, body.callback)
        except OAuthLoginError as exc:
            print(f"[oauth-login] finish rejected: {type(exc).__name__}", flush=True)
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

        payload = {
            "access_token": tokens["access_token"],
            "refresh_token": tokens["refresh_token"],
            "id_token": tokens["id_token"],
            "source_type": "web",
        }
        target_group_id = _target_account_group_id(body.target_group_id)
        if target_group_id is not None:
            payload["group_id"] = target_group_id
        add_result = await run_in_threadpool(
            account_service.add_account_items,
            [payload],
            False,
        )
        account = account_service.get_account(tokens["access_token"])
        account_id = _clean_text((account or {}).get("management_id"))
        if not account_id:
            raise HTTPException(status_code=500, detail={"error": "created account could not be resolved"})
        return _account_mutation_payload(
            added=max(0, int(add_result.get("added") or 0)),
            skipped=max(0, int(add_result.get("skipped") or 0)),
            synced=0,
            updated_ids=[account_id],
        )

    @router.get("/api/cpa/pools")
    async def list_cpa_pools(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return {"pools": sanitize_cpa_pools(cpa_config.list_pools())}

    @router.post("/api/cpa/pools")
    async def create_cpa_pool(body: CPAPoolCreateRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        if not body.base_url.strip():
            raise HTTPException(status_code=400, detail={"error": "base_url is required"})
        if not body.secret_key.strip():
            raise HTTPException(status_code=400, detail={"error": "secret_key is required"})
        pool = cpa_config.add_pool(name=body.name, base_url=body.base_url, secret_key=body.secret_key)
        return {"pool": sanitize_cpa_pool(pool), "pools": sanitize_cpa_pools(cpa_config.list_pools())}

    @router.post("/api/cpa/pools/{pool_id}")
    async def update_cpa_pool(pool_id: str, body: CPAPoolUpdateRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        try:
            pool = cpa_config.update_pool(pool_id, body.model_dump(exclude_none=True))
        except ValueError as exc:
            raise HTTPException(
                status_code=409,
                detail={"error": "CPA import job is active"},
            ) from exc
        if pool is None:
            raise HTTPException(status_code=404, detail={"error": "pool not found"})
        return {"pool": sanitize_cpa_pool(pool), "pools": sanitize_cpa_pools(cpa_config.list_pools())}

    @router.delete("/api/cpa/pools/{pool_id}")
    async def delete_cpa_pool(pool_id: str, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        try:
            deleted = cpa_config.delete_pool(pool_id)
        except ValueError as exc:
            raise HTTPException(
                status_code=409,
                detail={"error": "CPA import job is active"},
            ) from exc
        if not deleted:
            raise HTTPException(status_code=404, detail={"error": "pool not found"})
        return {"pools": sanitize_cpa_pools(cpa_config.list_pools())}

    @router.get("/api/cpa/pools/{pool_id}/files")
    async def cpa_pool_files(pool_id: str, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        pool = cpa_config.get_pool(pool_id)
        if pool is None:
            raise HTTPException(status_code=404, detail={"error": "pool not found"})
        return {"pool_id": pool_id, "files": await run_in_threadpool(list_remote_files, pool)}

    @router.post("/api/cpa/pools/{pool_id}/import")
    async def cpa_pool_import(pool_id: str, body: CPAImportRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        pool = cpa_config.get_pool(pool_id)
        if pool is None:
            raise HTTPException(status_code=404, detail={"error": "pool not found"})
        try:
            target_group_id = _target_account_group_id(body.target_group_id)
            job = cpa_import_service.start_import(
                pool,
                body.names,
                target_group_id=target_group_id,
            )
        except RemoteImportJobConflictError as exc:
            raise HTTPException(status_code=409, detail={"error": str(exc)}) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        return {"import_job": job}

    @router.get("/api/cpa/pools/{pool_id}/import")
    async def cpa_pool_import_progress(pool_id: str, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        pool = cpa_config.get_pool(pool_id)
        if pool is None:
            raise HTTPException(status_code=404, detail={"error": "pool not found"})
        return {"import_job": pool.get("import_job")}

    @router.get("/api/sub2api/servers")
    async def list_sub2api_servers(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return {"servers": sanitize_sub2api_servers(sub2api_config.list_servers())}

    @router.post("/api/sub2api/servers")
    async def create_sub2api_server(body: Sub2APIServerCreateRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        if not body.base_url.strip():
            raise HTTPException(status_code=400, detail={"error": "base_url is required"})
        has_login = body.email.strip() and body.password.strip()
        has_api_key = bool(body.api_key.strip())
        if not has_login and not has_api_key:
            raise HTTPException(status_code=400, detail={"error": "email+password or api_key is required"})
        server = sub2api_config.add_server(
            name=body.name,
            base_url=body.base_url,
            email=body.email,
            password=body.password,
            api_key=body.api_key,
            group_id=body.group_id,
        )
        return {"server": sanitize_sub2api_server(server), "servers": sanitize_sub2api_servers(sub2api_config.list_servers())}

    @router.post("/api/sub2api/servers/{server_id}")
    async def update_sub2api_server(server_id: str, body: Sub2APIServerUpdateRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        try:
            server = sub2api_config.update_server(server_id, body.model_dump(exclude_none=True))
        except ValueError as exc:
            raise HTTPException(
                status_code=409,
                detail={"error": "Sub2API import job is active"},
            ) from exc
        if server is None:
            raise HTTPException(status_code=404, detail={"error": "server not found"})
        return {"server": sanitize_sub2api_server(server), "servers": sanitize_sub2api_servers(sub2api_config.list_servers())}

    @router.delete("/api/sub2api/servers/{server_id}")
    async def delete_sub2api_server(server_id: str, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        try:
            deleted = sub2api_config.delete_server(server_id)
        except ValueError as exc:
            raise HTTPException(
                status_code=409,
                detail={"error": "Sub2API import job is active"},
            ) from exc
        if not deleted:
            raise HTTPException(status_code=404, detail={"error": "server not found"})
        return {"servers": sanitize_sub2api_servers(sub2api_config.list_servers())}

    @router.get("/api/sub2api/servers/{server_id}/groups")
    async def sub2api_server_groups(server_id: str, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        server = sub2api_config.get_server(server_id)
        if server is None:
            raise HTTPException(status_code=404, detail={"error": "server not found"})
        try:
            groups = await run_in_threadpool(sub2api_list_remote_groups, server)
        except Exception as exc:
            raise HTTPException(status_code=502, detail={"error": str(exc)}) from exc
        return {"server_id": server_id, "groups": groups}

    @router.get("/api/sub2api/servers/{server_id}/accounts")
    async def sub2api_server_accounts(
        server_id: str,
        group_id: str | None = Query(default=None),
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        server = sub2api_config.get_server(server_id)
        if server is None:
            raise HTTPException(status_code=404, detail={"error": "server not found"})
        if group_id is not None:
            server = {**server, "group_id": group_id}
        try:
            accounts = await run_in_threadpool(sub2api_list_remote_accounts, server)
        except Exception as exc:
            raise HTTPException(status_code=502, detail={"error": str(exc)}) from exc
        return {"server_id": server_id, "accounts": accounts}

    @router.post("/api/sub2api/servers/{server_id}/import")
    async def sub2api_server_import(server_id: str, body: Sub2APIImportRequest, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        server = sub2api_config.get_server(server_id)
        if server is None:
            raise HTTPException(status_code=404, detail={"error": "server not found"})
        try:
            job = sub2api_import_service.start_import(
                server,
                body.account_ids,
                group_bindings=[binding.model_dump() for binding in body.group_bindings],
                create_account_groups=body.create_account_groups,
                target_group_id=_target_account_group_id(body.target_group_id),
            )
        except RemoteImportJobConflictError as exc:
            raise HTTPException(status_code=409, detail={"error": str(exc)}) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        return {"import_job": job}

    @router.get("/api/sub2api/servers/{server_id}/import")
    async def sub2api_server_import_progress(server_id: str, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        server = sub2api_config.get_server(server_id)
        if server is None:
            raise HTTPException(status_code=404, detail={"error": "server not found"})
        return {"import_job": server.get("import_job")}

    return router
