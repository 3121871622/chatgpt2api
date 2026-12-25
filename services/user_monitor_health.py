"""Shared user-facing health-rate helper (1.9.99).

The user monitor and the model plaza both expose an at-a-glance success rate.
Text-review calls (an upstream text prompt/reply) count as usable outcomes; a
rate-limited or failed call counts in the denominator.
"""
from __future__ import annotations

from typing import Any

STATUS_LABELS = {
    "operational": "运行正常",
    "degraded": "出现波动",
    "outage": "服务异常",
    "no_data": "暂无数据",
}


def health_from_counts(counts: dict[str, Any] | None) -> dict[str, Any]:
    counts = counts if isinstance(counts, dict) else {}
    calls = max(0, int(counts.get("calls") or 0))
    success = max(0, int(counts.get("success") or 0))
    text_review = max(0, int(counts.get("text_review") or 0))
    if calls <= 0:
        return {
            "success_rate": None,
            "text_review_pct": None,
            "state": "no_data",
            "status_label": STATUS_LABELS["no_data"],
        }
    pct = round(100.0 * (success + text_review) / calls, 1)
    if pct < 95.0:
        state = "outage"
    elif pct < 99.0:
        state = "degraded"
    else:
        state = "operational"
    return {
        "success_rate": pct,
        "text_review_pct": round(100.0 * text_review / calls, 1),
        "state": state,
        "status_label": STATUS_LABELS[state],
    }


def health_history(entry: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Return only rate/label history — never the raw outcome counts."""
    entry = entry if isinstance(entry, dict) else {}
    points: list[dict[str, Any]] = []
    for point in entry.get("history") or []:
        if not isinstance(point, dict):
            continue
        points.append({
            "hour": str(point.get("hour") or ""),
            "label": str(point.get("label") or ""),
            **health_from_counts(point),
        })
    return points
