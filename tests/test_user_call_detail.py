"""User usage-log duration / detailed-result projection tests (1.9.100)."""
from __future__ import annotations

import services.user_call_detail_service as detail_module
from services.call_record_service import CallRecordService
from services.storage.call_record_repository import CallRecordRepository
from services.user_billing_service import UserBillingService
from utils.timezone import beijing_now


def test_enrich_usage_items_adds_duration_and_safe_result(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'usage-detail.db').as_posix()}"
    repository = CallRecordRepository(url)
    calls = CallRecordService(repository)
    now = beijing_now().replace(microsecond=0)
    call_id = "call-usage-detail-1"
    record_id = "full-uuid-record-identifier-1"
    calls.append_item({
        "id": record_id,
        "time": now.strftime("%Y-%m-%d %H:%M:%S"),
        "type": "call",
        "summary": "private summary",
        "detail": {
            "call_id": call_id,
            "endpoint": "/v1/images/generations",
            "model": "gpt-image-2",
            "status": "success",
            "outcome": "success",
            "status_code": 200,
            "duration_ms": 2345,
            "account_email": "private@example.com",
            "summary": "private summary",
            "image_requested_count": 1,
            "image_succeeded_count": 1,
            "image_failed_count": 0,
            "attempt_count": 1,
            "switch_count": 0,
        },
    })
    monkeypatch.setattr(detail_module, "user_billing_service", UserBillingService(url))
    items = [{
        "call_id": call_id,
        "model": "gpt-image-2",
        "status": "free",
        "amount_cents": 0,
    }]
    out = detail_module.enrich_usage_items(items)
    row = out[0]
    assert row["duration_ms"] == 2345
    assert row["outcome"] == "success"
    assert row["status_code"] == 200
    assert row["image_requested_count"] == 1
    assert row["image_succeeded_count"] == 1
    assert "attempt_count" in row
    assert "生成" in row["result_text"]
    assert "account_email" not in row
    assert "private@example.com" not in str(row)
    assert "private summary" not in str(row)
