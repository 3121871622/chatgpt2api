from __future__ import annotations

import re
from collections import defaultdict
from datetime import timedelta
from threading import Lock
from time import monotonic
from typing import Any

from services.call_view import build_call_summary
from services.log_service import log_service
from utils.timezone import beijing_now


WINDOW_MINUTES = {"15m": 15, "1h": 60, "24h": 1440}
WINDOW_LABELS = {"15m": "近 15 分钟", "1h": "近 1 小时", "24h": "近 24 小时"}
HISTORY_HOURS = 24
_CACHE_SECONDS = 10.0
_ERROR_OUTCOMES = ("failed", "rate_limited")
_RECENT_CALL_LIMIT = 15
_ERROR_PAYLOAD_LIMIT = 120

_STATUS_LABELS = {
    "operational": "运行正常",
    "degraded": "出现波动",
    "outage": "服务异常",
    "no_data": "暂无判定数据",
}
_OUTCOME_LABELS = {
    "success": "成功",
    "partial_success": "部分成功",
    "text_review": "文本审核",
    "failed": "失败",
    "rate_limited": "限流",
    "unknown": "其他",
}
_BUSINESS_LABELS = {
    "chat": "对话",
    "image_generation": "文生图",
    "image_edit": "图生图",
    "image_chat": "对话生图",
    "responses": "响应",
    "messages": "消息",
    "search": "搜索",
    "file": "文件",
}

# Keep this list deliberately duplicated from call_view instead of exposing
# arbitrary upstream errors on an unauthenticated endpoint. Upstream error
# bodies can contain prompt/account fragments and are not safe to publish.
_ERROR_LABELS = {
    "upstream_error": "上游请求失败",
    "internal_error": "内部处理异常",
    "upstream_unavailable": "上游服务暂不可用",
    "upstream_connection_failed": "无法连接上游",
    "upstream_connection_timeout": "上游连接超时",
    "upstream_rate_limited": "上游服务限流",
    "image_poll_timeout": "等待图片结果超时",
    "image_stream_timeout": "上游图片流超时",
    "image_stream_interrupted": "上游图片流中断",
    "image_tool_error": "图片工具异常",
    "image_quota_exhausted": "图片额度已用尽",
    "file_upload_throttled": "参考图上传受限",
    "auth_invalid": "账号登录态失效",
    "content_policy_violation": "内容安全策略拒绝",
    "invalid_image_input": "图片输入无效",
    "upstream_text_reply": "上游仅返回文本",
    "no_image_generated": "未生成图片",
    "unsupported_model": "模型不支持生图",
    "image_download_failed": "图片下载失败",
    "task_interrupted": "图片任务被中断",
    "no_available_account": "暂无可用账号",
    "insufficient_quota": "图片额度不足",
}
_ERROR_CODE_RE = re.compile(r"^[a-z0-9_][a-z0-9_.-]{0,63}$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f<>]")


def _clean_text(value: object, *, limit: int = 120, fallback: str = "") -> str:
    text = _CONTROL_RE.sub("", str(value or "")).strip()
    return text[:limit] if text else fallback


def _empty_counts() -> dict[str, int]:
    return {"calls": 0, "success": 0, "failed": 0, "limited": 0, "text_review": 0}


def _add_outcome(counts: dict[str, int], outcome: str, amount: int) -> None:
    counts["calls"] += amount
    if outcome in {"success", "partial_success"}:
        counts["success"] += amount
    elif outcome == "failed":
        counts["failed"] += amount
    elif outcome == "rate_limited":
        counts["limited"] += amount
    elif outcome == "text_review":
        counts["text_review"] += amount


def _health(counts: dict[str, int]) -> tuple[float | None, str]:
    evaluated = counts["success"] + counts["failed"] + counts["limited"]
    if evaluated <= 0:
        return None, "no_data"
    pct = round(100.0 * counts["success"] / evaluated, 1)
    if pct < 95.0:
        return pct, "outage"
    if pct < 99.0:
        return pct, "degraded"
    return pct, "operational"


def _with_health(counts: dict[str, int]) -> dict[str, Any]:
    pct, state = _health(counts)
    return {
        **counts,
        "health_pct": pct,
        "state": state,
        "status_label": _STATUS_LABELS[state],
    }


def _error_code(value: object) -> str:
    code = _clean_text(value, limit=64).lower()
    return code if _ERROR_CODE_RE.fullmatch(code) else "unknown"


def _error_label(outcome: str, code: str, status_code: int) -> str:
    label = _ERROR_LABELS.get(code)
    if label:
        return label
    if outcome == "rate_limited":
        return "请求限流"
    if status_code >= 500:
        return "上游服务异常"
    if status_code == 403:
        return "上游拒绝请求"
    if status_code in {401, 408, 409, 422, 429}:
        return "上游请求异常"
    if status_code >= 400:
        return "请求失败"
    return "调用失败"


def _error_view(summary: dict[str, Any]) -> dict[str, Any]:
    outcome = _clean_text(summary.get("outcome"), limit=32, fallback="failed")
    code = _error_code(summary.get("error_code"))
    status_code = max(0, int(summary.get("status_code") or 0))
    return {
        "time": _clean_text(summary.get("time"), limit=32),
        "model": _clean_text(summary.get("model"), limit=120, fallback="未标注模型"),
        "outcome": outcome,
        "outcome_label": _OUTCOME_LABELS.get(outcome, "失败"),
        "status_code": status_code,
        "error_code": code,
        "error_label": _error_label(outcome, code, status_code),
        "duration_ms": max(0, int(summary.get("duration_ms") or 0)),
    }


