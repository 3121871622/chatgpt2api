"""G07 phase 1: persistent asynchronous creative image-generation tasks.

Only ``image.generate`` is supported in this phase.  The actual generation
still runs through ``api.user_workshop.run_workshop_generate_core`` so the
sync endpoint and task worker share catalog validation, LoggedCall billing,
content review, channel dispatch and best-effort asset capture.

Workers run in a small process-local thread pool.  A DB row is written before
work is scheduled and every state transition is persisted; tasks left
queued/running by a previous process are failed with a retryable interruption
error the next time this service is initialized or queried.
"""
from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import os
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from services.application_database import initialize_application_database
from services.storage.creative_task_model import CreativeTaskModel
from utils.log import logger
from utils.timezone import beijing_now_str

TASK_KIND_IMAGE_GENERATE = "image.generate"
TASK_STATUS_QUEUED = "queued"
TASK_STATUS_RUNNING = "running"
TASK_STATUS_SUCCEEDED = "succeeded"
TASK_STATUS_FAILED = "failed"
TASK_STATUSES = (
    TASK_STATUS_QUEUED,
    TASK_STATUS_RUNNING,
    TASK_STATUS_SUCCEEDED,
    TASK_STATUS_FAILED,
)
UNFINISHED_TASK_STATUSES = (TASK_STATUS_QUEUED, TASK_STATUS_RUNNING)

TASK_STALE_ERROR = "服务重启，任务中断，可重试"
TASK_STALE_ERROR_CODE = "task_interrupted"
TASK_INTERNAL_ERROR = "任务执行异常，请稍后重试"
TASK_INTERNAL_ERROR_CODE = "task_worker_failed"
TASK_INVALID_RESULT_ERROR = "任务返回结果格式异常，请稍后重试"
TASK_INVALID_RESULT_CODE = "task_invalid_result"

# Keep request/result JSON comfortably under the 1 MB budget.
MAX_TASK_REQUEST_BYTES = 900_000
MAX_TASK_RESULT_BYTES = 900_000
TASK_SUMMARY_PROMPT_CHARS = 200
MAX_TASK_RESULT_URL_LENGTH = 4096
DEFAULT_MAX_CONCURRENT_TASKS = 2
CLIENT_REQUEST_ID_MIN_LENGTH = 8
CLIENT_REQUEST_ID_MAX_LENGTH = 128
_CLIENT_REQUEST_ID_RE = re.compile(
    rf"[A-Za-z0-9._:-]{{{CLIENT_REQUEST_ID_MIN_LENGTH},{CLIENT_REQUEST_ID_MAX_LENGTH}}}"
)
# Namespace for the deterministic task id derived from (owner, client_request_id).
# The pair is JSON-encoded so delimiter characters in either value can never
# make two different pairs hash to the same uuid5 name.
_CLIENT_TASK_ID_NAMESPACE = uuid.uuid5(
    uuid.NAMESPACE_URL, "qingmeng.canvas-mcp.client_request_id"
)

_TASK_ERROR_MESSAGES = {
    "insufficient_balance": "余额不足，请充值后重试",
    "model_not_found": "模型不存在或已下架",
    "model_disabled": "该模型已停用",
    "model_not_in_group": "当前分组不可使用该模型",
    "model_not_available": "该模型暂无可用渠道，请稍后重试",
    "operation_not_supported": "该模型不支持图片生成",
    "upstream_auth_error": "上游渠道认证异常，请稍后重试",
    "upstream_rate_limited": "上游渠道繁忙，请稍后重试",
    "upstream_timeout": "生成超时，请稍后重试",
    "upstream_error": "上游生成失败，请稍后重试",
    "upstream_unavailable": "上游服务暂时不可用，请稍后重试",
    "upstream_connection_timeout": "生成超时，请稍后重试",
    "upstream_connection_failed": "无法连接上游服务，请稍后重试",
    "upstream_media_fetch_failed": "图片获取失败，请稍后重试",
    "upstream_media_store_failed": "图片保存失败，请稍后重试",
    "image_download_failed": "图片下载失败，请稍后重试",
    "no_image_generated": "模型没有返回图片，请稍后重试",
    "content_policy_violation": "内容未通过审核，请修改提示词后重试",
    "image_quota_exhausted": "图片额度不足，请稍后重试",
    "image_payload_too_large": "请求内容过大，请精简后重试",
    "server_busy": "服务繁忙，请稍后重试",
    "auth_invalid": "上游渠道认证异常，请稍后重试",
    "internal_error": TASK_INTERNAL_ERROR,
    TASK_INTERNAL_ERROR_CODE: TASK_INTERNAL_ERROR,
    TASK_INVALID_RESULT_CODE: TASK_INVALID_RESULT_ERROR,
}

_TASK_STATUS_ERRORS = {
    400: "请求参数无效，请修改后重试",
    401: "登录已失效，请重新登录",
    402: "余额不足，请充值后重试",
    403: "当前账号无权执行该任务",
    404: "模型或资源不可用",
    409: "模型暂不可用，请稍后重试",
    422: "当前模型不支持该操作",
    429: "请求过于频繁，请稍后重试",
    502: "上游生成失败，请稍后重试",
    503: "服务繁忙，请稍后重试",
    504: "生成超时，请稍后重试",
}


class CreativeTaskError(ValueError):
    """Base error for task endpoint/service validation (safe user message)."""

    def __init__(self, message: str, *, code: str = "task_error", status_code: int = 400):
        super().__init__(message)
        self.code = str(code or "task_error")
        self.status_code = int(status_code)


