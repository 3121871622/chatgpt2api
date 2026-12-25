from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "migrate_legacy_data.py"


import os


def _run(args: list[str]) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env['PYTHONIOENCODING'] = 'utf-8'
    env['PYTHONUTF8'] = '1'
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        encoding='utf-8',
        env=env,
    )


def _build_legacy(root: Path) -> Path:
    """Create a minimal legacy data directory the way the old version stores it."""
    data = root / "legacy" / "data"
    data.mkdir(parents=True)
    connection = sqlite3.connect(str(data / "chatgpt2api.db"))
    try:
        connection.executescript(
            """
            create table accounts (id integer primary key autoincrement,
                                   access_token text unique not null, data text not null);
            create table auth_keys (id integer primary key autoincrement,
                                    key_id text unique not null, data text not null);
            create table storage_revisions (collection text primary key, version integer not null);
            create table system_settings (id integer primary key autoincrement, data text not null);
            create table proxy_configuration (id integer primary key autoincrement, data text not null);
            create table account_group_configuration (id integer primary key autoincrement, data text not null);
            create table call_records (
                sequence integer primary key autoincrement, id text unique not null,
                event_time text, event_day text, type text, outcome text, endpoint text,
                model text, account_email text, conversation_id text, business_kind text,
                search_text text, payload text, inserted_at text
            );
            """
        )
        for index in range(5):
            account = {
                "access_token": f"legacy-token-{index}-{'a' * 20}",
                "status": "正常",
                "type": "free",
                "source_type": "codex",
                "quota": index,
                "management_id": f"acct_legacy{index:04d}",
            }
            connection.execute(
                "insert into accounts (access_token, data) values (?, ?)",
                (account["access_token"], json.dumps(account, ensure_ascii=False)),
            )
        connection.execute(
            "insert into system_settings (data) values (?)",
            (json.dumps({"base_url": "https://legacy.example", "image_retention_hours": 1}),),
        )
        connection.execute(
            "insert into proxy_configuration (data) values (?)",
            (json.dumps({"proxy_groups": [{"id": "pg-1", "name": "美国", "nodes": []}]}),),
        )
        connection.execute(
            "insert into account_group_configuration (data) values (?)",
            (json.dumps({"items": [{"id": "g1", "name": "组一"}]}),),
        )
        for index in range(7):
            connection.execute(
                "insert into call_records (id, event_time, event_day, type, outcome) "
                "values (?, ?, ?, ?, ?)",
                (f"rec-{index}", "2026-08-01 10:00:00", "2026-08-01", "image", "success"),
            )
        connection.commit()
    finally:
        connection.close()
    (data / "image_tasks.json").write_text("{}", encoding="utf-8")
    (data / "images").mkdir()
    (data / "images" / "sample.png").write_bytes(b"png")
    return data


def test_dry_run_writes_nothing(tmp_path: Path) -> None:
    data = _build_legacy(tmp_path)
    target = tmp_path / "target"
    result = _run(["--source", str(data), "--target", str(target), "--dry-run"])
    assert result.returncode == 0, result.stderr
    assert "账号: 5" in result.stdout
    assert not target.exists()


def test_sqlite_migration_copies_records_and_files_without_purging(tmp_path: Path) -> None:
    data = _build_legacy(tmp_path)
    target = tmp_path / "target"
    result = _run(["--source", str(data), "--target", str(target)])
    assert result.returncode == 0, result.stderr

    connection = sqlite3.connect(str(target / "chatgpt2api.db"))
    try:
        accounts = connection.execute("select count(*) from accounts").fetchone()[0]
        records = connection.execute("select count(*) from call_records").fetchone()[0]
        raw = connection.execute("select data from system_settings limit 1").fetchone()[0]
    finally:
        connection.close()

    assert accounts == 5
    assert records == 7
    settings = json.loads(raw)
    # The migration freezes history retention before the first boot.
    assert settings["log_retention_hours"] == 8760
    assert settings["base_url"] == "https://legacy.example"
    # Files travel with the database.
    assert (target / "images" / "sample.png").is_file()
    assert (target / "image_tasks.json").is_file()


def test_existing_target_requires_force(tmp_path: Path) -> None:
    data = _build_legacy(tmp_path)
    target = tmp_path / "target"
    target.mkdir()
    (target / "chatgpt2api.db").write_bytes(b"existing")

    refused = _run(["--source", str(data), "--target", str(target)])
    assert refused.returncode != 0
    assert "--force" in refused.stdout + refused.stderr
    # The existing database is untouched.
    assert (target / "chatgpt2api.db").read_bytes() == b"existing"

    forced = _run(["--source", str(data), "--target", str(target), "--force"])
    assert forced.returncode == 0, forced.stderr
    backups = list(target.glob("chatgpt2api.db.bak-*"))
    assert backups, "force must back up the previous database"
