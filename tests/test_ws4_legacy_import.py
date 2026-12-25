"""WS4 — 旧版 SQLite 上传与自选导入的回归测试。

覆盖范围：
1. 上传校验：SQLite 头、accounts 表/schema、体积上限、临时文件清理；
2. 自选导入：account_id / email 精确匹配（大小写、空值、重复 token、跳过统计）；
3. 设置导入：fill/overwrite、键过滤、内部保护键、坏值降级；
4. 日志 watermark：失败不推进、恢复后不丢不重；
5. 导入文件删除 / 列表 / import_id 路径穿越；
6. 大库预览：分页不整表加载，关键字只解析候选行。
"""

from __future__ import annotations

import io
import json
import os
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

import pytest

import services.legacy_sync_service as legacy_module
from services.legacy_sync_service import LegacySyncService, SQLITE_HEADER

MILLION = 1024 * 1024


# --------------------------------------------------------------------------- stubs


class _StubAccounts:
    def __init__(self) -> None:
        self.tokens: list[str] = []

    def list_tokens(self) -> list[str]:
        return list(self.tokens)

    def add_accounts(self, tokens, return_items: bool = False) -> dict[str, Any]:
        requested = list(tokens)
        added: list[str] = []
        for token in requested:
            if token not in self.tokens and token not in added:
                added.append(token)
        self.tokens.extend(added)
        return {"added": len(added), "skipped": len(requested) - len(added)}


class _ValidatingConfig:
    """Mimics ``ConfigStore.update`` transaction/validation rules."""

    PROXY_KEYS = {
        "proxy",
        "fallback_proxy",
        "proxy_profiles",
        "proxy_groups",
        "proxy_configuration",
    }

    def __init__(self, data: dict[str, Any] | None = None) -> None:
        self.data = dict(data or {})
        self.updates: list[dict[str, Any]] = []

    def reload_if_changed(self) -> None:
        return None

    def update(self, mapping: dict[str, Any]) -> dict[str, Any]:
        updates = dict(mapping or {})
        if self.PROXY_KEYS.intersection(updates):
            raise ValueError(
                "proxy configuration must be updated through ProxyManagementService"
            )
        if "account_groups" in updates and len(updates) > 1:
            raise ValueError(
                "account groups and system settings have separate transaction boundaries"
            )
        if "image_storage" in updates:
            raise ValueError("invalid image storage payload")
        self.data.update(updates)
        self.updates.append(dict(updates))
        return self.data


class _FlakyRecords:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []
        self.fail_all = False
        self.fail_ids: set[str] = set()

    def append_item(self, item: dict[str, Any]) -> dict[str, Any]:
        if self.fail_all or str(item.get("id")) in self.fail_ids:
            raise RuntimeError("records backend unavailable")
        self.items.append(item)
        return item


class _RecordingConnection:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self.statements: list[str] = []

    def execute(self, sql: str, params: Any = ()):
        self.statements.append(" ".join(str(sql).split()))
        return self._conn.execute(sql, params)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._conn, name)


class _GuardedStream(io.BytesIO):
    """Fail the test if the uploader keeps reading far past the size cap."""

    def __init__(self, data: bytes, *, max_read: int) -> None:
        super().__init__(data)
        self.max_read = max_read
        self.consumed = 0

    def read(self, size: int = -1) -> bytes:
        chunk = super().read(size)
        self.consumed += len(chunk)
        if self.consumed > self.max_read:
            raise AssertionError("upload read past the size guard")
        return chunk


# ------------------------------------------------------------------------ helpers


def _service(
    tmp_path: Path,
    *,
    accounts: _StubAccounts | None = None,
    config: _ValidatingConfig | None = None,
    records: _FlakyRecords | None = None,
    data_dir: Path | None = None,
):
    accounts = accounts or _StubAccounts()
    config = config or _ValidatingConfig()
    records = records or _FlakyRecords()
    service = LegacySyncService(
        data_dir=data_dir or (tmp_path / "state"),
        account_service=accounts,
        config_store=config,
        call_record_service=records,
    )
    return service, accounts, config, records


def _imports_dir(service: LegacySyncService) -> Path:
    return service._imports_dir()


