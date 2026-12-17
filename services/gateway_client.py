"""Thin HTTP client for the Go gateway service.

The gateway exposes a small REST API over a local TCP socket.  Python calls
it for account lease operations; when the gateway is not reachable the caller
falls back to the built-in Python index without raising.

Configuration (read live from the process environment on every call):

    GATEWAY_URL   base URL, default http://127.0.0.1:8081
    GATEWAY_TOKEN shared secret — must match the Go process's GATEWAY_TOKEN

A missing or empty GATEWAY_TOKEN means the client is disabled; every call
returns None / False immediately without touching the network.

Image-bed uploads (1.9.54) are delegated to the Go gateway by default once
GATEWAY_TOKEN is configured, so the slow retryable HTTP push runs in Go:

    QINGMENG_IMAGEBED_VIA_GATEWAY        "0" disables the delegation (default "1")
    QINGMENG_IMAGEBED_GATEWAY_TIMEOUT_SECS  HTTP client timeout; default
                                         upload timeout + 20s (320s for 300s)

Any failure raises ``GatewayImagebedError``; the caller falls back to the
existing Python image-bed client exactly once per upload attempt.

Operational image-bed calls (1.9.56) use the same switch/gateway config:

    POST /v1/imagebed/usage      -> PHP action=stats  (normalized usage)
    POST /v1/imagebed/cleanup    -> PHP action=cleanup
    POST /v1/imagebed/delete     -> PHP action=delete
    GET  /v1/imagebed/health     -> PHP action=health

``imagebed_usage`` / ``imagebed_cleanup`` / ``imagebed_delete`` /
``imagebed_health`` return the normalized ``data``/``health`` object, and raise
``GatewayImagebedError`` on failure so callers can fall back once to the direct
PHP client.

Operational aggregation (1.9.60):

    GET /v1/ops/summary -> gateway/index/imagebed-health/cleanup snapshot

``ops_summary`` uses a short default timeout and returns ``None`` on any
timeout/transport/HTTP/JSON failure so ``/api/system/load`` never blocks on an
unhealthy gateway; it never logs the Bearer token.
"""
from __future__ import annotations

import base64
import logging
import os
import threading
import time
from datetime import datetime, timezone
from typing import Any

import requests

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Config helpers
# ---------------------------------------------------------------------------

