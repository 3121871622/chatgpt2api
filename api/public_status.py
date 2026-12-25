from __future__ import annotations

import math
from threading import Lock
from time import monotonic

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from services.public_status_service import WINDOW_MINUTES, public_status_service
from utils.log import logger


# Anonymous endpoint basics: a per-client and a process-wide fixed-window
# budget. The individual IP key may be forwarded by Nginx; its only purpose is
# fairness/throttling, never authentication, so the global cap is the hard
# backstop if a client spoofs headers.
_PER_CLIENT_PER_MINUTE = 60
_GLOBAL_PER_MINUTE = 300
_API_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cache-Control": "public, max-age=10, stale-while-revalidate=30",
}
_STATUS_CSP = (
    "default-src 'self'; "
    "base-uri 'self'; "
    "object-src 'none'; "
    "frame-ancestors 'none'; "
    "form-action 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' data: https://fonts.gstatic.com; "
    "img-src 'self' data:; "
    "connect-src 'self'"
)
STATUS_PAGE_HEADERS = {
    **_API_SECURITY_HEADERS,
    "Content-Security-Policy": _STATUS_CSP,
    "Cache-Control": "no-cache, must-revalidate",
}


class _FixedWindowLimiter:
    """Small dependency-free limiter for the single-process public endpoint."""

    def __init__(self, per_client: int, global_limit: int, window_seconds: float = 60.0) -> None:
        self._per_client = max(1, int(per_client))
        self._global_limit = max(1, int(global_limit))
        self._window_seconds = max(1.0, float(window_seconds))
        self._lock = Lock()
        self._bucket = math.floor(monotonic() / self._window_seconds)
        self._per_key: dict[str, int] = {}
        self._global = 0

    def allow(self, key: str) -> tuple[bool, int]:
        now_bucket = math.floor(monotonic() / self._window_seconds)
        with self._lock:
            if now_bucket != self._bucket:
                self._bucket = now_bucket
                self._per_key.clear()
                self._global = 0
            if self._global >= self._global_limit:
                return False, max(1, math.ceil(self._window_seconds - (monotonic() % self._window_seconds)))
            if self._per_key.get(key, 0) >= self._per_client:
                return False, max(1, math.ceil(self._window_seconds - (monotonic() % self._window_seconds)))
            self._per_key[key] = self._per_key.get(key, 0) + 1
            self._global += 1
            return True, 0


_rate_limiter = _FixedWindowLimiter(_PER_CLIENT_PER_MINUTE, _GLOBAL_PER_MINUTE)


def _client_key(request: Request) -> str:
    # Nginx forwards the real visitor address. A client connecting directly to
    # :3100 can spoof this header, which only affects its own fair-use bucket;
    # the global limit still bounds aggregate work.
    for header in ("x-real-ip", "x-forwarded-for"):
        value = str(request.headers.get(header) or "").strip()
        if value:
            return value.split(",", 1)[0].strip()[:120]
    return str(request.client.host if request.client else "unknown")[:120]


def create_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/public/status", include_in_schema=False)
    async def get_public_status(
        request: Request,
        window: str = Query(default="1h"),
    ):
        """Anonymous aggregate status snapshot for the public status page.

        Only a fixed allowlist of windows is accepted. Do not add free-text,
        model, filter or sort parameters here without parameterising and
        reviewing the whole query path.
        """
        if window not in WINDOW_MINUTES:
            raise HTTPException(status_code=400, detail={"error": "不支持的时间范围"})
        allowed, retry_after = _rate_limiter.allow(_client_key(request))
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={"error": "请求过于频繁，请稍后重试"},
                headers={**_API_SECURITY_HEADERS, "Retry-After": str(retry_after)},
            )
        try:
            payload = await run_in_threadpool(public_status_service.snapshot, window)
        except Exception:
            logger.exception("public_status_snapshot_failed")
            return JSONResponse(
                status_code=503,
                content={"error": "状态数据暂时不可用"},
                headers=_API_SECURITY_HEADERS,
            )
        return JSONResponse(content=payload, headers=_API_SECURITY_HEADERS)

    return router