def _import_state(service: LegacySyncService) -> dict[str, Any]:
    path = service._import_state_path()
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _build_db(
    path: Path,
    *,
    accounts: list[tuple[str, dict[str, Any]]] | None = None,
    accounts_schema: str = (
        "create table accounts (access_token text primary key, data text)"
    ),
    settings: dict[str, Any] | None = None,
    groups: list[dict[str, Any]] | None = None,
    records: list[dict[str, Any]] | None = None,
) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.execute(accounts_schema)
        for token, data in accounts or []:
            conn.execute(
                "insert into accounts (access_token, data) values (?, ?)",
                (token, json.dumps(data, ensure_ascii=False)),
            )
        if settings is not None:
            conn.execute("create table system_settings (id integer primary key, data text)")
            conn.execute(
                "insert into system_settings (data) values (?)",
                (json.dumps(settings, ensure_ascii=False),),
            )
        if groups is not None:
            conn.execute(
                "create table account_group_configuration (id text primary key, data text)"
            )
            for group in groups:
                conn.execute(
                    "insert into account_group_configuration (id, data) values (?, ?)",
                    (group["id"], json.dumps(group, ensure_ascii=False)),
                )
        if records is not None:
            conn.execute("create table call_records (sequence integer primary key, payload text)")
            for index, item in enumerate(records, start=1):
                conn.execute(
                    "insert into call_records (sequence, payload) values (?, ?)",
                    (index, json.dumps(item, ensure_ascii=False)),
                )
        conn.commit()
    finally:
        conn.close()
    return path.read_bytes()


def _upload(service: LegacySyncService, data: bytes, name: str = "chatgpt2api.db") -> dict[str, Any]:
    return service.save_upload(name, io.BytesIO(data))


def _account_rows(count: int) -> list[tuple[str, dict[str, Any]]]:
    return [
        (
            f"tok-{index}",
            {
                "management_id": f"id-{index}",
                "email": f"user{index}@example.com",
                "status": "正常",
            },
        )
        for index in range(count)
    ]


# ------------------------------------------------------------------- upload guard


def test_upload_rejects_non_sqlite_and_cleans_partial_file(tmp_path: Path) -> None:
    service, *_ = _service(tmp_path)

    with pytest.raises(ValueError):
        _upload(service, b"not a database at all")

    assert _imports_dir(service).is_dir()
    assert list(_imports_dir(service).iterdir()) == []


def test_upload_rejects_corrupt_sqlite_with_valid_header(tmp_path: Path) -> None:
    service, *_ = _service(tmp_path)

    with pytest.raises(ValueError):
        _upload(service, SQLITE_HEADER + b"\x00" * 4096)

    assert list(_imports_dir(service).iterdir()) == []
    assert service.list_imports() == []


def test_upload_rejects_empty_file(tmp_path: Path) -> None:
    service, *_ = _service(tmp_path)

    with pytest.raises(ValueError, match="为空"):
        _upload(service, b"")

    assert list(_imports_dir(service).iterdir()) == []


def test_upload_enforces_size_cap_and_stops_reading(tmp_path: Path) -> None:
    service, *_ = _service(tmp_path)
    payload = SQLITE_HEADER + b"\x00" * (4 * MILLION)
    stream = _GuardedStream(payload, max_read=3 * MILLION)

    with pytest.raises(ValueError, match="1KB"):
        service.save_upload("big.db", stream, max_bytes=1024)

    assert stream.consumed <= 3 * MILLION
    assert list(_imports_dir(service).iterdir()) == []


def test_upload_stream_error_cleans_partial_file(tmp_path: Path) -> None:
    class _BrokenStream:
        def __init__(self) -> None:
            self.calls = 0

        def read(self, size: int = -1) -> bytes:
            self.calls += 1
            if self.calls == 1:
                return SQLITE_HEADER + b"\x00" * 512
            raise OSError("client disconnected")

    service, *_ = _service(tmp_path)
    with pytest.raises(OSError):
        service.save_upload("broken.db", _BrokenStream())
    assert list(_imports_dir(service).iterdir()) == []


def test_upload_rejects_missing_accounts_table(tmp_path: Path) -> None:
    service, *_ = _service(tmp_path)
    path = tmp_path / "other.db"
    conn = sqlite3.connect(path)
    conn.execute("create table other (id integer)")
    conn.commit()
    conn.close()

    with pytest.raises(ValueError, match="accounts"):
        _upload(service, path.read_bytes())
    assert list(_imports_dir(service).iterdir()) == []