class CreativeTaskNotFoundError(CreativeTaskError):
    def __init__(self, message: str = "任务不存在"):
        super().__init__(message, code="task_not_found", status_code=404)


class CreativeTaskStateError(CreativeTaskError):
    def __init__(self, message: str = "只有失败的任务可以重试"):
        super().__init__(message, code="task_not_retryable", status_code=400)


def _now() -> str:
    return beijing_now_str()


def _clean_user_id(value: object) -> str:
    uid = str(value or "").strip()
    if not uid or len(uid) > 64 or any(ord(char) < 32 for char in uid):
        raise CreativeTaskError("用户标识无效", code="invalid_user")
    return uid


def validate_client_request_id(value: object) -> str | None:
    """Validate the optional caller-supplied idempotency key.

    ``None`` means the caller did not use an idempotency key.  The allowed
    alphabet is deliberately tiny: the key is stored in the task request JSON
    and never needs whitespace, slashes or other free-form characters.
    """
    if value is None:
        return None
    if not isinstance(value, str) or not _CLIENT_REQUEST_ID_RE.fullmatch(value):
        raise CreativeTaskError(
            f"client_request_id 必须是 {CLIENT_REQUEST_ID_MIN_LENGTH}-"
            f"{CLIENT_REQUEST_ID_MAX_LENGTH} 个字符，且只能包含字母、数字和 . _ : - 字符",
            code="invalid_task_request",
        )
    return value


def _json_dict(raw: object) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(str(raw or "{}"))
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _json_value(raw: object) -> Any:
    try:
        return json.loads(str(raw or ""))
    except (TypeError, ValueError):
        return None


def _normalize_request(request: object) -> dict[str, Any]:
    if not isinstance(request, dict):
        raise CreativeTaskError("任务参数无效", code="invalid_task_request")
    model = str(request.get("model") or "gpt-image-2").strip()
    if not model or model == "auto":
        model = "gpt-image-2"
    prompt = str(request.get("prompt") or "").strip()
    if not prompt:
        raise CreativeTaskError("请输入提示词", code="invalid_task_request")
    try:
        n = int(request.get("n") or 1)
    except (TypeError, ValueError):
        raise CreativeTaskError("生成数量必须是 1 到 4 的整数", code="invalid_task_request") from None
    if n < 1 or n > 4:
        raise CreativeTaskError("生成数量必须是 1 到 4 的整数", code="invalid_task_request")
    size = request.get("size")
    if size is not None:
        size = str(size).strip()
        if len(size) > 64:
            raise CreativeTaskError("尺寸参数过长", code="invalid_task_request")
        size = size or None
    quality = str(request.get("quality") or "auto").strip()
    if len(quality) > 16:
        raise CreativeTaskError("质量参数过长", code="invalid_task_request")
    quality = quality or "auto"
    base_url = str(request.get("base_url") or "").strip()
    if len(base_url) > 2000:
        raise CreativeTaskError("base_url 过长", code="invalid_task_request")
    client_request_id = validate_client_request_id(request.get("client_request_id"))
    normalized = {
        "model": model,
        "prompt": prompt,
        "n": n,
        "size": size,
        "quality": quality,
        "base_url": base_url,
    }
    if client_request_id is not None:
        normalized["client_request_id"] = client_request_id
    return normalized


def _request_fingerprint(request: dict[str, Any]) -> str:
    canonical = {
        "model": request.get("model"),
        "prompt": request.get("prompt"),
        "n": request.get("n"),
        "size": request.get("size"),
        "quality": request.get("quality"),
    }
    raw = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _client_task_id(uid: str, client_request_id: str) -> str:
    """Deterministic task id for one owner's idempotency key.

    Using the primary key as the uniqueness anchor (instead of a JSON scan)
    keeps the lookup working on SQLite and PostgreSQL alike, and makes a
    concurrent first-time submit across processes collapse on IntegrityError.
    """
    name = json.dumps([uid, client_request_id], ensure_ascii=False, separators=(",", ":"))
    return uuid.uuid5(_CLIENT_TASK_ID_NAMESPACE, name).hex


def _client_request_aliases(request: dict[str, Any]) -> list[str]:
    """Unique alias ids coalesced onto a task's request JSON."""
    raw = request.get("client_request_ids")
    if not isinstance(raw, list):
        return []
    aliases: list[str] = []
    for item in raw:
        if isinstance(item, str) and item and item not in aliases:
            aliases.append(item)
    return aliases


def _request_binds_client_request_id(request: dict[str, Any], request_id: str) -> bool:
    return (
        request.get("client_request_id") == request_id
        or request_id in _client_request_aliases(request)
    )