def _recent_call_view(summary: dict[str, Any]) -> dict[str, Any]:
    outcome = _clean_text(summary.get("outcome"), limit=32, fallback="unknown")
    business = _clean_text(summary.get("business"), limit=32)
    error_code = _error_code(summary.get("error_code")) if outcome in _ERROR_OUTCOMES else ""
    status_code = max(0, int(summary.get("status_code") or 0))
    return {
        "time": _clean_text(summary.get("time"), limit=32),
        "model": _clean_text(summary.get("model"), limit=120, fallback="未标注模型"),
        "kind_label": _BUSINESS_LABELS.get(business, "调用"),
        "outcome": outcome,
        "outcome_label": _OUTCOME_LABELS.get(outcome, "其他"),
        "status_code": status_code,
        "error_code": error_code,
        "error_label": _error_label(outcome, error_code, status_code) if error_code else "",
        "duration_ms": max(0, int(summary.get("duration_ms") or 0)),
    }


class PublicStatusService:
    """Build the anonymous status-page projection from recent call records.

    Security boundary: this service receives only a server-chosen window key,
    never SQL snippets or sort expressions; it selects aggregate count columns
    and a small CURATED projection of recent payloads (no account, key,
    conversation, prompt, or raw upstream error fields). Results are cached so
    anonymous polling cannot repeatedly hit the call-record table.
    """

    def __init__(self, repository, *, cache_seconds: float = _CACHE_SECONDS) -> None:
        self.repository = repository
        self._cache_seconds = max(0.0, float(cache_seconds))
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._lock = Lock()

    def snapshot(self, window: str = "1h") -> dict[str, Any]:
        if window not in WINDOW_MINUTES:
            raise ValueError("unsupported status window")
        now = monotonic()
        with self._lock:
            cached = self._cache.get(window)
            if cached is not None and cached[0] > now:
                return cached[1]
        payload = self._build(window)
        with self._lock:
            self._cache[window] = (now + self._cache_seconds, payload)
        return payload

    def _build(self, window: str) -> dict[str, Any]:
        now = beijing_now()
        current_hour = now.replace(minute=0, second=0, microsecond=0)
        hour_keys = [
            (current_hour - timedelta(hours=offset)).strftime("%Y-%m-%d %H")
            for offset in range(HISTORY_HOURS - 1, -1, -1)
        ]
        history_since = (current_hour - timedelta(hours=HISTORY_HOURS - 1)).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        window_since = (now - timedelta(minutes=WINDOW_MINUTES[window])).strftime(
            "%Y-%m-%d %H:%M:%S"
        )

        summary_rows = self.repository.aggregate_public_status_outcomes(since=window_since)
        hourly_rows = self.repository.aggregate_public_status_outcomes(
            since=history_since,
            hourly=True,
        )
        error_payloads = self.repository.recent_call_payloads(
            since=history_since,
            limit=_ERROR_PAYLOAD_LIMIT,
            outcomes=_ERROR_OUTCOMES,
        )
        call_payloads = self.repository.recent_call_payloads(
            since=history_since,
            limit=_RECENT_CALL_LIMIT,
        )

        counts_by_model: dict[str, dict[str, int]] = defaultdict(_empty_counts)
        history_counts: dict[str, dict[str, dict[str, int]]] = defaultdict(
            lambda: defaultdict(_empty_counts)
        )
        for row in summary_rows:
            model = _clean_text(row.get("model"), limit=120, fallback="未标注模型")
            _add_outcome(counts_by_model[model], str(row.get("outcome") or ""), int(row.get("count") or 0))
        for row in hourly_rows:
            model = _clean_text(row.get("model"), limit=120, fallback="未标注模型")
            _add_outcome(
                history_counts[model][str(row.get("hour") or "")],
                str(row.get("outcome") or ""),
                int(row.get("count") or 0),
            )

        errors_by_model: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for payload in error_payloads:
            summary = build_call_summary(payload)
            view = _error_view(summary)
            errors_by_model[view["model"]].append(view)

        all_models = sorted(
            set(counts_by_model) | set(history_counts) | set(errors_by_model),
            key=str.lower,
        )
        models: list[dict[str, Any]] = []
        overall_counts = _empty_counts()
        for model in all_models:
            counts = counts_by_model.get(model, _empty_counts())
            for key in overall_counts:
                overall_counts[key] += counts[key]
            entry = {
                "model": model,
                **_with_health(counts),
                "window": window,
                "recent_errors": errors_by_model.get(model, []),
                "last_error_at": (errors_by_model.get(model) or [{}])[0].get("time") or "",
                "history": [],
            }
            for hour_key in hour_keys:
                hour_counts = history_counts.get(model, {}).get(hour_key, _empty_counts())
                pct, state = _health(hour_counts)
                entry["history"].append({
                    "hour": hour_key,
                    "label": hour_key[11:13] + ":00",
                    **hour_counts,
                    "health_pct": pct,
                    "state": state,
                })
            models.append(entry)
        models.sort(key=lambda item: (
            {"outage": 0, "degraded": 1, "operational": 2, "no_data": 3}.get(item["state"], 4),
            -int(item["calls"]),
            str(item["model"]).lower(),
        ))

        recent_calls: list[dict[str, Any]] = []
        for payload in call_payloads:
            summary = build_call_summary(payload)
            recent_calls.append(_recent_call_view(summary))

        return {
            "schema_version": 1,
            "generated_at": now.isoformat(timespec="seconds"),
            "generated_at_label": now.strftime("%m-%d %H:%M:%S"),
            "window": window,
            "window_label": WINDOW_LABELS[window],
            "timezone": "Asia/Shanghai",
            "overall": _with_health(overall_counts),
            "models": models,
            "recent_calls": recent_calls,
        }


public_status_service = PublicStatusService(log_service.repository)