def test_upload_rejects_accounts_without_access_token_column(tmp_path: Path) -> None:
    service, *_ = _service(tmp_path)
    path = tmp_path / "no_token.db"
    conn = sqlite3.connect(path)
    conn.execute("create table accounts (id integer primary key, name text)")
    conn.execute("insert into accounts (name) values ('x')")
    conn.commit()
    conn.close()

    with pytest.raises(ValueError, match="access_token"):
        _upload(service, path.read_bytes())
    assert list(_imports_dir(service).iterdir()) == []


def test_upload_accepts_accounts_without_data_column(tmp_path: Path) -> None:
    service, accounts, _config, _records = _service(tmp_path)
    path = tmp_path / "token_only.db"
    conn = sqlite3.connect(path)
    conn.execute("create table accounts (access_token text primary key)")
    conn.execute("insert into accounts (access_token) values ('tok-only')")
    conn.commit()
    conn.close()

    summary = _upload(service, path.read_bytes())
    assert summary["accounts"] == 1
    assert summary["settings_keys"] == 0

    preview = service.preview_accounts(summary["import_id"])
    assert preview["total"] == 1
    assert preview["items"][0]["account_id"] == ""
    assert preview["items"][0]["email"] == ""

    result = service.import_selection(
        summary["import_id"], {"accounts": {"enabled": True, "mode": "all"}}
    )
    assert result["accounts_added"] == 1
    assert accounts.tokens == ["tok-only"]


def test_upload_keeps_filename_clean_and_reports_metadata(tmp_path: Path) -> None:
    service, *_ = _service(tmp_path)
    data = _build_db(
        tmp_path / "legacy.db",
        accounts=_account_rows(3),
        settings={"base_url": "https://legacy.example"},
        groups=[{"id": "g1", "name": "legacy"}],
        records=[{"id": "log-1", "type": "account"}],
    )

    summary = _upload(service, data, name="C:\\fakepath\\..\\legacy copy.db")

    assert summary["filename"] == "legacy copy.db"
    assert summary["accounts"] == 3
    assert summary["settings_keys"] == 1
    assert summary["account_groups"] == 1
    assert summary["call_records"] == 1
    assert summary["size_bytes"] == len(data)

    files = {path.name for path in _imports_dir(service).iterdir()}
    assert files == {f"{summary['import_id']}.db"}

    listed = service.list_imports()
    assert listed[0]["import_id"] == summary["import_id"]
    assert listed[0]["filename"] == "legacy copy.db"
    assert listed[0]["accounts"] == 3


def test_upload_cleans_stale_partial_files(tmp_path: Path) -> None:
    service, *_ = _service(tmp_path)
    imports = _imports_dir(service)
    imports.mkdir(parents=True, exist_ok=True)
    stale = imports / f".{uuid.uuid4()}.db.part"
    stale.write_bytes(b"partial")
    old = time.time() - 7200
    os.utime(stale, (old, old))

    _upload(
        service,
        _build_db(tmp_path / "legacy.db", accounts=_account_rows(1)),
    )

    assert not stale.exists()


# -------------------------------------------------------------- preview / paging


def test_preview_paginates_with_sql_limit_instead_of_full_table(tmp_path: Path, monkeypatch) -> None:
    service, *_ = _service(tmp_path)
    summary = _upload(
        service,
        _build_db(tmp_path / "many.db", accounts=_account_rows(500)),
    )
    opened: list[_RecordingConnection] = []
    real_open = legacy_module._open_readonly

    def recording_open(path, **kwargs):
        conn = _RecordingConnection(real_open(path, **kwargs))
        opened.append(conn)
        return conn

    monkeypatch.setattr(legacy_module, "_open_readonly", recording_open)

    preview = service.preview_accounts(summary["import_id"], page=2, page_size=20)

    assert preview["total"] == 500
    assert preview["page"] == 2
    assert len(preview["items"]) == 20
    assert preview["items"][0]["email"] == "user20@example.com"
    assert preview["items"][0]["account_id"] == "id-20"

    account_sql = [
        sql for sql in opened[0].statements if " from accounts" in sql
    ]
    assert account_sql
    assert any("limit ? offset ?" in sql for sql in account_sql)
    # The page query must be limited; only count(*) may scan the table.
    page_queries = [sql for sql in account_sql if "count(" not in sql]
    assert page_queries
    assert all("limit ? offset ?" in sql for sql in page_queries)


