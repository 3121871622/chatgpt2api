from __future__ import annotations

from services.legacy_sync_service import LegacySyncService


def test_records_uses_the_application_log_service() -> None:
    service = LegacySyncService()
    records = service._records()
    assert callable(getattr(records, "append_item", None))
