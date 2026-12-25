from __future__ import annotations

import json
import logging
import os
import threading
import time
import zipfile
from io import BytesIO
from pathlib import Path

from services import debug_log_service as debug_logs
from services.debug_log_service import (
    DebugLogService,
    check_data_dir_access,
    normalize_config,
    scrub_text,
)

MiB = 1024 * 1024


def _write(path: Path, payload: bytes | int, *, age_days: float = 0.0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = payload if isinstance(payload, bytes) else b"x" * int(payload)
    path.write_bytes(data)
    if age_days:
        stamp = time.time() - age_days * 86400
        os.utime(path, (stamp, stamp))


def _config(**overrides: object) -> dict[str, object]:
    config: dict[str, object] = {
        "enabled": False,
        "mode": "time",
        "retention_days": 30,
        "max_size_mb": 1024,
        "slack_mb": 100,
        "level": "debug",
    }
    config.update(overrides)
    return config


# --------------------------------------------------------------- retention

def test_time_retention_boundary_zero_bytes_and_empty_directory(
    tmp_path: Path, monkeypatch
) -> None:
    service = DebugLogService(data_dir=tmp_path)
    monkeypatch.setattr(
        service, "get_config", lambda: _config(mode="time", retention_days=7)
    )
    log_dir = tmp_path / "debug-logs"
    _write(log_dir / "debug-fresh.log", b"fresh", age_days=6)
    _write(log_dir / "debug-edge.log", b"edge", age_days=7 - 120 / 86400)
    _write(log_dir / "debug-stale.log", b"stale", age_days=7 + 120 / 86400)
    _write(log_dir / "debug-zero.log", b"", age_days=9)

    result = service.trim()

    assert result == {"removed": 2, "freed_bytes": len(b"stale")}
    assert (log_dir / "debug-fresh.log").exists()
    assert (log_dir / "debug-edge.log").exists()
    assert not (log_dir / "debug-stale.log").exists()
    assert not (log_dir / "debug-zero.log").exists()

    empty = DebugLogService(data_dir=tmp_path / "empty-data")
    assert empty.trim() == {"removed": 0, "freed_bytes": 0}


def test_size_retention_target_plus_slack_and_zero_byte_oldest(
    tmp_path: Path, monkeypatch
) -> None:
    service = DebugLogService(data_dir=tmp_path)
    monkeypatch.setattr(
        service,
        "get_config",
        lambda: _config(mode="size", max_size_mb=1, slack_mb=1),
    )
    log_dir = tmp_path / "debug-logs"
    zero = log_dir / "debug-0-zero.log"
    first = log_dir / "debug-1.log"
    second = log_dir / "debug-2.log"
    third = log_dir / "debug-3.log"
    _write(zero, b"", age_days=5)
    _write(first, 512 * 1024, age_days=4)
    _write(second, 512 * 1024, age_days=3)
    _write(third, 1 * MiB, age_days=2)

    # Exactly target(1MiB) + slack(1MiB) is allowed; nothing is removed yet.
    assert service.trim() == {"removed": 0, "freed_bytes": 0}
    assert zero.exists()

    newest = log_dir / "debug-4.log"
    _write(newest, b"!", age_days=1)
    result = service.trim()

    total = sum(path.stat().st_size for path in log_dir.glob("debug-*.log"))
    assert total <= 1 * MiB
    assert result["removed"] == 4  # zero + the three 512KiB/1MiB files
    assert newest.exists()
    assert not zero.exists()
    assert not first.exists()
    assert not second.exists()
    assert not third.exists()

    empty = DebugLogService(data_dir=tmp_path / "empty-logs")
    monkeypatch.setattr(
        empty,
        "get_config",
        lambda: _config(mode="size", max_size_mb=1, slack_mb=0),
    )
    assert empty.trim() == {"removed": 0, "freed_bytes": 0}


def test_size_retention_never_removes_active_file(tmp_path: Path, monkeypatch) -> None:
    service = DebugLogService(data_dir=tmp_path)
    monkeypatch.setattr(
        service,
        "get_config",
        lambda: _config(mode="size", max_size_mb=1, slack_mb=0),
    )
    log_dir = tmp_path / "debug-logs"
    older = log_dir / "debug-old.log"
    active = log_dir / "debug-active.log"
    _write(older, 1 * MiB, age_days=2)
    _write(active, 2 * MiB, age_days=1)
    service._path = active

    result = service.trim()

    assert result["removed"] == 1
    assert not older.exists()
    assert active.exists()
    assert active.stat().st_size == 2 * MiB


# ------------------------------------------------------ rotation / restart

def test_rotation_at_file_cap_and_restart_continues_writing(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(debug_logs, "FILE_MAX_BYTES", 1024)
    service = DebugLogService(data_dir=tmp_path)
    try:
        service.save_config({"enabled": True, "mode": "time"})
        assert service.is_capturing() is True
        logger = logging.getLogger("chatgpt2api")
        for index in range(10):
            logger.info({"event": "rotate", "index": index, "payload": "x" * 80})

        files = service._files()
        assert len(files) >= 2
        assert all(item["size_bytes"] <= 1024 for item in files)
        messages: list[str] = []
        for item in files:
            for line in item["_path"].read_text(encoding="utf-8").splitlines():
                if line:
                    messages.append(str(json.loads(line)["message"]))
        assert sum("rotate" in message for message in messages) == 10

        latest = files[-1]["_path"]
        latest_size = files[-1]["size_bytes"]
        service.stop()
        assert service.is_capturing() is False

        resumed = DebugLogService(data_dir=tmp_path)
        try:
            resumed.save_config({"enabled": True})
            assert resumed.is_capturing() is True
            if latest_size < 1024:
                assert resumed._path == latest
            logger.info({"event": "resumed", "payload": "y" * 40})
            assert resumed._path is not None
            content = resumed._path.read_text(encoding="utf-8")
            assert "resumed" in content
        finally:
            resumed.stop()
    finally:
        service.stop()


def test_rotate_if_needed_compat_hook(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(debug_logs, "FILE_MAX_BYTES", 256)
    service = DebugLogService(data_dir=tmp_path)
    try:
        service.save_config({"enabled": True, "mode": "time"})
        assert service._path is not None
        previous = service._path
        previous.write_bytes(b"x" * 256)
        service._rotate_if_needed()
        assert service._path is not None
        assert service._path != previous
        assert service._path.name.startswith("debug-")
        assert len(service._files()) >= 1
    finally:
        service.stop()


# --------------------------------------------------------------- concurrency

def test_concurrent_writes_are_serialized_and_lossless(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(debug_logs, "FILE_MAX_BYTES", 4096)
    service = DebugLogService(data_dir=tmp_path)
    try:
        service.save_config({"enabled": True, "mode": "time"})
        logger = logging.getLogger("chatgpt2api")
        workers = 6
        per_worker = 30
        barrier = threading.Barrier(workers)

        def worker(worker_id: int) -> None:
            barrier.wait(timeout=10)
            for index in range(per_worker):
                logger.info("event=concurrent-%d-%d", worker_id, index)

        threads = [
            threading.Thread(target=worker, args=(worker_id,), daemon=True)
            for worker_id in range(workers)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)
        assert all(not thread.is_alive() for thread in threads)

        files = service._files()
        assert all(item["size_bytes"] <= 4096 for item in files)
        messages: list[str] = []
        for item in files:
            for line in item["_path"].read_text(encoding="utf-8").splitlines():
                if line:
                    messages.append(str(json.loads(line)["message"]))

        expected = {
            f"event=concurrent-{worker_id}-{index}"
            for worker_id in range(workers)
            for index in range(per_worker)
        }
        assert len(messages) == workers * per_worker
        assert len(set(messages)) == workers * per_worker
        assert set(messages) == expected
    finally:
        service.stop()


# ------------------------------------------------------------------- export

def test_export_uses_newest_files_within_size_cap(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(debug_logs, "EXPORT_MAX_BYTES", 1000)
    service = DebugLogService(data_dir=tmp_path)
    log_dir = tmp_path / "debug-logs"
    _write(log_dir / "debug-old.log", b"A" * 400, age_days=3)
    _write(log_dir / "debug-mid.log", b"B" * 400, age_days=2)
    _write(log_dir / "debug-new.log", b"C" * 400, age_days=1)

    content, name = service.export_zip()

    assert name.endswith(".zip")
    with zipfile.ZipFile(BytesIO(content)) as archive:
        names = archive.namelist()
        assert "debug-new.log" in names
        assert "debug-mid.log" in names
        assert "debug-old.log" not in names
        assert "system-info.json" in names
        assert "README.txt" in names
        log_infos = [archive.getinfo(item) for item in names if item.endswith(".log")]
        assert sum(info.file_size for info in log_infos) <= 1000
        assert archive.read("debug-new.log") == b"C" * 400
        assert archive.read("debug-mid.log") == b"B" * 400


def test_export_truncates_single_oversized_newest_file(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(debug_logs, "EXPORT_MAX_BYTES", 100)
    service = DebugLogService(data_dir=tmp_path)
    log_dir = tmp_path / "debug-logs"
    payload = b"0123456789" * 50
    _write(log_dir / "debug-old.log", b"O" * 50, age_days=2)
    _write(log_dir / "debug-new.log", payload, age_days=1)

    content, _ = service.export_zip()

    with zipfile.ZipFile(BytesIO(content)) as archive:
        names = archive.namelist()
        assert "debug-new.log" in names
        assert "debug-old.log" not in names
        info = archive.getinfo("debug-new.log")
        assert info.file_size == 100
        assert archive.read("debug-new.log") == payload[-100:]


def test_export_system_info_whitelist_scrub_and_log_scrub(
    tmp_path: Path, monkeypatch
) -> None:
    from types import SimpleNamespace

    from services.config import config as app_config
    from services.proxy_management_service import proxy_management_service

    ai_key = "sk-ai-review-SECRET-123456"
    cf_cookies = "cf_cookie_SECRET_abcdefgh"
    cf_clearance = "cf_clearance_SECRET_abcdefgh"
    webdav_password = "webdav-password-SECRET"
    backup_secret = "r2-secret-access-SECRET"
    log_secret = "log-token-SECRET-abcdefgh"

    monkeypatch.setattr(
        app_config,
        "data",
        {
            "ai_review": {
                "enabled": True,
                "base_url": "https://review.example.com/v1",
                "api_key": ai_key,
            },
            "proxy_runtime": {
                "enabled": True,
                "clearance": {
                    "enabled": True,
                    "mode": "manual",
                    "cf_cookies": cf_cookies,
                    "cf_clearance": cf_clearance,
                },
            },
            "image_storage": {
                "mode": "webdav",
                "webdav_password": webdav_password,
            },
            "backup": {
                "enabled": True,
                "secret_access_key": backup_secret,
            },
            "account_groups": [
                {
                    "id": "group-a",
                    "name": "Group A",
                    "enabled": True,
                    "proxy": "http://user:pass@proxy.example.com:8080",
                    "proxy_group_id": "pg-1",
                    "notes": "private notes",
                }
            ],
            "email": "owner@example.com",
        },
    )
    monkeypatch.setattr(
        proxy_management_service,
        "list_groups",
        lambda: SimpleNamespace(
            groups=[
                SimpleNamespace(
                    id="pg-1",
                    nodes=[object(), object()],
                )
            ]
        ),
    )

    service = DebugLogService(data_dir=tmp_path)
    try:
        service.save_config({"enabled": True, "mode": "time"})
        logger = logging.getLogger("chatgpt2api")
        logger.info(
            "contact ops@example.com Authorization: Bearer abcdefghijklmnop "
            "jwt=eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl "
            'key=sk-proj-abcdefghijklmnop "token": "%s"',
            log_secret,
        )
        content, _ = service.export_zip()
    finally:
        service.stop()

    with zipfile.ZipFile(BytesIO(content)) as archive:
        names = archive.namelist()
        blob = archive.read("system-info.json").decode("utf-8")
        info = json.loads(blob)
        log_blobs = [
            archive.read(item).decode("utf-8")
            for item in names
            if item.endswith(".log")
        ]

    for leaked in (
        ai_key,
        cf_cookies,
        cf_clearance,
        webdav_password,
        backup_secret,
        "user:pass@",
        "proxy.example.com",
    ):
        assert leaked not in blob
    assert info["settings"] == {
        "ai_review": {
            "enabled": True,
            "base_url": "https://review.example.com/v1",
            "has_api_key": True,
        },
        "proxy_runtime": {
            "enabled": True,
            "clearance": {
                "enabled": True,
                "mode": "manual",
                "has_cf_cookies": True,
            },
        },
        "image_storage": {"mode": "webdav"},
        "backup": {"enabled": True, "has_secret_access_key": True},
    }
    assert set(info["pool"]) == {"total", "usable", "refresh_valid"}
    assert info["scheduler"]["mode"]
    assert "scale" in info["scheduler"] and "limit" in info["scheduler"]
    assert info["account_groups"] == [
        {
            "id": "group-a",
            "name": "Group A",
            "enabled": True,
            "node_count": 2,
        }
    ]
    assert "proxy" not in info["account_groups"][0]
    assert log_blobs, "enabled capture should produce a debug log entry"
    log_messages: list[str] = []
    for log_blob in log_blobs:
        for line in log_blob.splitlines():
            if line.strip():
                log_messages.append(str(json.loads(line)["message"]))
    joined_logs = "\n".join(log_messages)
    assert log_secret not in joined_logs
    assert "abcdefghijklmnop" not in joined_logs
    assert "sk-proj" not in joined_logs
    assert "Bearer ***" in joined_logs
    assert "ops@example.com" in joined_logs
    assert '"token": "***"' in joined_logs


# ----------------------------------------------------------------- scrub

def test_scrub_masks_credentials_and_keeps_email() -> None:
    email = "ops@example.com"
    text = (
        f"contact {email}; "
        "Authorization: Bearer abcdefghijklmnop; "
        "jwt=eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl; "
        "key=sk-proj-abcdefghijklmnop; "
        '"token": "plain-secret-value", '
        '"accessToken": "camel-secret-value", '
        '"refresh_token": "refresh-secret-value", '
        '"api_key": "api-secret-value", '
        '"password": "hunter2", '
        f'"email": "{email}", '
        '"max_tokens": 4096, '
        "https://TARGET/callback?access_token=query-secret&next=1"
    )

    cleaned = scrub_text(text)

    for leaked in (
        "abcdefghijklmnop",
        "eyJhbGciOiJIUzI1NiJ9",
        "sk-proj",
        "plain-secret-value",
        "camel-secret-value",
        "refresh-secret-value",
        "api-secret-value",
        "hunter2",
        "query-secret",
    ):
        assert leaked not in cleaned
    assert email in cleaned
    assert f'"email": "{email}"' in cleaned
    assert '"max_tokens": 4096' in cleaned
    assert "Bearer ***" in cleaned
    assert "jwt:***" in cleaned
    assert "sk-***" in cleaned
    assert '"token": "***"' in cleaned
    assert '"accessToken": "***"' in cleaned
    assert '"password": "***"' in cleaned
    assert scrub_text(cleaned) == cleaned


def test_config_normalization_rejects_ambiguous_booleans() -> None:
    config = normalize_config({
        "enabled": "false",
        "mode": "size",
        "retention_days": 0,
        "max_size_mb": 8,
        "slack_mb": 100,
        "level": "INFO",
    })
    assert config["enabled"] is False
    assert config["mode"] == "size"
    assert config["retention_days"] == 1
    assert config["max_size_mb"] == 16
    assert config["slack_mb"] == 8
    assert config["level"] == "info"


# --------------------------------------------------------------- permission

def test_data_dir_access_owner_rules(tmp_path: Path) -> None:
    denied = check_data_dir_access(
        tmp_path, process_uid=10001, owner_uid=0, posix=True
    )
    assert denied["writable"] is False
    assert "root" in denied["error"]
    assert "chown -R 10001:10001" in denied["error"]

    allowed = check_data_dir_access(
        tmp_path, process_uid=10001, owner_uid=10001, posix=True
    )
    assert allowed["writable"] is True
    assert allowed["owner_uid"] == 10001

    missing = tmp_path / "fresh-data"
    assert check_data_dir_access(missing, create=False)["writable"] is False
    created = check_data_dir_access(
        missing,
        create=True,
        process_uid=10001,
        owner_uid=10001,
        posix=True,
    )
    assert created["writable"] is True
    assert missing.is_dir()


def test_service_surfaces_permission_error_then_recovers(
    tmp_path: Path, monkeypatch
) -> None:
    service = DebugLogService(data_dir=tmp_path)
    failed = {
        "directory": str(tmp_path),
        "writable": False,
        "owner_uid": 0,
        "process_uid": 10001,
        "expected_uid": 10001,
        "error": (
            f"data 目录 {tmp_path} 属主为 root(uid=0)，当前进程 uid=10001；"
            "请执行 chown -R 10001:10001 <path>"
        ),
        "warning": "",
    }
    success = {
        "directory": str(tmp_path),
        "writable": True,
        "owner_uid": 10001,
        "process_uid": 10001,
        "expected_uid": 10001,
        "error": "",
        "warning": "",
    }
    monkeypatch.setattr(service, "_inspect_access", lambda **_: dict(failed))
    try:
        service.save_config({"enabled": True})
        assert service.is_capturing() is False
        status = service.status()
        assert status["active"] is False
        assert status["writable"] is False
        assert "root" in status["last_error"]
        assert "chown -R 10001:10001" in status["last_error"]

        monkeypatch.setattr(service, "_inspect_access", lambda **_: dict(success))
        service.apply()
        assert service.is_capturing() is True
        logging.getLogger("chatgpt2api").info("recovered write")
        assert service._path is not None
        assert "recovered write" in service._path.read_text(encoding="utf-8")
    finally:
        service.stop()
