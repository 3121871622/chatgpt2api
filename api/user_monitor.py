"""User-portal monitor payload (1.9.99).

Public monitoring is a status-page style projection: success-rate bars and
per-model health only.  Absolute call counts are never sent to the user side.
Unlike the anonymous status page, the user monitor counts ``text_review``
responses as usable outcomes (the request produced a text prompt/reply), so
its success rate covers every call in the selected window.

The monitor is platform-only; personal usage lives on the billing page.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool

from services.public_status_service import WINDOW_MINUTES, public_status_service
from services import user_portal_service as portal
from services.user_monitor_health import health_from_counts, health_history


def create_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/user/monitor")
    async def user_monitor(
        request: Request, window: str = Query(default="1h")
    ):
        if window not in WINDOW_MINUTES:
            raise HTTPException(status_code=400, detail={"error": "不支持的时间范围"})
        portal.require_portal_user(request)

        def _load() -> dict[str, Any]:
            snap = public_status_service.snapshot(window)
            source_models = snap.get("models") or []
            models: list[dict[str, Any]] = []
            for item in source_models:
                if int(item.get("calls") or 0) <= 0:
                    continue
                entry = {
                    "model": str(item.get("model") or ""),
                    **health_from_counts(item),
                    "history": health_history(item),
                }
                models.append(entry)

            # Aggregate the same 24 hour buckets across all models, but only
            # emit rates (never the underlying usable/limited/rate counts).
            overall_history: list[dict[str, Any]] = []
            histories = [
                history for item in source_models
                if (history := (item.get("history") or []))
            ]
            if histories:
                for index in range(min(len(history) for history in histories)):
                    bucket = {"calls": 0, "success": 0, "text_review": 0}
                    first = histories[0][index]
                    for history in histories:
                        point = history[index]
                        for key in bucket:
                            bucket[key] += max(0, int(point.get(key) or 0))
                    overall_history.append({
                        "hour": str(first.get("hour") or ""),
                        "label": str(first.get("label") or ""),
                        **health_from_counts(bucket),
                    })

            return {
                "generated_at": snap.get("generated_at") or "",
                "generated_at_label": snap.get("generated_at_label") or "",
                "window": window,
                "window_label": snap.get("window_label") or "",
                "public": {
                    "overall": health_from_counts(snap.get("overall") or {}),
                    "history": overall_history,
                    "models": models,
                },
            }

        return await run_in_threadpool(_load)

    return router