def test_preview_keyword_only_decodes_candidate_rows(tmp_path: Path, monkeypatch) -> None:
    service, *_ = _service(tmp_path)
    summary = _upload(
        service,
        _build_db(tmp_path / "many.db", accounts=_account_rows(500)),
    )
    calls = {"count": 0}
    real_parse = legacy_module._parse_account_payload

    def counting_parse(payload: object) -> dict[str, Any]:
        calls["count"] += 1
        return real_parse(payload)

    monkeypatch.setattr(legacy_module, "_parse_account_payload", counting_parse)

    preview = service.preview_accounts(summary["import_id"], keyword="user499")

    assert preview["total"] == 1
    assert preview["items"][0]["email"] == "user499@example.com"
    assert calls["count"] == 1

    by_id = service.preview_accounts(summary["import_id"], keyword="ID-499")
    assert by_id["total"] == 1
    assert by_id["items"][0]["account_id"] == "id-499"


def test_preview_keyword_is_case_insensitive_and_reports_empty(tmp_path: Path) -> None:
    service, *_ = _service(tmp_path)
    summary = _upload(
        service,
        _build_db(
            tmp_path / "legacy.db",
            accounts=[
                ("tok-1", {"management_id": "ID-AAA", "email": "Mixed@Example.COM"}),
                ("tok-2", {"management_id": "id-bbb", "email": "other@example.com"}),
            ],
        ),
    )

    assert service.preview_accounts(summary["import_id"], keyword="mixed@example")["total"] == 1
    assert service.preview_accounts(summary["import_id"], keyword="id-aaa")["total"] == 1
    empty = service.preview_accounts(summary["import_id"], keyword="absent")
    assert empty["total"] == 0
    assert empty["items"] == []


def test_preview_missing_or_corrupt_import_raises_value_error(tmp_path: Path) -> None:
    service, *_ = _service(tmp_path)
    with pytest.raises(ValueError):
        service.preview_accounts("missing")

    imports = _imports_dir(service)
    imports.mkdir(parents=True, exist_ok=True)
    broken_id = "00000000-0000-4000-8000-000000000000"
    (imports / f"{broken_id}.db").write_bytes(SQLITE_HEADER + b"\x00" * 2048)
    with pytest.raises(ValueError):
        service.preview_accounts(broken_id)
    with pytest.raises(ValueError):
        service.import_selection(broken_id, {})


# ------------------------------------------------------------------ selection


def _selected(**overrides: Any) -> dict[str, Any]:
    options = {
        "enabled": True,
        "mode": "selected",
        "account_ids": [],
        "emails": [],
    }
    options.update(overrides)
    return {"accounts": options}


def test_selected_matching_handles_case_empty_email_and_id_fallback(tmp_path: Path) -> None:
    service, accounts, _config, _records = _service(tmp_path)
    summary = _upload(
        service,
        _build_db(
            tmp_path / "legacy.db",
            accounts=[
                ("tok-empty-1", {"management_id": "id-1", "email": ""}),
                ("tok-empty-2", {"management_id": "id-2", "email": ""}),
                ("tok-upper", {"management_id": "ID-3", "email": "UPPER@EXAMPLE.COM"}),
                ("tok-alt", {"id": "legacy-4", "email": "alt@example.com"}),
                ("tok-noemail", {"account_id": "acc-5"}),
            ],
        ),
    )
    import_id = summary["import_id"]

    def dry(options: dict[str, Any]) -> int:
        return service.import_selection(import_id, options, dry_run=True)["accounts_added"]

    # An empty email selector must not act as a wildcard for empty legacy emails.
    assert dry(_selected(emails=[""])) == 0
    assert dry(_selected(emails=[None])) == 0
    assert dry(_selected(emails=["upper@example.com"])) == 1
    assert dry(_selected(account_ids=["id-3"])) == 1
    assert dry(_selected(account_ids=["legacy-4"])) == 1
    assert dry(_selected(account_ids=["acc-5"])) == 1
    assert dry(_selected(account_ids=["id-2", "nope"])) == 1
    assert dry(_selected(account_ids=["id-1", None], emails=["alt@example.com"])) == 2

    result = service.import_selection(import_id, _selected(account_ids=["id-1"], emails=["upper@example.com"]))
    assert result["accounts_added"] == 2
    assert sorted(accounts.tokens) == ["tok-empty-1", "tok-upper"]


