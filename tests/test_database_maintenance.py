from __future__ import annotations

from pathlib import Path

import pytest

from services.application_database import initialize_application_database
from services.database_maintenance import (
    DatabaseMaintenanceError,
    DatabaseMaintenanceService,
    _normalise_operations,
)


@pytest.fixture()
def service(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> DatabaseMaintenanceService:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    database_url = f"sqlite:///{tmp_path.as_posix()}/chatgpt2api.db"
    initialize_application_database(database_url)
    return DatabaseMaintenanceService(data_dir=tmp_path)


def test_status_reports_sqlite_metrics(service: DatabaseMaintenanceService) -> None:
    status = service.status()
    assert status["backend"] == "sqlite"
    assert status["size_bytes"] > 0
    assert status["page_count"] > 0
    assert status["busy"] is False
    assert status["thresholds"]["fragmentation_percent"] > 0


def test_integrity_check_passes(service: DatabaseMaintenanceService) -> None:
    result = service.run(["check"])
    assert result["ok"] is True
    assert result["integrity"] == {"ok": True, "detail": "ok"}
    assert result["steps"][0]["operation"] == "check"


def test_optimize_and_reindex_run(service: DatabaseMaintenanceService) -> None:
    result = service.run(["optimize", "reindex"])
    assert result["ok"] is True
    statements = [step.get("statement") for step in result["steps"]]
    assert "ANALYZE" in statements
    assert "REINDEX" in statements


def test_compact_vacuums_and_truncates_wal(service: DatabaseMaintenanceService) -> None:
    result = service.run(["compact"])
    assert result["ok"] is True
    statements = [step.get("statement") for step in result["steps"]]
    assert "VACUUM" in statements
    assert any("wal_checkpoint" in str(item) for item in statements)


def test_repair_runs_check_and_compacts(service: DatabaseMaintenanceService) -> None:
    result = service.run(None)
    assert result["ok"] is True
    operations = [step["operation"] for step in result["steps"]]
    assert "check" in operations
    assert result["after"]["size_bytes"] > 0


def test_last_run_is_recorded(service: DatabaseMaintenanceService) -> None:
    assert service.status()["last_run"] is None
    service.run(["check"])
    last = service.status()["last_run"]
    assert last["operations"] == ["check"]


def test_unknown_operation_is_rejected(service: DatabaseMaintenanceService) -> None:
    with pytest.raises(DatabaseMaintenanceError):
        service.run(["drop-everything"])
    with pytest.raises(DatabaseMaintenanceError):
        _normalise_operations(["nope"])


def test_concurrent_run_is_rejected(service: DatabaseMaintenanceService) -> None:
    service._lock.acquire()
    try:
        with pytest.raises(DatabaseMaintenanceError):
            service.run(["check"])
    finally:
        service._lock.release()
