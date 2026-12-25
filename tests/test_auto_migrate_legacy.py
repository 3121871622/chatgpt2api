"""自动迁移旧库的单元测试：发现、合并、去重、保留期冻结、幂等。"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "auto_migrate_legacy.py"


def _make_legacy(root: Path, name: str, accounts: int, records: int, marker: str) -> Path:
    directory = root / name
    directory.mkdir(parents=True)
    connection = sqlite3.connect(str(directory / "chatgpt2api.db"))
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
        connection.execute(
            "insert into storage_revisions (collection, version) values ('accounts', 3)"
        )
        connection.execute(
            "insert into storage_revisions (collection, version) values ('auth_keys', 3)"
        )
        for index in range(accounts):
            # The first account of every source shares a token so dedupe is exercised.
            token = "shared-token" if index == 0 else f"{marker}-{index}"
            payload = {
                "access_token": token,
                "status": "正常",
                "type": "free",
                "source_type": "codex",
                "management_id": f"acct_{marker}{index:03d}",
            }
            connection.execute(
                "insert into accounts (access_token, data) values (?, ?)",
                (token, json.dumps(payload, ensure_ascii=False)),
            )
        for index in range(records):
            connection.execute(
                "insert into call_records (id, event_time, event_day, type, outcome) "
                "values (?, '2026-08-01 10:00:00', '2026-08-01', 'image', 'success')",
                (f"{marker}-rec-{index}",),
            )
        connection.execute(
            "insert into system_settings (data) values (?)",
            (json.dumps({"base_url": f"https://{marker}.example"}),),
        )
        connection.execute(
            "insert into proxy_configuration (data) values (?)",
            (json.dumps({"proxy_groups": [{"id": f"pg-{marker}", "nodes": []}]}),),
        )
        connection.execute(
            "insert into account_group_configuration (data) values (?)",
            (json.dumps({"items": [{"id": f"g-{marker}"}]}),),
        )
        connection.commit()
    finally:
        connection.close()
    (directory / "images").mkdir()
    (directory / "images" / f"{marker}.png").write_bytes(b"png")
    return directory


def _run(tmp_path: Path, *sources: Path, env_extra: dict[str, str] | None = None):
    data_dir = tmp_path / "data"
    data_dir.mkdir(exist_ok=True)
    env = dict(os.environ)
    env["QINGMENG_DATA_DIR"] = str(data_dir)
    env["QINGMENG_LEGACY_DIRS"] = ";".join(str(path) for path in sources) if os.name == "nt" else ":".join(str(path) for path in sources)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env.update(env_extra or {})
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    return result, data_dir


def test_discovers_and_merges_multiple_sources(tmp_path: Path) -> None:
    first = _make_legacy(tmp_path, "old-a", accounts=4, records=5, marker="a")
    second = _make_legacy(tmp_path, "old-b", accounts=3, records=2, marker="b")

    result, data_dir = _run(tmp_path, first, second)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "完成" in result.stdout

    connection = sqlite3.connect(str(data_dir / "chatgpt2api.db"))
    try:
        accounts = connection.execute("select count(*) from accounts").fetchone()[0]
        records = connection.execute("select count(*) from call_records").fetchone()[0]
        settings = json.loads(
            connection.execute("select data from system_settings limit 1").fetchone()[0]
        )
        revision = connection.execute(
            "select version from storage_revisions where collection='accounts'"
        ).fetchone()[0]
    finally:
        connection.close()

    # 4 + 3 accounts, minus the one shared token => 6 unique accounts.
    assert accounts == 6
    assert records == 7
    # Retention is frozen so the first boot cannot purge history.
    assert settings["log_retention_hours"] == 8760
    # The base source's settings/proxy/group are inherited.
    assert settings["base_url"] in {"https://a.example", "https://b.example"}
    assert revision > 3
    # Files from both sources are copied.
    assert (data_dir / "images" / "a.png").is_file()
    assert (data_dir / "images" / "b.png").is_file()

    marker = json.loads((data_dir / ".auto-migrate.json").read_text(encoding="utf-8"))
    assert marker["final_accounts"] == 6
    assert len(marker["sources"]) == 2


def test_second_run_is_a_no_op(tmp_path: Path) -> None:
    first = _make_legacy(tmp_path, "old-a", accounts=2, records=1, marker="a")
    first_result, data_dir = _run(tmp_path, first)
    assert first_result.returncode == 0

    before = (data_dir / "chatgpt2api.db").read_bytes()
    second_result, _ = _run(tmp_path, first)
    assert second_result.returncode == 0
    assert "已有账号" in second_result.stdout
    assert (data_dir / "chatgpt2api.db").read_bytes() == before


def test_disabled_by_env(tmp_path: Path) -> None:
    first = _make_legacy(tmp_path, "old-a", accounts=2, records=1, marker="a")
    result, data_dir = _run(tmp_path, first, env_extra={"QINGMENG_AUTO_MIGRATE": "0"})
    assert result.returncode == 0
    assert "关闭" in result.stdout
    assert not (data_dir / "chatgpt2api.db").exists()


def test_no_sources_is_fine(tmp_path: Path) -> None:
    result, data_dir = _run(tmp_path)
    assert result.returncode == 0
    assert "未发现" in result.stdout
    assert not (data_dir / "chatgpt2api.db").exists()


def test_merge_into_existing_pool(tmp_path: Path) -> None:
    """A second legacy database can be merged into a populated instance."""
    first = _make_legacy(tmp_path, "old-a", accounts=3, records=2, marker="a")
    _, data_dir = _run(tmp_path, first)
    assert (data_dir / "chatgpt2api.db").is_file()

    second = _make_legacy(tmp_path, "old-b", accounts=4, records=3, marker="b")
    skipped, _ = _run(tmp_path, second)
    assert "已有账号" in skipped.stdout

    env = dict(os.environ)
    env["QINGMENG_DATA_DIR"] = str(data_dir)
    env["QINGMENG_LEGACY_DIRS"] = str(second)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--merge"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "增量合并" in result.stdout

    connection = sqlite3.connect(str(data_dir / "chatgpt2api.db"))
    try:
        accounts = connection.execute("select count(*) from accounts").fetchone()[0]
        records = connection.execute("select count(*) from call_records").fetchone()[0]
    finally:
        connection.close()
    # 3 + 4 accounts with one shared token => 6 unique.
    assert accounts == 6
    assert records == 5