def test_selected_unknown_mode_does_not_import_everything(tmp_path: Path) -> None:
    service, accounts, _config, _records = _service(tmp_path)
    summary = _upload(
        service,
        _build_db(tmp_path / "legacy.db", accounts=_account_rows(3)),
    )

    result = service.import_selection(
        summary["import_id"],
        {"accounts": {"enabled": True, "mode": "selecetd", "account_ids": []}},
    )

    assert result["accounts_added"] == 0
    assert accounts.tokens == []


def test_import_dedupes_tokens_and_counts_existing_as_skipped(tmp_path: Path) -> None:
    accounts = _StubAccounts()
    accounts.tokens = ["tok-b"]
    service, accounts, _config, _records = _service(tmp_path, accounts=accounts)
    summary = _upload(
        service,
        _build_db(
            tmp_path / "legacy.db",
            accounts_schema="create table accounts (access_token text, data text)",
            accounts=[
                ("tok-a", {"management_id": "id-1"}),
                (" tok-a ", {"management_id": "id-2"}),
                ("tok-b", {"management_id": "id-3"}),
                ("tok-a", {"management_id": "id-4"}),
                ("", {"management_id": "id-5"}),
                ("   ", {"management_id": "id-6"}),
            ],
        ),
    )

    dry = service.import_selection(
        summary["import_id"], {"accounts": {"enabled": True, "mode": "all"}}, dry_run=True
    )
    assert dry["accounts_added"] == 1
    assert dry["accounts_skipped"] == 1
    assert accounts.tokens == ["tok-b"]

    real = service.import_selection(
        summary["import_id"], {"accounts": {"enabled": True, "mode": "all"}}
    )
    assert real["accounts_added"] == 1
    assert real["accounts_skipped"] == 1
    assert real["accounts_added"] + real["accounts_skipped"] == 2
    assert accounts.tokens == ["tok-b", "tok-a"]


def test_dry_run_writes_nothing(tmp_path: Path) -> None:
    service, accounts, config, records = _service(tmp_path)
    summary = _upload(
        service,
        _build_db(
            tmp_path / "legacy.db",
            accounts=_account_rows(2),
            settings={"base_url": "https://legacy.example"},
            groups=[{"id": "g1"}],
            records=[{"id": "log-1"}, {"id": "log-2"}],
        ),
    )

    result = service.import_selection(
        summary["import_id"],
        {
            "accounts": {"enabled": True, "mode": "all"},
            "settings": {"enabled": True, "mode": "overwrite", "keys": []},
            "account_groups": True,
            "call_records": True,
        },
        dry_run=True,
    )

    assert result["dry_run"] is True
    assert result["accounts_added"] == 2
    assert result["settings_updated"] == ["base_url"]
    assert result["groups_added"] == 1
    assert result["call_records_imported"] == 2
    assert accounts.tokens == []
    assert config.data == {}
    assert records.items == []
    assert int((_import_state(service).get(summary["import_id"]) or {}).get("call_sequence") or 0) == 0


# -------------------------------------------------------------------- settings


def test_settings_import_protects_internal_keys_and_handles_proxy_keys(tmp_path: Path) -> None:
    config = _ValidatingConfig(
        {"base_url": "https://mine.example", "account_groups": [{"id": "mine-group"}]}
    )
    service, _accounts, config, _records = _service(tmp_path, config=config)
    summary = _upload(
        service,
        _build_db(
            tmp_path / "legacy.db",
            accounts=[("tok-1", {"management_id": "id-1"})],
            settings={
                "base_url": "https://legacy.example",
                "fallback_proxy": "http://proxy:3128",
                "proxy": "http://proxy",
                "account_groups": [{"id": "legacy-group"}],
                "auth-key": "legacy-key",
                "log_retention_hours": 999,
                "_internal": True,
                "auto_check_interval": 42,
            },
        ),
    )
    import_id = summary["import_id"]

    fill = service.import_selection(
        import_id,
        {"settings": {"enabled": True, "mode": "fill", "keys": []}},
        dry_run=True,
    )
    assert fill["settings_updated"] == ["auto_check_interval"]

    overwrite = service.import_selection(
        import_id, {"settings": {"enabled": True, "mode": "overwrite"}}
    )
    assert overwrite["settings_updated"] == ["base_url", "auto_check_interval"]
    assert config.data["base_url"] == "https://legacy.example"
    assert config.data["auto_check_interval"] == 42
    for protected in (
        "fallback_proxy",
        "proxy",
        "auth-key",
        "log_retention_hours",
        "_internal",
    ):
        assert protected not in config.data
    assert config.data["account_groups"] == [{"id": "mine-group"}]
    assert all(not _ValidatingConfig.PROXY_KEYS.intersection(update) for update in config.updates)


