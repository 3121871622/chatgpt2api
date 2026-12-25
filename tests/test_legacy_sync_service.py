from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from services.legacy_sync_service import LegacySyncService


class _StubAccounts:
    def __init__(self) -> None:
        self.tokens: set[str] = set()
        self.added: list[list[str]] = []

    def list_tokens(self) -> list[str]:
        return list(self.tokens)

    def add_accounts(self, tokens, return_items: bool = False) -> dict[str, Any]:
        fresh = [token for token in tokens if token not in self.tokens]
        self.tokens.update(fresh)
        self.added.append(fresh)
        return {"added": len(fresh), "skipped": len(tokens) - len(fresh)}


class _StubConfig:
    def __init__(self, data: dict[str, Any] | None = None) -> None:
        self.data = data or {}
        self.updates: list[dict[str, Any]] = []

    def update(self, mapping: dict[str, Any]) -> dict[str, Any]:
        self.data.update(mapping)
        self.updates.append(dict(mapping))
        return self.data


class _StubRecords:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def append_item(self, item: dict[str, Any]) -> dict[str, Any]:
        self.items.append(item)
        return item


def _build_legacy(
    root: Path,
    *,
    accounts: list[str],
    settings: dict[str, Any] | None = None,
    groups: list[dict[str, Any]] | None = None,
    records: list[dict[str, Any]] | None = None,
    revision: int = 1,
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    db = root / "chatgpt2api.db"
    conn = sqlite3.connect(db)
    try:
        conn.execute("create table accounts (access_token text primary key, data text)")
        for index, token in enumerate(accounts):
            conn.execute(
                "insert into accounts (access_token, data) values (?, ?)",
                (token, json.dumps({"access_token": token, "email": f"user{index}@x.com"})),
            )
        conn.execute("create table storage_revisions (collection text primary key, version integer)")
        conn.execute(
            "insert into storage_revisions (collection, version) values ('accounts', ?)",
            (revision,),
        )
        conn.execute("create table system_settings (id integer primary key, data text)")
        conn.execute(
            "insert into system_settings (data) values (?)",
            (json.dumps(settings or {}),),
        )
        conn.execute("create table account_group_configuration (id text primary key, data text)")
        for group in groups or []:
            conn.execute(
                "insert into account_group_configuration (id, data) values (?, ?)",
                (group["id"], json.dumps(group)),
            )
        conn.execute(
            "create table call_records (sequence integer primary key, payload text)"
        )
        for index, item in enumerate(records or [], start=1):
            conn.execute(
                "insert into call_records (sequence, payload) values (?, ?)",
                (index, json.dumps(item)),
            )
        conn.commit()
    finally:
        conn.close()
    return db


def _service(tmp_path: Path, accounts: _StubAccounts | None = None, config: _StubConfig | None = None):
    accounts = accounts or _StubAccounts()
    config = config or _StubConfig()
    records = _StubRecords()
    handler_tokens: list[list[str]] = []
    service = LegacySyncService(
        data_dir=tmp_path / "state",
        account_service=accounts,
        config_store=config,
        call_record_service=records,
        check_handler=handler_tokens.append,
    )
    return service, accounts, config, records, handler_tokens


def test_sync_imports_accounts_settings_groups_and_records(tmp_path: Path) -> None:
    legacy = _build_legacy(
        tmp_path / "legacy",
        accounts=["tok-a", "tok-b"],
        settings={"base_url": "https://free.example", "image_upscale_enabled": True},
        groups=[{"id": "group-1", "name": "美国"}],
        records=[
            {"id": "log-1", "type": "account", "summary": "ok"},
            {"id": "log-2", "type": "account", "summary": "ok"},
        ],
    )
    service, accounts, config, records, handler = _service(tmp_path)
    accounts.tokens.add("tok-a")  # already present
    service.save_config({"paths": [str(legacy.parent)]})

    result = service.sync(trigger="test")

    assert result["added_accounts"] == 1
    assert "tok-b" in accounts.tokens
    assert config.data["base_url"] == "https://free.example"
    assert config.data["account_groups"][0]["id"] == "group-1"
    assert len(records.items) == 2
    assert handler == [["tok-b"]]
    assert result["queued_checks"] == 1

    # Second run: revision unchanged, nothing new.
    again = service.sync(trigger="test")
    assert again["added_accounts"] == 0
    assert len(records.items) == 2


def test_fill_mode_keeps_existing_and_overwrite_replaces(tmp_path: Path) -> None:
    legacy = _build_legacy(
        tmp_path / "legacy",
        accounts=["tok-a"],
        settings={"base_url": "https://legacy.example", "log_retention_hours": 24},
    )
    config = _StubConfig({"base_url": "https://mine.example"})
    service, _accounts, config, _records, _handler = _service(tmp_path, config=config)
    service.save_config({"paths": [str(legacy.parent)], "sync_settings": "fill"})

    service.sync(trigger="test")
    assert config.data["base_url"] == "https://mine.example"
    assert "log_retention_hours" not in config.data  # protected key

    service.save_config({"sync_settings": "overwrite"})
    service.sync(trigger="test")
    assert config.data["base_url"] == "https://legacy.example"
    assert "log_retention_hours" not in config.data


def test_dry_run_writes_nothing(tmp_path: Path) -> None:
    legacy = _build_legacy(
        tmp_path / "legacy",
        accounts=["tok-a"],
        settings={"base_url": "https://legacy.example"},
        records=[{"id": "log-1", "type": "account"}],
    )
    service, accounts, config, records, handler = _service(tmp_path)
    service.save_config({"paths": [str(legacy.parent)]})

    result = service.sync(trigger="test", dry_run=True)

    assert result["added_accounts"] == 0
    assert accounts.tokens == set()
    assert config.data == {}
    assert records.items == []
    assert handler == []
    assert result["paths"][0]["dry_run_fresh_accounts"] == 1


def test_probe_reports_counts(tmp_path: Path) -> None:
    legacy = _build_legacy(
        tmp_path / "legacy",
        accounts=["tok-a", "tok-b"],
        settings={"base_url": "x"},
        groups=[{"id": "g1"}],
        records=[{"id": "log-1"}],
    )
    service, accounts, _config, _records, _handler = _service(tmp_path)
    accounts.tokens.add("tok-a")
    service.save_config({"paths": [str(legacy.parent), str(tmp_path / "missing")]})

    probes = service.probe()

    assert probes[0]["exists"] is True
    assert probes[0]["accounts"] == 2
    assert probes[0]["fresh_accounts"] == 1
    assert probes[0]["settings_keys"] == 1
    assert probes[0]["account_groups"] == 1
    assert probes[0]["call_records"] == 1
    assert probes[1]["exists"] is False


def test_config_is_normalized(tmp_path: Path) -> None:
    service, _accounts, _config, _records, _handler = _service(tmp_path)
    saved = service.save_config(
        {
            "paths": ["/a", "/a", " /b "],
            "interval_seconds": 5,
            "sync_settings": "bogus",
            "check_per_run": 999999,
        }
    )
    assert saved["paths"] == ["/a", "/b"]
    assert saved["interval_seconds"] == 60
    assert saved["sync_settings"] == "fill"
    assert saved["check_per_run"] == 5000
