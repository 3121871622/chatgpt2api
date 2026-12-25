"""Tests for services.monitor_view.build_monitor_list_view (1.9.75).

The console polls /api/monitor/realtime every 10s and renders only summary rows.
A full snapshot is ~0.8MB (80 recent + 50 slow records, each ~5.9KB); the compact
projection keeps the row fields and drops detail-only payloads (images, timings,
metrics, window, summary, metric labels).  Slow rows keep their slow_metrics.
"""

from __future__ import annotations

import json

from services.monitor_view import build_monitor_list_view

SLOW_METRICS = [
    {
        "key": key,
        "label": label,
        "value_ms": 1000 + index * 500,
        "value_text": f"{1 + index / 10:.1f}s",
        "important": index < 2,
    }
    for index, (key, label) in enumerate([
        ("conversation_stream_ms", "上游生成"),
        ("poll_wait_ms", "等待结果"),
        ("download_ms", "下载"),
        ("resolve_ms", "结果处理"),
        ("store_ms", "存盘"),
        ("upload_ms", "上传"),
        ("bootstrap_ms", "初始化"),
        ("http_ttfb_ms", "HTTP首包"),
        ("http_wait_ms", "HTTP等待"),
        ("sse_first_event_ms", "SSE首事件"),
    ])
]


def _record(call_id: str, *, with_slow_metrics: bool = True) -> dict:
    return {
        "call_id": call_id,
        "status": "success",
        "endpoint": "/v1/images/generations",
        "model": "gpt-image-2",
        "time": "2026-12-16 21:00:00",
        "started_at": "2026-12-16 20:59:30",
        "ended_at": "2026-12-16 21:00:00",
        "updated_at": "2026-12-16 21:00:00",
        "account_email": "user@example.com",
        "previous_account_email": "",
        "duration_ms": 30000,
        "images": {"0": {"url": "https://example.com/a.png", "metrics": {"download_ms": 100}}},
        "timings_ms": {"account_wait_ms": 10, "conversation_stream_ms": 20000},
        "metrics": {"handler_queue_ms": 1, "conversation_stream_ms": 20000},
        "perf": {"x": 1},
        "egress": {"display": "默认"},
        "account_attempt": {"display": "第 1/4 次 · 未切换"},
        "presentation": {
            "status_label": "成功",
            "status_tone": "success",
            "stage_text": "完成",
            "error_text": "",
            "duration_text": "30.0s",
            "metric_digest": "等待入口 1ms / 上游生成 20.0s",
            "egress_text": "默认",
            "account_attempt_text": "第 1/4 次 · 未切换",
            "account_egress_text": "账号 10ms / 出口 2ms",
            "tracked_duration_ms": 30000,
            "untracked_duration_ms": 0,
            "slow_metrics": [dict(item) for item in SLOW_METRICS] if with_slow_metrics else [],
            "slow_reason_code": "primary_metric",
            "slow_reason": "主要耗时在 上游生成 45.0s",
        },
    }


def _full_view() -> dict:
    return {
        "schema_version": 1,
        "updated_at": "2026-12-16 21:00:05",
        "threadpool": {"tokens": 12, "previous_tokens": 9},
        "window": {"completed": 50, "completed_capacity": 100, "events": 10, "event_capacity": 100},
        "summary": {"active": 2, "completed": 50, "success": 49, "failed": 1, "success_rate": 98.0},
        "metric_labels": {"handler_queue_ms": "等待入口", "conversation_stream_ms": "上游生成"},
        "completed_window_text": "窗口 50 / 100",
        "entry_queue_text": "1ms",
        "active_stage_items": [{"label": "生成中", "count": 2}],
        "diagnostic_groups": [
            {"key": "queue", "title": "排队", "meta": "1", "items": [
                {"key": "q", "label": "入口", "value": "1ms", "meta": "", "tone": "muted"},
            ]},
        ],
        "active": [_record("active-1")],
        "recent": [_record(f"recent-{i}") for i in range(80)],
        "slow": [_record(f"slow-{i}") for i in range(50)],
    }


def _size(value: object) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def test_compact_view_drops_detail_only_fields_and_sections() -> None:
    full = _full_view()
    compact = build_monitor_list_view(full)

    assert set(compact) == {
        "schema_version",
        "updated_at",
        "threadpool",
        "completed_window_text",
        "entry_queue_text",
        "active_stage_items",
        "diagnostic_groups",
        "active",
        "recent",
        "slow",
    }
    assert "summary" not in compact and "window" not in compact and "metric_labels" not in compact
    assert compact["threadpool"] == {"tokens": 12}
    assert compact["updated_at"] == full["updated_at"]
    assert compact["diagnostic_groups"] == full["diagnostic_groups"]
    assert compact["active_stage_items"] == full["active_stage_items"]

    expected_fields = {
        "call_id", "status", "endpoint", "model", "ended_at", "updated_at",
        "account_email", "previous_account_email", "presentation",
    }
    for section in ("active", "recent", "slow"):
        for row in compact[section]:
            assert set(row) == expected_fields
            for heavy in ("images", "timings_ms", "metrics", "perf", "egress", "account_attempt"):
                assert heavy not in row
            presentation = row["presentation"]
            assert "duration_text" in presentation and "metric_digest" in presentation
            assert "slow_metrics" in presentation


def test_compact_keeps_slow_metrics_only_for_slow_rows() -> None:
    compact = build_monitor_list_view(_full_view())
    assert compact["recent"][0]["presentation"]["slow_metrics"] == []
    assert compact["active"][0]["presentation"]["slow_metrics"] == []
    assert compact["slow"][0]["presentation"]["slow_metrics"] == SLOW_METRICS


def test_compact_payload_is_much_smaller_for_todays_traffic() -> None:
    full = _full_view()
    compact = build_monitor_list_view(full)
    full_size = _size(full)
    compact_size = _size(compact)
    # ~80 recent + 50 slow records: the synthetic full view is ~250KB while the
    # real production snapshot was ~788KB (real records carry larger images /
    # timings / per-image metrics, all dropped by the compact projection);
    # the compact payload is around half here and less than a quarter in prod.
    # The admin gzip middleware compresses it further.
    assert full_size > 200_000
    assert compact_size < 160_000
    assert compact_size < full_size * 0.6