def test_settings_keys_filter_limits_import_and_keeps_protection(tmp_path: Path) -> None:
    service, _accounts, config, _records = _service(tmp_path)
    summary = _upload(
        service,
        _build_db(
            tmp_path / "legacy.db",
            accounts=[("tok-1", {"management_id": "id-1"})],
            settings={
                "base_url": "https://legacy.example",
                "image_upscale_enabled": True,
                "log_retention_hours": 12,
            },
        ),
    )
    import_id = summary["import_id"]

    filtered = service.import_selection(
        import_id,
        {"settings": {"enabled": True, "mode": "overwrite", "keys": ["base_url"]}},
    )
    assert filtered["settings_updated"] == ["base_url"]
    assert config.data == {"base_url": "https://legacy.example"}

    string_filtered = service.import_selection(
        import_id,
        {"settings": {"enabled": True, "mode": "overwrite", "keys": "image_upscale_enabled"}},
    )
    assert string_filtered["settings_updated"] == ["image_upscale_enabled"]
    assert config.data["image_upscale_enabled"] is True
    assert "log_retention_hours" not in config.data


def test_settings_malformed_key_selector_imports_nothing(tmp_path: Path) -> None:
    service, _accounts, config, _records = _service(tmp_path)
    summary = _upload(
        service,
        _build_db(
            tmp_path / "legacy.db",
            accounts=[("tok-1", {"management_id": "id-1"})],
            settings={"base_url": "https://legacy.example"},
        ),
    )

    result = service.import_selection(
        summary["import_id"],
        {"settings": {"enabled": True, "mode": "overwrite", "keys": {"base_url": True}}},
    )

    assert result["settings_updated"] == []
    assert config.data == {}


def test_settings_bad_batch_falls_back_to_per_key_writes(tmp_path: Path) -> None:
    service, _accounts, config, _records = _service(tmp_path)
    summary = _upload(
        service,
        _build_db(
            tmp_path / "legacy.db",
            accounts=[("tok-1", {"management_id": "id-1"})],
            settings={
                "base_url": "https://legacy.example",
                "image_storage": {"enabled": True},
            },
        ),
    )

    result = service.import_selection(
        summary["import_id"],
        {"settings": {"enabled": True, "mode": "overwrite"}},
    )

    assert result["settings_updated"] == ["base_url"]
    assert config.data == {"base_url": "https://legacy.example"}
    assert all("image_storage" not in update for update in config.updates)


def test_groups_and_settings_are_written_in_separate_transactions(tmp_path: Path) -> None:
    config = _ValidatingConfig({"account_groups": [{"id": "mine-group"}]})
    service, _accounts, config, _records = _service(tmp_path, config=config)
    summary = _upload(
        service,
        _build_db(
            tmp_path / "legacy.db",
            accounts=[("tok-1", {"management_id": "id-1"})],
            settings={
                "base_url": "https://legacy.example",
                "account_groups": [{"id": "bogus-group"}],
            },
            groups=[{"id": "legacy-group", "name": "legacy"}],
        ),
    )

    result = service.import_selection(
        summary["import_id"],
        {
            "settings": {"enabled": True, "mode": "overwrite"},
            "account_groups": True,
        },
    )

    assert result["settings_updated"] == ["base_url"]
    assert result["groups_added"] == 1
    assert [group["id"] for group in config.data["account_groups"]] == [
        "mine-group",
        "legacy-group",
    ]
    assert all(len(update) == 1 for update in config.updates)


