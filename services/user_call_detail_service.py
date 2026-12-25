"""Safe user-facing enrichment for usage/log rows (1.9.100).

Billing rows already carry call_id/model/cost.  This module joins the matching
call-record payload in one batched query and exposes only the sanitized summary
fields a user needs: request duration, outcome label, safe result text, HTTP
status, image counts and attempt/switch counts.  Account emails, keys and raw
upstream errors are deliberately never copied.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import or_, select

from services.call_view import build_call_summary
from services.storage.call_record_repository import CallRecordModel
from services.user_billing_service import user_billing_service

_OUTCOME_LABELS = {
    "success": "成功",
    "partial_success": "部分成功",
    "text_review": "文本提示",
    "failed": "失败",
    "rate_limited": "限流",
    "unknown": "未知",
}


def enrich_usage_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ids = [str(item.get("call_id") or "") for item in items if item.get("call_id")]
    ids = [item_id for item_id in dict.fromkeys(ids) if item_id]
    payloads: dict[str, dict[str, Any]] = {}
    if ids:
        with user_billing_service.Session() as session:
            # Billing rows store the short log_service call_id (16 chars), while
            # call_records.id is the full log uuid; the link lives in
            # payload.detail.call_id.  Also accept id equality for old fixtures.
            call_id_expr = CallRecordModel.payload["detail"]["call_id"].as_string()
            rows = session.execute(
                select(CallRecordModel.payload)
                .where(or_(CallRecordModel.id.in_(ids), call_id_expr.in_(ids)))
            ).all()
            for (payload,) in rows:
                if isinstance(payload, dict):
                    detail = payload.get("detail") if isinstance(payload.get("detail"), dict) else {}
                    key = str(detail.get("call_id") or payload.get("id") or "")
                    if key in ids:
                        payloads[key] = payload
                    elif str(payload.get("id") or "") in ids:
                        payloads[str(payload.get("id"))] = payload
    for item in items:
        payload = payloads.get(str(item.get("call_id") or ""))
        if not payload:
            continue
        try:
            summary = build_call_summary(payload)
        except Exception:
            continue
        presentation = summary.get("presentation") or {}
        status_presentation = presentation.get("status") or {}
        result_presentation = presentation.get("result") or {}
        outcome = str(summary.get("outcome") or "")
        item.update({
            "duration_ms": max(0, int(summary.get("duration_ms") or 0)),
            "outcome": outcome,
            "outcome_label": str(status_presentation.get("label") or _OUTCOME_LABELS.get(outcome, outcome)),
            "result_text": str(result_presentation.get("text") or _OUTCOME_LABELS.get(outcome, "")),
            "status_code": max(0, int(summary.get("status_code") or 0)),
            "error_code": str(summary.get("error_code") or ""),
            "image_requested_count": max(0, int(summary.get("image_requested_count") or 0)),
            "image_succeeded_count": max(0, int(summary.get("image_succeeded_count") or 0)),
            "image_failed_count": max(0, int(summary.get("image_failed_count") or 0)),
            "attempt_count": max(0, int(summary.get("attempt_count") or 0)),
            "switch_count": max(0, int(summary.get("switch_count") or 0)),
            "started_at": str(summary.get("started_at") or ""),
            "ended_at": str(summary.get("ended_at") or ""),
            "preview_image_url": str(summary.get("preview_image_url") or ""),
            "business": str(summary.get("business") or ""),
        })
    return items