def is_public_task_result_url(value: object) -> bool:
    """Only local /images/ or absolute http(s) URLs are exposed from results."""
    if not isinstance(value, str):
        return False
    candidate = value.strip()
    if not candidate or len(candidate) > MAX_TASK_RESULT_URL_LENGTH:
        return False
    if candidate.startswith("/images/"):
        return True
    try:
        parsed = urlsplit(candidate)
    except ValueError:
        return False
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def task_result_image_urls(result: object) -> list[str]:
    """Ordered, de-duplicated public image URLs from one stored task result.

    The lightweight list path keeps only this URL list and discards the parsed
    result.  ``user_canvas_mcp_service._image_result_urls`` delegates here so
    list items and detail views keep the exact same URL projection.
    """
    if not isinstance(result, dict):
        return []
    raw_items: list[object] = []
    data = result.get("data")
    if isinstance(data, dict):
        raw_items.append(data)
    elif isinstance(data, list):
        raw_items.extend(data)
    for key in ("images", "urls"):
        value = result.get(key)
        if isinstance(value, (str, dict)):
            raw_items.append(value)
        elif isinstance(value, list):
            raw_items.extend(value)
    if isinstance(result.get("url"), str):
        raw_items.append(result["url"])

    urls: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        if isinstance(item, str):
            raw = item
        elif isinstance(item, dict):
            raw = item.get("url")
        else:
            continue
        if not isinstance(raw, str):
            continue
        candidate = raw.strip()
        if candidate in seen or not is_public_task_result_url(candidate):
            continue
        seen.add(candidate)
        urls.append(candidate)
    return urls


def _inflight_task_select(uid: str, request_key: str, *, for_update: bool = False) -> Any:
    """Select the matching in-flight task, optionally locking its row.

    ``with_for_update`` is a no-op on SQLite and takes a row lock on
    PostgreSQL.  It is only requested when a caller-supplied client_request_id
    may be appended to ``request_json``, so the alias read-modify-write is
    atomic across workers sharing a PostgreSQL database.  ``populate_existing``
    refreshes an identity-mapped row with the latest committed request_json
    once the lock is granted (otherwise a stale pre-wait copy could overwrite
    another worker's alias).
    """
    stmt = (
        select(CreativeTaskModel)
        .where(
            CreativeTaskModel.user_id == uid,
            CreativeTaskModel.kind == TASK_KIND_IMAGE_GENERATE,
            CreativeTaskModel.status.in_(UNFINISHED_TASK_STATUSES),
            CreativeTaskModel.request_key == request_key,
        )
        .order_by(CreativeTaskModel.created_ns.desc())
        .limit(1)
    )
    if for_update:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return stmt


def _public_task(row: CreativeTaskModel) -> dict[str, Any]:
    request = _json_dict(row.request_json)
    result = _json_value(row.result_json) if str(row.result_json or "") else None
    return {
        "id": str(row.id),
        "kind": str(row.kind or TASK_KIND_IMAGE_GENERATE),
        "status": str(row.status or ""),
        "model": str(request.get("model") or ""),
        "prompt": str(request.get("prompt") or ""),
        "created_at": str(row.created_at or ""),
        "updated_at": str(row.updated_at or ""),
        "started_at": str(row.started_at or ""),
        "finished_at": str(row.finished_at or ""),
        "result": result,
        "error": str(row.error or ""),
        "error_code": str(row.error_code or ""),
        "call_id": str(row.call_id or ""),
        "retryable": str(row.status or "") == TASK_STATUS_FAILED,
        "retry_of": str(row.retry_of or ""),
        "request": {
            "model": str(request.get("model") or ""),
            "prompt": str(request.get("prompt") or ""),
            "n": int(request.get("n") or 1),
            "size": request.get("size") or None,
            "quality": str(request.get("quality") or "auto"),
        },
    }