# ------------------------------------------------------------- log watermarks


def _record_db(path: Path, count: int = 3) -> bytes:
    return _build_db(
        path,
        accounts=[("tok-log", {"management_id": "id-log"})],
        records=[{"id": f"log-{index}", "type": "account"} for index in range(1, count + 1)],
    )


def test_call_records_watermark_not_advanced_on_failure(tmp_path: Path) -> None:
    records = _FlakyRecords()
    records.fail_all = True
    service, _accounts, _config, records = _service(tmp_path, records=records)
    summary = _upload(service, _record_db(tmp_path / "logs.db"))
    import_id = summary["import_id"]

    first = service.import_selection(import_id, {"call_records": True})
    assert first["call_records_imported"] == 0
    assert records.items == []
    assert int((_import_state(service).get(import_id) or {}).get("call_sequence") or 0) == 0

    records.fail_all = False
    second = service.import_selection(import_id, {"call_records": True})
    assert second["call_records_imported"] == 3
    assert [item["id"] for item in records.items] == ["log-1", "log-2", "log-3"]

    third = service.import_selection(import_id, {"call_records": True})
    assert third["call_records_imported"] == 0
    assert len(records.items) == 3


def test_call_records_watermark_stops_at_contiguous_failure(tmp_path: Path) -> None:
    records = _FlakyRecords()
    records.fail_ids = {"log-2"}
    service, _accounts, _config, records = _service(tmp_path, records=records)
    summary = _upload(service, _record_db(tmp_path / "logs.db"))
    import_id = summary["import_id"]

    first = service.import_selection(import_id, {"call_records": True})
    assert first["call_records_imported"] == 1
    assert [item["id"] for item in records.items] == ["log-1"]
    assert int(_import_state(service)[import_id]["call_sequence"]) == 1

    records.fail_ids = set()
    second = service.import_selection(import_id, {"call_records": True})
    assert second["call_records_imported"] == 2
    assert [item["id"] for item in records.items] == ["log-1", "log-2", "log-3"]

    third = service.import_selection(import_id, {"call_records": True})
    assert third["call_records_imported"] == 0
    assert len(records.items) == 3


def test_call_records_watermark_is_isolated_per_import_file(tmp_path: Path) -> None:
    service, _accounts, _config, records = _service(tmp_path)
    first_id = _upload(service, _record_db(tmp_path / "a.db"))["import_id"]
    second_id = _upload(
        service,
        _build_db(
            tmp_path / "b.db",
            accounts=[("tok-b", {"management_id": "id-b"})],
            records=[{"id": "other-1", "type": "account"}],
        ),
    )["import_id"]

    assert service.import_selection(first_id, {"call_records": True})["call_records_imported"] == 3
    assert service.import_selection(second_id, {"call_records": True})["call_records_imported"] == 1
    assert service.import_selection(first_id, {"call_records": True})["call_records_imported"] == 0
    assert len(records.items) == 4


def test_call_records_batch_limit_advances_without_duplicates(tmp_path: Path) -> None:
    service, _accounts, _config, records = _service(tmp_path)
    summary = _upload(service, _record_db(tmp_path / "logs.db", count=5))
    import_id = summary["import_id"]

    assert (
        service.import_selection(
            import_id, {"call_records": True, "max_call_records": 2}
        )["call_records_imported"]
        == 2
    )
    assert (
        service.import_selection(
            import_id, {"call_records": True, "max_call_records": 2}
        )["call_records_imported"]
        == 2
    )
    assert (
        service.import_selection(
            import_id, {"call_records": True, "max_call_records": 2}
        )["call_records_imported"]
        == 1
    )
    assert (
        service.import_selection(
            import_id, {"call_records": True, "max_call_records": 0}
        )["call_records_imported"]
        == 0
    )
    assert [item["id"] for item in records.items] == [
        "log-1",
        "log-2",
        "log-3",
        "log-4",
        "log-5",
    ]


def test_call_records_options_are_normalized(tmp_path: Path) -> None:
    service, _accounts, _config, records = _service(tmp_path)
    summary = _upload(service, _record_db(tmp_path / "logs.db"))
    import_id = summary["import_id"]

    disabled = service.import_selection(import_id, {"call_records": "false"})
    assert disabled["call_records_imported"] == 0

    normalized = service.import_selection(
        import_id, {"call_records": True, "max_call_records": "not-a-number"}
    )
    assert normalized["call_records_imported"] == 3
    assert len(records.items) == 3


