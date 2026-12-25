from __future__ import annotations

import io
import json
import sqlite3
from pathlib import Path

import pytest

from services.legacy_sync_service import LegacySyncService


class _StubAccounts:
    def __init__(self) -> None:
        self.tokens: set[str] = set()
        self.added: list[str] = []

    def list_tokens(self) -> list[str]:
        return list(self.tokens)

    def add_accounts(self, tokens, return_items: bool = False) -> dict:
        fresh = [token for token in tokens if token not in self.tokens]
        self.tokens.update(fresh)
        self.added.extend(fresh)
        return {"added": len(fresh), "skipped": len(tokens) - len(fresh)}


class _StubConfig:
    def __init__(self, data: dict | None = None) -> None:
        self.data = data or {}
        self.updates: list[dict] = []

    def update(self, mapping: dict) -> dict:
        self.data.update(mapping)
        self.updates.append(dict(mapping))
        return self.data


class _StubRecords:
    def __init__(self) -> None:
        self.items: list[dict] = []

    def append_item(self, item: dict) -> dict:
        self.items.append(item)
        return item


def _build_db(path: Path) -> bytes:
    conn = sqlite3.connect(path)
    try:
        conn.execute("create table accounts (access_token text primary key, data text)")
        for index in range(3):
            conn.execute(
                "insert into accounts (access_token, data) values (?, ?)",
                (
                    f"tok-{index}",
                    json.dumps({
                        "access_token": f"tok-{index}",
                        "management_id": f"id-{index}",
                        "email": f"user{index}@example.com",
                        "status": "正常",
                    }),
                ),
            )
        conn.execute("create table system_settings (id integer primary key, data text)")
        conn.execute(
            "insert into system_settings (data) values (?)",
            (json.dumps({"base_url": "https://legacy.example", "log_retention_hours": 24}),),
        )
        conn.execute("create table account_group_configuration (id text primary key, data text)")
        conn.execute(
            "insert into account_group_configuration (id, data) values (?, ?)",
            ("g1", json.dumps({"id": "g1", "name": "legacy"})),
        )
        conn.execute("create table call_records (sequence integer primary key, payload text)")
        for index in range(1, 4):
            conn.execute(
                "insert into call_records (sequence, payload) values (?, ?)",
                (index, json.dumps({"id": f"log-{index}", "type": "account", "summary": "x"})),
            )
        conn.commit()
    finally:
        conn.close()
    return path.read_bytes()


def _service(tmp_path: Path):
    accounts = _StubAccounts()
    config = _StubConfig()
    records = _StubRecords()
    service = LegacySyncService(
        data_dir=tmp_path / "state",
        account_service=accounts,
        config_store=config,
        call_record_service=records,
    )
    return service, accounts, config, records


def test_upload_validates_and_lists(tmp_path: Path) -> None:
    service, _accounts, _config, _records = _service(tmp_path)
    data = _build_db(tmp_path / "legacy.db")

    summary = service.save_upload("chatgpt2api.db", io.BytesIO(data))
    assert summary["accounts"] == 3
    assert summary["settings_keys"] == 2
    assert summary["account_groups"] == 1
    assert summary["call_records"] == 3
    assert summary["size_bytes"] == len(data)

    listed = service.list_imports()
    assert len(listed) == 1
    assert listed[0]["import_id"] == summary["import_id"]


def test_upload_rejects_non_sqlite(tmp_path: Path) -> None:
    service, *_ = _service(tmp_path)
    with pytest.raises(ValueError):
        service.save_upload("x.db", io.BytesIO(b"not a database"))


def test_upload_rejects_missing_accounts_table(tmp_path: Path) -> None:
    service, *_ = _service(tmp_path)
    path = tmp_path / "empty.db"
    conn = sqlite3.connect(path)
    conn.execute("create table other (id integer)")
    conn.commit()
    conn.close()
    with pytest.raises(ValueError):
        service.save_upload("empty.db", io.BytesIO(path.read_bytes()))


def test_preview_accounts_with_keyword(tmp_path: Path) -> None:
    service, _accounts, _config, _records = _service(tmp_path)
    summary = service.save_upload("db", io.BytesIO(_build_db(tmp_path / "legacy.db")))
    preview = service.preview_accounts(summary["import_id"], keyword="user1")
    assert preview["total"] == 1
    assert preview["items"][0]["email"] == "user1@example.com"


def test_import_selected_accounts_and_settings(tmp_path: Path) -> None:
    service, accounts, config, records = _service(tmp_path)
    summary = service.save_upload("db", io.BytesIO(_build_db(tmp_path / "legacy.db")))
    import_id = summary["import_id"]
    accounts.tokens.add("tok-0")  # already present

    dry = service.import_selection(
        import_id,
        {
            "accounts": {"enabled": True, "mode": "selected", "account_ids": ["id-1"]},
            "settings": {"enabled": True, "mode": "fill", "keys": []},
            "account_groups": True,
        },
        dry_run=True,
    )
    assert dry["accounts_added"] == 1
    assert accounts.tokens == {"tok-0"}

    result = service.import_selection(
        import_id,
        {
            "accounts": {"enabled": True, "mode": "selected", "account_ids": ["ID-1"]},
            "settings": {"enabled": True, "mode": "fill", "keys": []},
            "account_groups": True,
            "call_records": True,
        },
    )
    assert result["accounts_added"] == 1
    assert accounts.tokens == {"tok-0", "tok-1"}
    assert config.data["base_url"] == "https://legacy.example"
    assert config.data["account_groups"][0]["id"] == "g1"
    assert result["call_records_imported"] == 3
    assert len(records.items) == 3


def test_import_all_skips_existing_and_protects_keys(tmp_path: Path) -> None:
    service, accounts, config, _records = _service(tmp_path)
    accounts.tokens.add("tok-0")
    config.data = {"base_url": "https://mine.example"}
    summary = service.save_upload("db", io.BytesIO(_build_db(tmp_path / "legacy.db")))

    result = service.import_selection(
        summary["import_id"],
        {
            "accounts": {"enabled": True, "mode": "all"},
            "settings": {"enabled": True, "mode": "overwrite"},
        },
    )
    # overwrite applies legacy values, but internal keys stay protected
    assert "base_url" in result["settings_updated"]
    assert config.data["base_url"] == "https://legacy.example"
    assert "log_retention_hours" not in config.data
    # only the two missing tokens were added
    assert result["accounts_added"] == 2


def test_import_rejects_missing_file(tmp_path: Path) -> None:
    service, *_ = _service(tmp_path)
    with pytest.raises(ValueError):
        service.import_selection("missing", {})


def test_delete_import(tmp_path: Path) -> None:
    service, *_ = _service(tmp_path)
    summary = service.save_upload("db", io.BytesIO(_build_db(tmp_path / "legacy.db")))
    assert service.delete_import(summary["import_id"]) is True
    assert service.list_imports() == []
    assert service.delete_import(summary["import_id"]) is False