def _json_bytes(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _strip_b64(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _strip_b64(item)
            for key, item in value.items()
            if key not in {"b64_json", "b64"}
        }
    if isinstance(value, list):
        return [_strip_b64(item) for item in value]
    return value


def compact_task_result(result: Any) -> Any:
    """Keep normal generate JSON identical, but bound accidental huge payloads.

    ``generate`` requests url responses, yet some providers also return a large
    ``b64_json`` copy.  If the full result is over budget we first drop such
    redundant base64 fields; only if still too big do we keep a minimal
    created/data(url,width,height,...) shape.  The result remains JSON and
    keeps the local ``data[].url`` needed by the frontend.
    """
    try:
        if _json_bytes(result) <= MAX_TASK_RESULT_BYTES:
            return result
    except (TypeError, ValueError):
        raise CreativeTaskError(TASK_INVALID_RESULT_ERROR, code=TASK_INVALID_RESULT_CODE) from None
    if not isinstance(result, dict):
        raise CreativeTaskError(TASK_INVALID_RESULT_ERROR, code=TASK_INVALID_RESULT_CODE)

    stripped = _strip_b64(result)
    if _json_bytes(stripped) <= MAX_TASK_RESULT_BYTES:
        return stripped

    data = result.get("data")
    minimal_items: list[dict[str, Any]] = []
    if isinstance(data, list):
        for item in data[:16]:
            if isinstance(item, dict):
                entry = {
                    key: item.get(key)
                    for key in ("url", "width", "height", "content_type", "mime_type", "model")
                    if key in item
                }
                entry["url"] = str(entry.get("url") or "")[:2000]
                if "revised_prompt" in item:
                    entry["revised_prompt"] = str(item.get("revised_prompt") or "")[:200]
                minimal_items.append(entry)
            elif isinstance(item, str):
                minimal_items.append({"url": item[:2000]})
    minimal: dict[str, Any] = {
        key: result.get(key) for key in ("created", "object", "usage") if key in result
    }
    minimal["data"] = minimal_items
    if _json_bytes(minimal) <= MAX_TASK_RESULT_BYTES:
        return minimal
    minimal["data"] = minimal_items[:1]
    minimal.pop("usage", None)
    if _json_bytes(minimal) <= MAX_TASK_RESULT_BYTES:
        return minimal
    return {"data": [{"url": str(minimal_items[0].get("url") or "")[:2000]}] if minimal_items else []}


def _task_error(exc: BaseException) -> tuple[str, str]:
    """Map worker exceptions to a safe Chinese message + stable code.

    Raw exception strings are deliberately not exposed: they may contain
    upstream bodies, prompt fragments or stack details.  Known HTTP error
    codes get a fixed safe message; status fallback covers the rest.
    """
    from fastapi import HTTPException

    if isinstance(exc, CreativeTaskError):
        return str(exc)[:300] or TASK_INTERNAL_ERROR, str(exc.code or TASK_INTERNAL_ERROR_CODE)[:64]
    if isinstance(exc, HTTPException):
        status = int(getattr(exc, "status_code", 502) or 502)
        detail = exc.detail
        code = ""
        if isinstance(detail, dict):
            raw_code = detail.get("code")
            if isinstance(raw_code, str):
                code = raw_code
            error = detail.get("error")
            if isinstance(error, dict):
                raw_nested_code = error.get("code")
                if not code and isinstance(raw_nested_code, str):
                    code = raw_nested_code
        code = re.sub(r"[^a-zA-Z0-9_.-]+", "_", code).strip("_")[:60]
        if not code:
            code = f"http_{status}"
        message = _TASK_ERROR_MESSAGES.get(code) or _TASK_STATUS_ERRORS.get(status) or "生成失败，请稍后重试"
        return message[:300], code
    return TASK_INTERNAL_ERROR, TASK_INTERNAL_ERROR_CODE


def _task_response_error(result: object) -> tuple[str, str] | None:
    """Extract a safe error from a JSONResponse returned by LoggedCall.run.

    For unexpected handler exceptions LoggedCall.run returns a JSONResponse
    (the sync route passes it through as-is).  The task worker must persist a
    failed task instead of treating that response as an image result.  Only
    the machine code and status are retained; the response message/body is
    never copied into the task row.
    """
    try:
        status = int(getattr(result, "status_code", 0) or 0)
    except (TypeError, ValueError):
        return None
    if status <= 0:
        return None
    body = getattr(result, "body", None)
    data: Any = None
    if isinstance(body, (bytes, bytearray)):
        try:
            data = json.loads(bytes(body).decode("utf-8", "replace"))
        except (TypeError, ValueError):
            data = None
    elif isinstance(body, str):
        try:
            data = json.loads(body)
        except (TypeError, ValueError):
            data = None
    raw_code = ""
    if isinstance(data, dict):
        error = data.get("error")
        if isinstance(error, dict):
            raw_code = str(error.get("code") or "")
        elif isinstance(error, str):
            raw_code = error
    code = re.sub(r"[^a-zA-Z0-9_.-]+", "_", raw_code).strip("_")[:60]
    if code:
        message = _TASK_ERROR_MESSAGES.get(code) or _TASK_STATUS_ERRORS.get(status) or "生成失败，请稍后重试"
    else:
        message = _TASK_STATUS_ERRORS.get(status) or "生成失败，请稍后重试"
        code = f"http_{status}"
    return message[:300], code


class CreativeTaskService:
    def __init__(
        self,
        *,
        database_url: str | None = None,
        session_factory: Any = None,
        max_workers: int | None = None,
    ) -> None:
        if database_url is not None and session_factory is not None:
            raise ValueError("provide database_url or session_factory, not both")
        self._database_url = database_url
        self._session_factory = session_factory
        self._session_maker = None
        self._schema_ready: set[str] = set()
        self._schema_lock = threading.Lock()
        if database_url:
            engine = initialize_application_database(database_url)
            self._session_maker = sessionmaker(bind=engine, expire_on_commit=False)
        if max_workers is None:
            try:
                max_workers = int(os.getenv("QINGMENG_CREATIVE_TASK_WORKERS", str(DEFAULT_MAX_CONCURRENT_TASKS)))
            except (TypeError, ValueError):
                max_workers = DEFAULT_MAX_CONCURRENT_TASKS
        self.max_workers = max(1, int(max_workers or DEFAULT_MAX_CONCURRENT_TASKS))
        self._lock = threading.RLock()
        self._active_ids: set[str] = set()
        self._executor: ThreadPoolExecutor | None = None
        self._executor_lock = threading.Lock()

    # --------------------------------------------------------------- session
    def _session(self):
        if self._session_maker is not None:
            return self._session_maker()
        if self._session_factory is not None:
            return self._session_factory()
        import services.user_billing_service as billing_module

        billing = billing_module.user_billing_service
        database_url = str(getattr(billing, "database_url", "") or "")
        if database_url and database_url not in self._schema_ready:
            with self._schema_lock:
                if database_url not in self._schema_ready:
                    initialize_application_database(database_url)
                    self._schema_ready.add(database_url)
        return billing.Session()

    # ------------------------------------------------------------ public read
    def list_tasks(
        self,
        user_id: object,
        *,
        limit: int = 20,
        offset: int = 0,
        status: str = "",
    ) -> dict[str, Any]:
        uid = _clean_user_id(user_id)
        try:
            limit_value = int(limit)
            offset_value = int(offset)
        except (TypeError, ValueError):
            raise CreativeTaskError("分页参数无效", code="invalid_pagination") from None
        if limit_value < 1 or limit_value > 100:
            raise CreativeTaskError("limit 必须在 1-100 之间", code="invalid_pagination")
        if offset_value < 0:
            raise CreativeTaskError("offset 不能为负数", code="invalid_pagination")
        status_value = str(status or "").strip().lower()
        if status_value and status_value not in TASK_STATUSES:
            raise CreativeTaskError("任务状态筛选无效", code="invalid_task_status")
        with self._lock:
            self._recover_stale_locked()
            with self._session() as db:
                condition = [CreativeTaskModel.user_id == uid]
                if status_value:
                    condition.append(CreativeTaskModel.status == status_value)
                total = int(
                    db.execute(
                        select(func.count()).select_from(CreativeTaskModel).where(*condition)
                    ).scalar()
                    or 0
                )
                rows = db.execute(
                    select(CreativeTaskModel)
                    .where(*condition)
                    .order_by(CreativeTaskModel.created_ns.desc(), CreativeTaskModel.id.desc())
                    .limit(limit_value)
                    .offset(offset_value)
                ).scalars().all()
                items = [_public_task(row) for row in rows]
        return {"items": items, "total": total, "limit": limit_value, "offset": offset_value}

    def list_task_summaries(
        self,
        user_id: object,
        *,
        limit: int = 20,
        offset: int = 0,
        status: str = "",
    ) -> dict[str, Any]:
        """Lightweight page for list views; never loads whole task rows.

        Only summary columns are selected.  The result JSON needed for
        ``image_urls`` is read in a separate narrow query, streamed row by row
        and reduced to the URL list immediately, so a page of large results
        is never held in memory at once.  ``prompt`` is cut to
        ``TASK_SUMMARY_PROMPT_CHARS`` and flagged with ``prompt_truncated``;
        ``get_task`` remains the source for the full prompt and result.
        """
        uid = _clean_user_id(user_id)
        try:
            limit_value = int(limit)
            offset_value = int(offset)
        except (TypeError, ValueError):
            raise CreativeTaskError("分页参数无效", code="invalid_pagination") from None
        if limit_value < 1 or limit_value > 100:
            raise CreativeTaskError("limit 必须在 1-100 之间", code="invalid_pagination")
        if offset_value < 0:
            raise CreativeTaskError("offset 不能为负数", code="invalid_pagination")
        status_value = str(status or "").strip().lower()
        if status_value and status_value not in TASK_STATUSES:
            raise CreativeTaskError("任务状态筛选无效", code="invalid_task_status")

        with self._lock:
            self._recover_stale_locked()
            with self._session() as db:
                condition = [CreativeTaskModel.user_id == uid]
                if status_value:
                    condition.append(CreativeTaskModel.status == status_value)
                total = int(
                    db.execute(
                        select(func.count()).select_from(CreativeTaskModel).where(*condition)
                    ).scalar()
                    or 0
                )
                rows = db.execute(
                    select(
                        CreativeTaskModel.id,
                        CreativeTaskModel.kind,
                        CreativeTaskModel.status,
                        CreativeTaskModel.request_json,
                        CreativeTaskModel.error,
                        CreativeTaskModel.error_code,
                        CreativeTaskModel.created_at,
                        CreativeTaskModel.updated_at,
                        CreativeTaskModel.started_at,
                        CreativeTaskModel.finished_at,
                    )
                    .where(*condition)
                    .order_by(
                        CreativeTaskModel.created_ns.desc(),
                        CreativeTaskModel.id.desc(),
                    )
                    .limit(limit_value)
                    .offset(offset_value)
                ).all()
                items: list[dict[str, Any]] = []
                for row in rows:
                    request = _json_dict(row.request_json)
                    prompt = str(request.get("prompt") or "")
                    try:
                        n = int(request.get("n") or 1)
                    except (TypeError, ValueError):
                        n = 1
                    items.append({
                        "id": str(row.id),
                        "kind": str(row.kind or TASK_KIND_IMAGE_GENERATE),
                        "status": str(row.status or ""),
                        "model": str(request.get("model") or ""),
                        "prompt": prompt[:TASK_SUMMARY_PROMPT_CHARS],
                        "prompt_truncated": len(prompt) > TASK_SUMMARY_PROMPT_CHARS,
                        "n": n,
                        "size": request.get("size") or None,
                        "quality": str(request.get("quality") or "auto"),
                        "image_urls": [],
                        "error": str(row.error or ""),
                        "error_code": str(row.error_code or ""),
                        "retryable": str(row.status or "") == TASK_STATUS_FAILED,
                        "created_at": str(row.created_at or ""),
                        "updated_at": str(row.updated_at or ""),
                        "started_at": str(row.started_at or ""),
                        "finished_at": str(row.finished_at or ""),
                    })
                if items:
                    urls_by_id = self._task_summary_image_urls(
                        db, uid, [item["id"] for item in items]
                    )
                    for item in items:
                        item["image_urls"] = urls_by_id.get(item["id"], [])
        return {
            "items": items,
            "total": total,
            "limit": limit_value,
            "offset": offset_value,
        }

    @staticmethod
    def _task_summary_image_urls(
        db: Any, uid: str, task_ids: list[str]
    ) -> dict[str, list[str]]:
        """Read only (id, result_json) for the page, stream, reduce to URLs."""
        urls_by_id: dict[str, list[str]] = {}
        if not task_ids:
            return urls_by_id
        stmt = (
            select(CreativeTaskModel.id, CreativeTaskModel.result_json)
            .where(
                CreativeTaskModel.user_id == uid,
                CreativeTaskModel.id.in_(task_ids),
            )
            .execution_options(yield_per=1)
        )
        for row in db.execute(stmt):
            raw = row.result_json
            if not raw:
                continue
            urls = task_result_image_urls(_json_value(raw))
            if urls:
                urls_by_id[str(row.id)] = urls
        return urls_by_id

    def get_task(self, user_id: object, task_id: object) -> dict[str, Any] | None:
        uid = _clean_user_id(user_id)
        tid = str(task_id or "").strip()
        if not tid or len(tid) > 64:
            return None
        with self._lock:
            self._recover_stale_locked()
            with self._session() as db:
                row = db.get(CreativeTaskModel, tid)
                if row is None or str(row.user_id or "") != uid:
                    return None
                return _public_task(row)

    def get_task_by_client_request_id(
        self, user_id: object, client_request_id: object
    ) -> dict[str, Any] | None:
        """Owner-scoped lookup of the task bound to a client idempotency key.

        The deterministic primary-key fast path covers ordinary submissions;
        ids that coalesced onto an in-flight task are found by the alias
        fallback in its request JSON.
        """
        uid = _clean_user_id(user_id)
        request_id = validate_client_request_id(client_request_id)
        if request_id is None:
            return None
        with self._lock:
            self._recover_stale_locked()
            with self._session() as db:
                row = db.get(CreativeTaskModel, _client_task_id(uid, request_id))
                if row is not None and str(row.user_id or "") == uid:
                    return _public_task(row)
                alias_row = self._find_task_by_client_request_alias(db, uid, request_id)
                if alias_row is None:
                    return None
                return _public_task(alias_row)

    @staticmethod
    def _find_task_by_client_request_alias(
        db: Any,
        uid: str,
        request_id: str,
        *,
        for_update: bool = False,
    ) -> CreativeTaskModel | None:
        """Fallback for ids coalesced onto another task's request JSON.

        Runs only after the deterministic primary-key lookup missed.  SQL is
        just a prefilter (escaped LIKE over the same owner's rows); the parsed
        request JSON must bind the id exactly, so LIKE wildcards such as ``_``
        or quoted id text inside a prompt can never produce a false match.
        ``for_update`` is used by ``create_task`` (the path that may write an
        alias) so a concurrent alias commit is seen after the row lock grant;
        read-only lookups leave it False.
        """
        needle = json.dumps(request_id)  # includes quotes; ids cannot contain quotes
        stmt = (
            select(CreativeTaskModel)
            .where(
                CreativeTaskModel.user_id == uid,
                CreativeTaskModel.request_json.contains(needle, autoescape=True),
            )
            .order_by(CreativeTaskModel.created_ns.asc())
        )
        if for_update:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        candidates = db.execute(stmt).scalars().all()
        for candidate in candidates:
            if _request_binds_client_request_id(
                _json_dict(candidate.request_json), request_id
            ):
                return candidate
        return None

    @staticmethod
    def _bind_client_request_alias(
        db: Any, row: CreativeTaskModel, request_id: str
    ) -> bool:
        """Attach a coalesced id to an in-flight task without changing status.

        The original ``client_request_id`` (if any) is preserved; aliases live
        in ``client_request_ids``.  Callers in ``create_task`` hold the
        ``with_for_update`` row lock from ``_inflight_task_select`` so
        concurrent workers on PostgreSQL serialize their read-modify-write.
        Returns True when request_json was changed.
        """
        request = _json_dict(row.request_json)
        if _request_binds_client_request_id(request, request_id):
            return False
        aliases = _client_request_aliases(request)
        aliases.append(request_id)
        request["client_request_ids"] = aliases
        updated = json.dumps(request, ensure_ascii=False, separators=(",", ":"))
        if len(updated.encode("utf-8")) > MAX_TASK_REQUEST_BYTES:
            raise CreativeTaskError(
                "任务请求过大，请精简提示词后重试", code="task_request_too_large"
            )
        row.request_json = updated
        db.commit()
        return True

    # ----------------------------------------------------------- public write
    def create_task(self, user_id: object, request: object) -> tuple[dict[str, Any], bool]:
        """Create a queued task and schedule it; returns (task, created).

        A matching queued/running task for the same owner is coalesced (same
        model/prompt/n/size/quality) so a double-click while a generation is
        in flight does not create a second billable run.  Once the task is
        terminal, sending the same body again is a new explicit request.

        An optional ``client_request_id`` in the request is a durable
        per-owner idempotency key.  It is stored in the task request JSON and
        resolves to a deterministic task id, so replaying the same key after
        any status (queued/running/succeeded/failed) returns the original row
        with ``created=False`` without creating another billable task.  A
        different key with the same body still follows the in-flight
        coalescing above, and is recorded as an alias on the coalesced task
        so replaying that key after a terminal state also returns that row.
        """
        uid = _clean_user_id(user_id)
        normalized = _normalize_request(request)
        client_request_id = str(normalized.get("client_request_id") or "")
        request_json = json.dumps(normalized, ensure_ascii=False, separators=(",", ":"))
        if len(request_json.encode("utf-8")) > MAX_TASK_REQUEST_BYTES:
            raise CreativeTaskError("任务请求过大，请精简提示词后重试", code="task_request_too_large")
        request_key = _request_fingerprint(normalized)
        client_task_id = _client_task_id(uid, client_request_id) if client_request_id else ""
        with self._lock:
            self._recover_stale_locked()
            with self._session() as db:
                if client_task_id:
                    existing_by_client_id = db.get(CreativeTaskModel, client_task_id)
                    if existing_by_client_id is not None:
                        if str(existing_by_client_id.user_id or "") == uid:
                            return _public_task(existing_by_client_id), False
                        # A uuid5 collision with another owner's row must never
                        # leak that row or overwrite it.
                        raise CreativeTaskError(
                            "client_request_id 已被占用，请更换后重试",
                            code="client_request_id_conflict",
                            status_code=409,
                        )
                if client_request_id:
                    # The id may have coalesced onto an earlier in-flight task
                    # and now live only as an alias there.
                    alias_row = self._find_task_by_client_request_alias(
                        db, uid, client_request_id, for_update=True
                    )
                    if alias_row is not None:
                        return _public_task(alias_row), False
                # Only the coalescing path that may append an alias needs the
                # row lock; an id-less request never mutates request_json.
                existing = db.execute(
                    _inflight_task_select(
                        uid, request_key, for_update=bool(client_request_id)
                    )
                ).scalars().first()
                if existing is not None:
                    if client_request_id:
                        # The request coalesced onto an in-flight task.  Bind
                        # the new id to that task so a later replay (including
                        # after a terminal state) still resolves to it.
                        self._bind_client_request_alias(db, existing, client_request_id)
                    return _public_task(existing), False
                now = _now()
                row = CreativeTaskModel(
                    id=client_task_id or uuid.uuid4().hex,
                    user_id=uid,
                    kind=TASK_KIND_IMAGE_GENERATE,
                    status=TASK_STATUS_QUEUED,
                    request_json=request_json,
                    request_key=request_key,
                    call_id=uuid.uuid4().hex[:16],
                    created_ns=time.time_ns(),
                    created_at=now,
                    updated_at=now,
                )
                db.add(row)
                try:
                    db.commit()
                except IntegrityError:
                    db.rollback()
                    if client_task_id:
                        concurrent = db.get(CreativeTaskModel, client_task_id)
                        if concurrent is not None and str(concurrent.user_id or "") == uid:
                            return _public_task(concurrent), False
                    raise
                db.refresh(row)
                task = _public_task(row)
            scheduled = self._schedule_locked(task["id"])
            if not scheduled:
                task = self.get_task(uid, task["id"]) or task
            return task, True

    def retry_task(
        self,
        user_id: object,
        task_id: object,
        *,
        base_url: str = "",
    ) -> tuple[dict[str, Any], bool]:
        """Create one retry child for a failed task (idempotent on repeat clicks)."""
        uid = _clean_user_id(user_id)
        tid = str(task_id or "").strip()
        if not tid or len(tid) > 64:
            raise CreativeTaskNotFoundError()
        with self._lock:
            self._recover_stale_locked()
            with self._session() as db:
                row = db.get(CreativeTaskModel, tid)
                if row is None or str(row.user_id or "") != uid:
                    raise CreativeTaskNotFoundError()
                if str(row.status or "") != TASK_STATUS_FAILED:
                    raise CreativeTaskStateError()
                child = db.execute(
                    select(CreativeTaskModel).where(CreativeTaskModel.retry_of == tid)
                ).scalars().first()
                if child is not None:
                    return _public_task(child), False
                request = _json_dict(row.request_json)
                # A retry child is a new task: the original client idempotency
                # key/aliases stay with the original row and must not be
                # re-attached.
                request.pop("client_request_id", None)
                request.pop("client_request_ids", None)
                request["base_url"] = str(base_url or request.get("base_url") or "")
                normalized = _normalize_request(request)
                request_json = json.dumps(normalized, ensure_ascii=False, separators=(",", ":"))
                now = _now()
                child_row = CreativeTaskModel(
                    id=uuid.uuid4().hex,
                    user_id=uid,
                    kind=TASK_KIND_IMAGE_GENERATE,
                    status=TASK_STATUS_QUEUED,
                    request_json=request_json,
                    request_key=_request_fingerprint(normalized),
                    call_id=uuid.uuid4().hex[:16],
                    retry_of=tid,
                    created_ns=time.time_ns(),
                    created_at=now,
                    updated_at=now,
                )
                db.add(child_row)
                try:
                    db.commit()
                except IntegrityError:
                    db.rollback()
                    existing_child = db.execute(
                        select(CreativeTaskModel).where(CreativeTaskModel.retry_of == tid)
                    ).scalars().first()
                    if existing_child is not None:
                        return _public_task(existing_child), False
                    raise
                db.refresh(child_row)
                task = _public_task(child_row)
            scheduled = self._schedule_locked(task["id"])
            if not scheduled:
                task = self.get_task(uid, task["id"]) or task
            return task, True

    # ------------------------------------------------------------ stale state
    def recover_stale_tasks(self) -> int:
        with self._lock:
            return self._recover_stale_locked()

    def shutdown(self, *, wait: bool = True) -> None:
        """Stop the local worker pool (used by tests / graceful embedding)."""
        with self._executor_lock:
            executor = self._executor
            self._executor = None
        if executor is not None:
            executor.shutdown(wait=wait)

    def _recover_stale_locked(self) -> int:
        active = set(self._active_ids)
        with self._session() as db:
            rows = db.execute(
                select(CreativeTaskModel).where(
                    CreativeTaskModel.status.in_(UNFINISHED_TASK_STATUSES)
                )
            ).scalars().all()
            stale = [row for row in rows if str(row.id) not in active]
            if not stale:
                return 0
            now = _now()
            for row in stale:
                row.status = TASK_STATUS_FAILED
                row.error = TASK_STALE_ERROR
                row.error_code = TASK_STALE_ERROR_CODE
                row.updated_at = now
                row.finished_at = now
            db.commit()
        try:
            logger.warning({"event": "creative_task_stale_recovered", "count": len(stale)})
        except Exception:
            pass
        return len(stale)

    # --------------------------------------------------------------- worker
    def _get_executor(self) -> ThreadPoolExecutor:
        with self._executor_lock:
            if self._executor is None:
                self._executor = ThreadPoolExecutor(
                    max_workers=self.max_workers,
                    thread_name_prefix="creative-task",
                )
            return self._executor

    def _schedule_locked(self, task_id: str) -> bool:
        if task_id in self._active_ids:
            return True
        self._active_ids.add(task_id)
        try:
            self._get_executor().submit(self._thread_entry, task_id)
        except Exception as exc:
            self._active_ids.discard(task_id)
            logger.warning({
                "event": "creative_task_schedule_failed",
                "task_id": task_id,
                "error_type": type(exc).__name__,
            })
            try:
                self._mark_failed(task_id, "任务启动失败，请稍后重试", "task_schedule_failed")
            except Exception:
                pass
            return False
        return True

    def _thread_entry(self, task_id: str) -> None:
        try:
            asyncio.run(self._execute_task(task_id))
        except Exception as exc:
            logger.warning({
                "event": "creative_task_worker_failed",
                "task_id": task_id,
                "error_type": type(exc).__name__,
            })
            try:
                self._mark_failed(task_id, TASK_INTERNAL_ERROR, TASK_INTERNAL_ERROR_CODE)
            except Exception:
                pass
        finally:
            with self._lock:
                self._active_ids.discard(task_id)

    async def _execute_task(self, task_id: str) -> None:
        started_at = _now()
        with self._lock:
            with self._session() as db:
                row = db.get(CreativeTaskModel, task_id)
                if row is None or str(row.status or "") != TASK_STATUS_QUEUED:
                    return
                call_id = str(row.call_id or "") or uuid.uuid4().hex[:16]
                row.status = TASK_STATUS_RUNNING
                row.started_at = started_at
                row.updated_at = started_at
                row.call_id = call_id
                request = _json_dict(row.request_json)
                owner_uid = str(row.user_id or "")
                db.commit()
        try:
            from api import user_workshop as workshop_api

            result = workshop_api.run_workshop_generate_core(
                owner_uid=owner_uid,
                model=request.get("model"),
                prompt=request.get("prompt"),
                n=request.get("n") or 1,
                size=request.get("size"),
                quality=request.get("quality") or "auto",
                base_url=str(request.get("base_url") or ""),
                call_id=call_id,
            )
            if inspect.isawaitable(result):
                result = await result
            if not isinstance(result, dict):
                response_error = _task_response_error(result)
                if response_error is not None:
                    message, code = response_error
                    logger.warning({
                        "event": "creative_task_failed",
                        "task_id": task_id,
                        "error_code": code,
                        "error_type": "UpstreamResponse",
                    })
                    self._mark_failed(task_id, message, code)
                    return
                raise CreativeTaskError(TASK_INVALID_RESULT_ERROR, code=TASK_INVALID_RESULT_CODE)
            compacted = compact_task_result(result)
            result_json = json.dumps(compacted, ensure_ascii=False, separators=(",", ":"))
            if len(result_json.encode("utf-8")) > MAX_TASK_RESULT_BYTES:
                raise CreativeTaskError(TASK_INVALID_RESULT_ERROR, code=TASK_INVALID_RESULT_CODE)
        except Exception as exc:
            message, code = _task_error(exc)
            logger.warning({
                "event": "creative_task_failed",
                "task_id": task_id,
                "error_code": code,
                "error_type": type(exc).__name__,
            })
            self._mark_failed(task_id, message, code)
            return
        with self._lock:
            with self._session() as db:
                row = db.get(CreativeTaskModel, task_id)
                if row is None or str(row.status or "") != TASK_STATUS_RUNNING:
                    return
                now = _now()
                row.status = TASK_STATUS_SUCCEEDED
                row.result_json = result_json
                row.error = ""
                row.error_code = ""
                row.finished_at = now
                row.updated_at = now
                db.commit()

    def _mark_failed(self, task_id: str, message: str, error_code: str) -> None:
        with self._lock:
            with self._session() as db:
                row = db.get(CreativeTaskModel, task_id)
                if row is None or str(row.status or "") not in UNFINISHED_TASK_STATUSES:
                    return
                now = _now()
                row.status = TASK_STATUS_FAILED
                row.error = str(message or TASK_INTERNAL_ERROR)[:500]
                row.error_code = str(error_code or TASK_INTERNAL_ERROR_CODE)[:64]
                row.finished_at = now
                row.updated_at = now
                db.commit()


creative_task_service = CreativeTaskService()


__all__ = [
    "CreativeTaskError",
    "CreativeTaskNotFoundError",
    "CreativeTaskService",
    "CreativeTaskStateError",
    "MAX_TASK_REQUEST_BYTES",
    "MAX_TASK_RESULT_BYTES",
    "TASK_SUMMARY_PROMPT_CHARS",
    "TASK_KIND_IMAGE_GENERATE",
    "TASK_STATUSES",
    "TASK_STATUS_FAILED",
    "TASK_STATUS_QUEUED",
    "TASK_STATUS_RUNNING",
    "TASK_STATUS_SUCCEEDED",
    "compact_task_result",
    "creative_task_service",
    "is_public_task_result_url",
    "task_result_image_urls",
    "validate_client_request_id",
]