# ------------------------------------------------------- path traversal / delete


def test_import_id_rejects_traversal_and_oversized_values(tmp_path: Path) -> None:
    service, *_ = _service(tmp_path)
    sentinel = tmp_path / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")

    for candidate in (
        "..",
        "../keep",
        "..\\keep",
        "a/b",
        "a\\b",
        "%2e%2e%2fkeep",
        "..%2fkeep",
        "x" * 65,
    ):
        assert service.delete_import(candidate) is False
        with pytest.raises(ValueError):
            service.preview_accounts(candidate)
        with pytest.raises(ValueError):
            service.import_selection(candidate, {})

    assert sentinel.read_text(encoding="utf-8") == "keep"


def test_list_imports_skips_invalid_names_and_directories(tmp_path: Path) -> None:
    service, *_ = _service(tmp_path)
    imports = _imports_dir(service)
    imports.mkdir(parents=True, exist_ok=True)
    valid_id = str(uuid.uuid4())
    (imports / f"{valid_id}.db").write_bytes(
        _build_db(tmp_path / "valid.db", accounts=_account_rows(1))
    )
    (imports / "bad name.db").write_bytes(b"whatever")
    (imports / "traversal..name.db").write_bytes(b"whatever")
    (imports / "folder.db").mkdir()

    items = service.list_imports()

    assert [item["import_id"] for item in items] == [valid_id]


def test_list_imports_uses_cached_metadata_for_large_files(tmp_path: Path, monkeypatch) -> None:
    service, *_ = _service(tmp_path)
    imports = _imports_dir(service)
    imports.mkdir(parents=True, exist_ok=True)
    manual_id = str(uuid.uuid4())
    (imports / f"{manual_id}.db").write_bytes(
        _build_db(tmp_path / "manual.db", accounts=_account_rows(2))
    )

    first = service.list_imports()
    assert first[0]["accounts"] == 2

    def _fail(_path):
        raise AssertionError("list_imports re-probed a cached file")

    monkeypatch.setattr(service, "_probe_import", _fail)
    second = service.list_imports()
    assert second[0]["accounts"] == 2
    assert second[0]["filename"] == "chatgpt2api.db"


def test_delete_import_removes_file_and_state(tmp_path: Path) -> None:
    service, *_ = _service(tmp_path)
    summary = _upload(
        service,
        _build_db(tmp_path / "legacy.db", accounts=_account_rows(1)),
    )
    import_id = summary["import_id"]
    assert import_id in _import_state(service)

    assert service.delete_import(import_id) is True
    assert service.list_imports() == []
    assert import_id not in _import_state(service)
    assert service.delete_import(import_id) is False


# ------------------------------------------------------------- robustness/nodes


def test_import_survives_weird_option_types(tmp_path: Path) -> None:
    service, accounts, _config, _records = _service(tmp_path)
    summary = _upload(
        service,
        _build_db(tmp_path / "legacy.db", accounts=_account_rows(2)),
    )

    result = service.import_selection(
        summary["import_id"],
        {
            "accounts": {"enabled": "true", "mode": "all", "account_ids": "id-...", "emails": None},
            "settings": [],
            "account_groups": "false",
            "call_records": None,
        },
    )

    assert result["accounts_added"] == 2
    assert result["settings_updated"] == []
    assert result["groups_added"] == 0
    assert result["call_records_imported"] == 0
    assert len(accounts.tokens) == 2


def test_data_dir_with_spaces_and_unicode(tmp_path: Path) -> None:
    data_dir = tmp_path / "数据 dir #1"
    service, accounts, _config, _records = _service(tmp_path, data_dir=data_dir)
    summary = _upload(
        service,
        _build_db(tmp_path / "legacy.db", accounts=_account_rows(2)),
    )

    preview = service.preview_accounts(summary["import_id"], keyword="user1")
    assert preview["total"] == 1

    result = service.import_selection(
        summary["import_id"], {"accounts": {"enabled": True, "mode": "all"}}
    )
    assert result["accounts_added"] == 2
    assert len(accounts.tokens) == 2
    assert service.list_imports()[0]["accounts"] == 2
