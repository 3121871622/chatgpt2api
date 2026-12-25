from __future__ import annotations

import itertools
import json
import sqlite3
from pathlib import Path

import pytest

from services import local_backup_service
from services.audit_service import AuditService
from services.local_backup_service import LocalBackupService, normalize_config


def _make_db(path: Path, rows: int = 3) -> None:
    conn = sqlite3.connect(path)
    try:
        conn.execute("create table accounts (access_token text primary key)")
        conn.executemany(
            "insert into accounts (access_token) values (?)",
            [(f"token-{index}",) for index in range(rows)],
        )
        conn.commit()
    finally:
        conn.close()


def test_backup_creates_consistent_snapshot_and_prunes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    db_path = data_dir / "chatgpt2api.db"
    _make_db(db_path)

    service = LocalBackupService(data_dir=data_dir)
    service._database_path = lambda: db_path  # type: ignore[method-assign]
    service.save_config({"keep": 2})

    # File names use second-resolution timestamps; inject distinct stamps so the
    # test does not have to sleep for the clock to tick between backups.
    stamp_counter = itertools.count()
    monkeypatch.setattr(
        local_backup_service,
        "_stamp",
        lambda: f"20260101-{next(stamp_counter):06d}",
    )

    first = service.run_once()
    assert first["file"].endswith(".db")
    assert first["size_bytes"] > 0

    for _ in range(2):
        service.run_once()

    names = [item["name"] for item in service.list_backups()]
    assert len(names) == 2, names
    assert first["file"] not in names  # oldest pruned

    snapshot = sqlite3.connect(data_dir / "backups" / names[0])
    try:
        assert snapshot.execute("select count(*) from accounts").fetchone()[0] == 3
    finally:
        snapshot.close()


def test_backup_skips_postgres(tmp_path: Path) -> None:
    service = LocalBackupService(data_dir=tmp_path)
    service._database_path = lambda: None  # type: ignore[method-assign]
    report = service.run_once()
    assert "skipped" in report


def test_backup_config_normalized(tmp_path: Path) -> None:
    service = LocalBackupService(data_dir=tmp_path)
    saved = service.save_config({"interval_hours": 0, "keep": 9999})
    assert saved["interval_hours"] == 1
    assert saved["keep"] == 365
    assert normalize_config({"enabled": True})["enabled"] is True


def test_audit_appends_lists_and_filters(tmp_path: Path) -> None:
    service = AuditService(data_dir=tmp_path)
    service.record("account.delete", target="3 items", detail={"removed": 3})
    service.record("backup.run", target="backup.db")
    service.record("account.batch_reset", target="10 items", detail={"status": "正常"})

    entries = service.list(limit=10)
    assert [entry["action"] for entry in entries] == [
        "account.batch_reset",
        "backup.run",
        "account.delete",
    ]
    only_account = service.list(action="account.")
    assert len(only_account) == 2

    raw = (tmp_path / "audit.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(raw) == 3
    assert json.loads(raw[0])["target"] == "3 items"