def _env(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


class _Config:
    """Environment-backed gateway config, read live on every access.

    Older releases cached the values at import time.  That snapshot made test
    isolation fragile: a fixture that set GATEWAY_TOKEN via ``monkeypatch`` and
    restored it after teardown could leave the cache enabled and leak a stale
    gateway into later tests/operations.  Reading the environment directly
    keeps the switch, URL and token consistent with the current process env
    (and still supports the historical ``_refresh()`` calls).
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()

    def _refresh(self) -> None:
        # Kept as a compatibility no-op: properties below always read env.
        with self._lock:
            pass

    @property
    def url(self) -> str:
        return _env("GATEWAY_URL", "http://127.0.0.1:8081").rstrip("/")

    @property
    def token(self) -> str:
        return _env("GATEWAY_TOKEN")

    @property
    def enabled(self) -> bool:
        return bool(self.token)


_cfg = _Config()

# ---------------------------------------------------------------------------
# HTTP session (keep-alive, short timeouts)
# ---------------------------------------------------------------------------

_session_lock = threading.Lock()
_session: requests.Session | None = None


def _get_session() -> requests.Session:
    global _session
    with _session_lock:
        if _session is None:
            s = requests.Session()
            s.headers.update({"Content-Type": "application/json"})
            _session = s
        return _session


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {_cfg.token}"}


def _post(path: str, payload: dict, *, timeout: float = 2.0) -> dict | None:
    """POST to the gateway; returns parsed JSON or None on any error."""
    if not _cfg.enabled:
        return None
    url = f"{_cfg.url}{path}"
    try:
        resp = _get_session().post(
            url,
            json=payload,
            headers=_headers(),
            timeout=timeout,
        )
        resp.raise_for_status()
        return resp.json()
    except Exception as exc:
        logger.debug("gateway %s failed: %s", path, exc)
        return None


def _get(path: str, *, timeout: float = 2.0) -> dict | None:
    if not _cfg.enabled:
        return None
    url = f"{_cfg.url}{path}"
    try:
        resp = _get_session().get(url, headers=_headers(), timeout=timeout)
        resp.raise_for_status()
        return resp.json()
    except Exception as exc:
        logger.debug("gateway %s failed: %s", path, exc)
        return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def is_enabled() -> bool:
    """True when GATEWAY_TOKEN is set and the gateway URL is configured."""
    return _cfg.enabled


def healthz(timeout: float = 1.0) -> bool:
    """Cheap liveness check — no auth required."""
    if not _cfg.enabled:
        return False
    try:
        resp = _get_session().get(
            f"{_cfg.url}/healthz",
            timeout=timeout,
        )
        return resp.status_code == 200
    except Exception:
        return False


def upsert_account(
    token: str,
    *,
    plan: str = "",
    source: str = "",
    ready: bool = True,
    status: str = "",
    quota: int = 0,
    quota_unknown: bool = False,
    last_used_at: str | None = None,
    restore_at: str | None = None,
) -> bool | None:
    """Upsert one account into the gateway index (and optionally its PG store).

    Returns True if the index changed, False if unchanged, None if the gateway
    is disabled or unreachable.
    """
    payload: dict[str, Any] = {
        "token": token,
        "plan": plan,
        "source": source,
        "ready": ready,
        "quota": quota,
        "quota_unknown": quota_unknown,
    }
    if status:
        payload["status"] = status
    if last_used_at:
        payload["last_used_at"] = last_used_at
    if restore_at:
        payload["restore_at"] = restore_at
    result = _post("/v1/accounts/upsert", payload)
    if result is None:
        return None
    return bool(result.get("changed"))


def remove_account(token: str) -> bool | None:
    """Remove one account from the gateway index and PG store.

    Returns True if removed, False if not found, None if unavailable.
    """
    result = _post("/v1/accounts/remove", {"token": token})
    if result is None:
        return None
    return bool(result.get("removed"))


def acquire(
    *,
    plans: list[str] | None = None,
    sources: list[str] | None = None,
    excluded: list[str] | None = None,
    limit: int = 1,
    timeout: float = 2.0,
) -> str | None:
    """Try to lease one account token from the gateway.

    Returns the token string on success, empty string when the pool is
    exhausted, or None when the gateway is unavailable.
    """
    payload: dict[str, Any] = {"limit": limit}
    if plans:
        payload["plans"] = plans
    if sources:
        payload["sources"] = sources
    if excluded:
        payload["excluded"] = excluded
    result = _post("/v1/lease/acquire", payload, timeout=timeout)
    if result is None:
        return None
    if not result.get("ok"):
        return ""
    return str(result.get("token") or "")


def release(token: str, *, limit: int = 1) -> bool:
    """Release a previously acquired token.  Best-effort; never raises."""
    if not token:
        return False
    result = _post("/v1/lease/release", {"token": token, "limit": limit})
    return result is not None


def stats() -> dict | None:
    """Return the gateway diagnostic snapshot, or None if unavailable.

    The ``index`` object carries the existing tracked/ready/inflight counters
    plus the lease-safety fields added in 1.9.58 (``leases``, ``expired``,
    ``oldest_lease_secs``, ``lease_ttl_secs``, ``by_bucket``); ``db`` appears
    only when the gateway is configured with PostgreSQL.  Uses the same
    Bearer-token auth as the rest of the account/lease API.
    """
    return _get("/v1/stats")


OPS_SUMMARY_PATH = "/v1/ops/summary"


def ops_summary(timeout: float = 0.5) -> dict | None:
    """Return the gateway's aggregated ops snapshot, or None if unavailable.

    Used by ``/api/system/load`` for the ``gateway`` block.  The call is
    intentionally short-lived: timeout, transport errors, non-2xx responses,
    bad JSON and non-object JSON all return None and never raise.  Auth uses
    the same Bearer token as the lease API; the token is never logged.
    """
    result = _get(OPS_SUMMARY_PATH, timeout=timeout)
    return result if isinstance(result, dict) else None


# ---------------------------------------------------------------------------
# Image-bed upload delegation (1.9.54)
# ---------------------------------------------------------------------------

IMAGEBED_UPLOAD_PATH = "/v1/imagebed/upload"
IMAGEBED_USAGE_PATH = "/v1/imagebed/usage"
IMAGEBED_CLEANUP_PATH = "/v1/imagebed/cleanup"
IMAGEBED_DELETE_PATH = "/v1/imagebed/delete"
IMAGEBED_HEALTH_PATH = "/v1/imagebed/health"
IMAGEBED_SWITCH_ENV = "QINGMENG_IMAGEBED_VIA_GATEWAY"
IMAGEBED_GATEWAY_TIMEOUT_ENV = "QINGMENG_IMAGEBED_GATEWAY_TIMEOUT_SECS"
IMAGEBED_DEFAULT_UPLOAD_TIMEOUT_SECS = 300.0
IMAGEBED_GATEWAY_TIMEOUT_GRACE_SECS = 20.0
IMAGEBED_GATEWAY_TIMEOUT_MIN_SECS = 0.1
IMAGEBED_GATEWAY_TIMEOUT_MAX_SECS = 3600.0
IMAGEBED_MAX_TIMEOUT_SECS = 600
IMAGEBED_OPS_DEFAULT_TIMEOUT_SECS = 90.0
IMAGEBED_CLEANUP_DEFAULT_TIMEOUT_SECS = 120.0
IMAGEBED_HEALTH_DEFAULT_TIMEOUT_SECS = 30.0


class GatewayImagebedError(RuntimeError):
    """Raised when the Go gateway cannot complete an image-bed upload."""


def _clean(value: object) -> str:
    return str(value or "").strip()


def _as_int(value: object, default: int = 0) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (OverflowError, TypeError, ValueError):
        return default


def _redact_secret(value: str, secret: str) -> str:
    """Never let the image-bed token surface in a log line or error message."""
    token = secret.strip()
    if not token:
        return value
    return value.replace(token, "***")


def imagebed_gateway_enabled() -> bool:
    """True when image-bed operations should go through the Go gateway.

    Defaults to ON once GATEWAY_TOKEN is configured (docker-entrypoint.sh only
    starts the gateway in that case).  ``QINGMENG_IMAGEBED_VIA_GATEWAY=0``
    restores the pure-Python path.  The environment is re-read on every call so
    tests and runtime switches never stick to the import-time snapshot.
    """
    _cfg._refresh()
    switch = _env(IMAGEBED_SWITCH_ENV, "1").lower()
    if switch in {"0", "false", "no", "off"}:
        return False
    return _cfg.enabled and bool(_cfg.url)


def imagebed_upload_enabled() -> bool:
    """Backward-compatible alias for the upload worker (1.9.54)."""
    return imagebed_gateway_enabled()


def _imagebed_gateway_timeout(timeout_secs: object) -> float:
    override = _env(IMAGEBED_GATEWAY_TIMEOUT_ENV)
    if override:
        try:
            value = float(override)
        except (TypeError, ValueError):
            value = 0.0
        if value > 0:
            return max(
                IMAGEBED_GATEWAY_TIMEOUT_MIN_SECS,
                min(IMAGEBED_GATEWAY_TIMEOUT_MAX_SECS, value),
            )
    try:
        base = float(timeout_secs)  # type: ignore[arg-type]
    except (OverflowError, TypeError, ValueError):
        base = IMAGEBED_DEFAULT_UPLOAD_TIMEOUT_SECS
    return max(
        30.0,
        min(
            IMAGEBED_GATEWAY_TIMEOUT_MAX_SECS,
            base + IMAGEBED_GATEWAY_TIMEOUT_GRACE_SECS,
        ),
    )


def _normalize_imagebed_meta(payload: dict[str, Any]) -> dict[str, Any]:
    url = _clean(payload.get("url"))
    if not url:
        raise GatewayImagebedError("图床网关返回数据缺少公开访问地址")
    meta: dict[str, Any] = {
        "id": _clean(payload.get("id")),
        "url": url,
        "path": _clean(payload.get("path")),
        "mime": _clean(payload.get("mime")) or "image/png",
        "size": _as_int(payload.get("size")),
        "width": _as_int(payload.get("width")),
        "height": _as_int(payload.get("height")),
        # Carried for observability only; image_storage_service logs and drops
        # these two keys before writing the catalog entry.
        "gateway_attempts": _as_int(payload.get("attempts")),
        "gateway_elapsed_ms": _as_int(payload.get("elapsed_ms")),
    }
    thumb = _clean(payload.get("thumb_url"))
    if thumb:
        meta["thumb_url"] = thumb
    return meta


def upload_imagebed(
    *,
    rel: str,
    base_url: str,
    api_path: str = "/GPT/api.php",
    token: str = "",
    public_base: str = "",
    timeout_secs: float = IMAGEBED_DEFAULT_UPLOAD_TIMEOUT_SECS,
    filename: str = "",
    content_type: str = "",
    data: bytes | None = None,
) -> dict[str, Any]:
    """Upload one local image through the Go gateway.

    ``rel`` is the asset path relative to the gateway's local image root.  When
    ``data`` is provided (a compressed delivery copy that differs from the
    local original) it is sent as ``content_b64`` together with ``filename`` /
    ``content_type``; otherwise the gateway streams the local file itself.

    Raises ``GatewayImagebedError`` on any failure so the caller can fall back
    to the Python client.  The image-bed token is sent in the JSON body (the
    gateway forwards it as X-Api-Token) and is redacted from raised errors.
    """
    if not imagebed_upload_enabled():
        raise GatewayImagebedError("图床网关上传未启用")
    rel_value = _clean(rel)
    if not rel_value:
        raise GatewayImagebedError("图床网关上传缺少本地图片路径")
    imagebed_token = _clean(token)
    gateway_timeout = _imagebed_gateway_timeout(timeout_secs)

    payload: dict[str, Any] = {
        "rel": rel_value,
        "base_url": _clean(base_url),
        "api_path": _clean(api_path) or "/GPT/api.php",
        "token": imagebed_token,
        "public_base": _clean(public_base),
        "timeout_secs": max(
            1,
            min(IMAGEBED_MAX_TIMEOUT_SECS, _as_int(timeout_secs, 300)),
        ),
    }
    if data is not None:
        delivery = bytes(data)
        if not delivery:
            raise GatewayImagebedError("图床网关上传的投递副本为空")
        payload["content_b64"] = base64.b64encode(delivery).decode("ascii")
        if filename:
            payload["filename"] = _clean(filename)
        if content_type:
            payload["content_type"] = _clean(content_type)

    try:
        resp = _get_session().post(
            f"{_cfg.url}{IMAGEBED_UPLOAD_PATH}",
            json=payload,
            headers={"X-Gateway-Token": _cfg.token},
            timeout=gateway_timeout,
        )
    except Exception as exc:  # noqa: BLE001 - every transport failure falls back
        detail = _redact_secret(str(exc) or exc.__class__.__name__, imagebed_token)
        raise GatewayImagebedError(f"图床网关请求失败：{detail}") from exc

    body: object = None
    try:
        body = resp.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        snippet = ""
        try:
            snippet = _redact_secret(str(resp.text or "")[:200].strip(), imagebed_token)
        except Exception:  # noqa: BLE001 - error detail is best-effort only
            snippet = ""
        suffix = f"（{snippet}）" if snippet else ""
        raise GatewayImagebedError(f"图床网关返回无效响应：HTTP {resp.status_code}{suffix}")
    if resp.status_code >= 400 or not bool(body.get("ok")):
        detail = _clean(body.get("error")) or _clean(body.get("message"))
        detail = _redact_secret(detail, imagebed_token)[:300]
        suffix = f"（{detail}）" if detail else ""
        raise GatewayImagebedError(f"图床网关上传失败：HTTP {resp.status_code}{suffix}")
    return _normalize_imagebed_meta(body)


def _imagebed_gateway_request(
    method: str,
    path: str,
    *,
    payload: dict[str, Any] | None = None,
    params: dict[str, str] | None = None,
    operation: str,
    token: str = "",
    timeout: float,
    data_key: str = "data",
) -> dict[str, Any]:
    """Call one Go-gateway image-bed endpoint and return its data object.

    Raises ``GatewayImagebedError`` for transport failures, non-2xx responses,
    ``ok: false`` bodies, non-JSON responses or a non-object data field.  The
    image-bed token is redacted from every raised message.
    """
    if not imagebed_gateway_enabled():
        raise GatewayImagebedError("图床网关操作未启用")
    url = f"{_cfg.url}{path}"
    headers = {"X-Gateway-Token": _cfg.token}
    try:
        if method.upper() == "GET":
            resp = _get_session().get(url, params=params, headers=headers, timeout=timeout)
        else:
            resp = _get_session().post(url, json=payload, headers=headers, timeout=timeout)
    except Exception as exc:  # noqa: BLE001 - every transport failure falls back
        detail = _redact_secret(str(exc) or exc.__class__.__name__, token)
        raise GatewayImagebedError(f"图床网关{operation}请求失败：{detail}") from exc

    body: object = None
    try:
        body = resp.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        snippet = ""
        try:
            snippet = _redact_secret(str(resp.text or "")[:200].strip(), token)
        except Exception:  # noqa: BLE001 - error detail is best-effort only
            snippet = ""
        suffix = f"（{snippet}）" if snippet else ""
        raise GatewayImagebedError(f"图床网关{operation}返回无效响应：HTTP {resp.status_code}{suffix}")
    if resp.status_code >= 400 or not bool(body.get("ok")):
        detail = _clean(body.get("error")) or _clean(body.get("message"))
        detail = _redact_secret(detail, token)[:300]
        suffix = f"（{detail}）" if detail else ""
        raise GatewayImagebedError(f"图床网关{operation}失败：HTTP {resp.status_code}{suffix}")
    data = body.get(data_key)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise GatewayImagebedError(f"图床网关{operation}返回数据格式无效")
    return data


def imagebed_usage(
    *,
    base_url: str,
    api_path: str = "/GPT/api.php",
    token: str = "",
    timeout: float = IMAGEBED_OPS_DEFAULT_TIMEOUT_SECS,
) -> dict[str, Any]:
    """Fetch image-bed usage via POST /v1/imagebed/usage (normalized)."""
    imagebed_token = _clean(token)
    payload: dict[str, Any] = {
        "base_url": _clean(base_url),
        "api_path": _clean(api_path) or "/GPT/api.php",
        "token": imagebed_token,
    }
    return _imagebed_gateway_request(
        "POST",
        IMAGEBED_USAGE_PATH,
        payload=payload,
        operation="用量统计",
        token=imagebed_token,
        timeout=timeout,
    )


def imagebed_cleanup(
    *,
    base_url: str,
    api_path: str = "/GPT/api.php",
    token: str = "",
    max_mb: int = 0,
    retention_hours: int = 0,
    timeout: float = IMAGEBED_CLEANUP_DEFAULT_TIMEOUT_SECS,
) -> dict[str, Any]:
    """Run one image-bed cleanup through POST /v1/imagebed/cleanup."""
    imagebed_token = _clean(token)
    payload: dict[str, Any] = {
        "base_url": _clean(base_url),
        "api_path": _clean(api_path) or "/GPT/api.php",
        "token": imagebed_token,
        "max_mb": max(0, _as_int(max_mb, 0)),
        "retention_hours": max(0, _as_int(retention_hours, 0)),
    }
    return _imagebed_gateway_request(
        "POST",
        IMAGEBED_CLEANUP_PATH,
        payload=payload,
        operation="清理",
        token=imagebed_token,
        timeout=timeout,
    )


def imagebed_delete(
    *,
    base_url: str,
    api_path: str = "/GPT/api.php",
    token: str = "",
    id: str = "",
    path: str = "",
    timeout: float = IMAGEBED_OPS_DEFAULT_TIMEOUT_SECS,
) -> dict[str, Any]:
    """Delete one image-bed object through POST /v1/imagebed/delete."""
    target_id = _clean(id)
    target_path = _clean(path)
    if not target_id and not target_path:
        raise GatewayImagebedError("删除图床图片需要提供 id 或 path")
    imagebed_token = _clean(token)
    payload: dict[str, Any] = {
        "base_url": _clean(base_url),
        "api_path": _clean(api_path) or "/GPT/api.php",
        "token": imagebed_token,
    }
    if target_id:
        payload["id"] = target_id
    if target_path:
        payload["path"] = target_path
    return _imagebed_gateway_request(
        "POST",
        IMAGEBED_DELETE_PATH,
        payload=payload,
        operation="删除",
        token=imagebed_token,
        timeout=timeout,
    )


def imagebed_health(
    *,
    base_url: str,
    api_path: str = "/GPT/api.php",
    timeout: float = IMAGEBED_HEALTH_DEFAULT_TIMEOUT_SECS,
) -> dict[str, Any]:
    """Check image-bed health through GET /v1/imagebed/health."""
    params = {
        "base_url": _clean(base_url),
        "api_path": _clean(api_path) or "/GPT/api.php",
    }
    return _imagebed_gateway_request(
        "GET",
        IMAGEBED_HEALTH_PATH,
        params=params,
        operation="健康检查",
        timeout=timeout,
        data_key="health",
    )


# ---------------------------------------------------------------------------
# Bulk sync helper (called from account_service on startup / snapshot reload)
# ---------------------------------------------------------------------------

def sync_accounts(
    accounts: list[dict],
    *,
    batch_size: int = 200,
    request_timeout: float = 5.0,
) -> tuple[int, int]:
    """Push a full account snapshot to the gateway in batches.

    Each account dict is expected to carry at least ``access_token``,
    ``type`` (plan), ``source_type``, ``status``, ``quota``,
    ``image_quota_unknown``, ``last_used_at``, ``restore_at``.

    Uses ``POST /v1/accounts/upsert-batch`` (one request per ``batch_size``
    accounts, one pgx batch on the gateway): a full 8.4k-account sync becomes
    43 requests instead of 8.4k.  If the gateway rejects the batched endpoint
    (older build / 404 / 500 / timeout), each batch falls back to the legacy
    per-account ``/v1/accounts/upsert`` calls so a sync never drops accounts.

    Returns ``(sent, errors)`` counts.
    """
    if not _cfg.enabled:
        return 0, 0

    sent = errors = 0
    for i in range(0, len(accounts), batch_size):
        batch = accounts[i: i + batch_size]
        payloads = [
            payload
            for acc in batch
            if (payload := _account_upsert_payload(acc)) is not None
        ]
        if not payloads:
            continue
        batch_result = _post(
            "/v1/accounts/upsert-batch",
            {"accounts": payloads},
            timeout=request_timeout,
        )
        if isinstance(batch_result, dict) and batch_result.get("ok", True):
            sent += len(payloads)
        else:
            # Older gateway or batched write failure: preserve per-account
            # semantics so a full sync never silently drops accounts.
            for payload in payloads:
                result = _post(
                    "/v1/accounts/upsert",
                    payload,
                    timeout=request_timeout,
                )
                if result is None:
                    errors += 1
                else:
                    sent += 1
        # Short pause between batches to avoid flooding the gateway
        if i + batch_size < len(accounts):
            time.sleep(0.01)

    return sent, errors


def _account_upsert_payload(acc: dict) -> dict | None:
    """Project one account record onto the gateway upsert wire shape."""
    token = str(acc.get("access_token") or "").strip()
    if not token:
        return None
    status_raw = str(acc.get("status") or "").strip()
    # Map Chinese status labels to gateway canonical values
    status_map = {
        "正常": "normal",
        "限流": "limited",
        "禁用": "disabled",
        "异常": "invalid",
    }
    status = status_map.get(status_raw, status_raw.lower() or "normal")
    quota = 0
    try:
        quota = int(acc.get("quota") or 0)
    except (TypeError, ValueError):
        pass
    quota_unknown = bool(acc.get("image_quota_unknown"))
    is_ready = (
        status == "normal"
        and (quota_unknown or quota > 0)
    )
    restore_at = str(acc.get("restore_at") or "").strip() or None
    last_used = str(acc.get("last_used_at") or "").strip() or None
    return {
        "token": token,
        "plan": str(acc.get("type") or "").strip().lower(),
        "source": str(acc.get("source_type") or "").strip().lower(),
        "ready": is_ready,
        "status": status,
        "quota": quota,
        "quota_unknown": quota_unknown,
        "last_used_at": last_used,
        "restore_at": restore_at,
    }


def retain_accounts(
    updated_before: float | str,
    *,
    request_timeout: float = 10.0,
) -> dict | None:
    """Prune gateway accounts not refreshed since ``updated_before``.

    Called only after a complete, error-free snapshot sync: every current
    account was just upserted (refreshing ``updated_at``), so older rows belong
    to stale credentials from previous pool generations or rotated tokens.
    ``updated_before`` accepts epoch seconds or an RFC3339 string.  Returns the
    gateway reply (``removed`` / ``scheduler_removed`` / ``updated_before``) or
    None on any failure / when the gateway is disabled.
    """
    if not _cfg.enabled:
        return None
    if isinstance(updated_before, (int, float)):
        stamp = (
            datetime.fromtimestamp(float(updated_before), tz=timezone.utc)
            .isoformat()
            .replace("+00:00", "Z")
        )
    else:
        stamp = str(updated_before or "").strip()
    if not stamp:
        return None
    result = _post(
        "/v1/accounts/retain",
        {"updated_before": stamp},
        timeout=request_timeout,
    )
    return result if isinstance(result, dict) else None
