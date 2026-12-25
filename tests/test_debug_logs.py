from __future__ import annotations

import json
import os
import time
import zipfile
from io import BytesIO
from pathlib import Path

from services.debug_log_service import DebugLogService, normalize_config, scrub_text


def _write(path: Path, size: int, *, age_days: float = 0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    if age_days:
        stamp = time.time() - age_days * 86400
        os.utime(path, (stamp, stamp))


def test_config_normalized() -> None:
    config = normalize_config({
        "enabled": "yes",
        "mode": "bogus",
        "retention_days": 0,
        "max_size_mb": 1,
        "slack_mb": 9999,
        "level": "trace",
    })
    assert config["enabled"] is True
    assert config["mode"] == "time"
    assert config["retention_days"] == 1
    assert config["max_size_mb"] == 16
    assert config["slack_mb"] == 8  # clamped to half of max
    assert config["level"] == "debug"


def test_time_retention_removes_old_files(tmp_path: Path) -> None:
    service = DebugLogService(data_dir=tmp_path)
    service.save_config({"mode": "time", "retention_days": 7})
    fresh = tmp_path / "debug-logs" / "debug-fresh.log"
    stale = tmp_path / "debug-logs" / "debug-stale.log"
    _write(fresh, 100)
    _write(stale, 100, age_days=10)

    result = service.trim()

    assert result["removed"] == 1
    assert fresh.exists() and not stale.exists()


def test_size_retention_keeps_within_target(tmp_path: Path) -> None:
    service = DebugLogService(data_dir=tmp_path)
    service.save_config({"mode": "size", "max_size_mb": 16, "slack_mb": 0})
    target = 16 * 1024 * 1024
    log_dir = tmp_path / "debug-logs"
    for index in range(3):
        _write(log_dir / f"debug-{index}.log", target // 2 + 1024, age_days=3 - index)

    total_before = sum(path.stat().st_size for path in log_dir.glob("debug-*.log"))
    assert total_before > target

    service.trim()
    total_after = sum(path.stat().st_size for path in log_dir.glob("debug-*.log"))
    assert total_after <= target
    # Oldest removed first.
    assert not (log_dir / "debug-0.log").exists()
    assert (log_dir / "debug-2.log").exists()


def test_size_slack_allows_range(tmp_path: Path) -> None:
    service = DebugLogService(data_dir=tmp_path)
    service.save_config({"mode": "size", "max_size_mb": 16, "slack_mb": 4})
    target = 16 * 1024 * 1024
    slack = 4 * 1024 * 1024
    log_dir = tmp_path / "debug-logs"
    _write(log_dir / "debug-a.log", target)
    _write(log_dir / "debug-b.log", slack // 2)
    # Within target + slack: nothing removed.
    assert service.trim()["removed"] == 0
    _write(log_dir / "debug-c.log", slack, age_days=1)
    result = service.trim()
    assert result["removed"] >= 1
    total = sum(path.stat().st_size for path in log_dir.glob("debug-*.log"))
    # Contract: oscillates inside [target, target + slack].
    assert total <= target


def test_scrub_removes_secrets() -> None:
    text = (
        'Authorization: Bearer abcdefghijklmnop '
        'token eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.signature123456 '
        'sk-abcdefghijklmnop "refresh_token": "rt_secret_value"'
    )
    cleaned = scrub_text(text)
    assert "Bearer ***" in cleaned
    assert "jwt:***" in cleaned
    assert "sk-***" in cleaned
    assert '"refresh_token": "***"' in cleaned
    assert "abcdefghijklmnop" not in cleaned


def test_enable_captures_and_disable_detaches(tmp_path: Path) -> None:
    service = DebugLogService(data_dir=tmp_path)
    service.save_config({"enabled": True, "level": "debug"})
    assert service.is_capturing() is True
    path = service._path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("", encoding="utf-8")

    from utils.log import logger

    logger.info({"event": "debug_test", "token": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.sig"})

    content = path.read_text(encoding="utf-8")
    assert "debug_test" in content
    assert "jwt:***" in content or "token" in content

    service.save_config({"enabled": False})
    assert service.is_capturing() is False


def test_export_zip_contains_logs_and_system_info(tmp_path: Path) -> None:
    service = DebugLogService(data_dir=tmp_path)
    _write(tmp_path / "debug-logs" / "debug-1.log", 200)
    content, name = service.export_zip()
    assert name.endswith(".zip")
    with zipfile.ZipFile(BytesIO(content)) as archive:
        names = archive.namelist()
        assert "debug-1.log" in names
        assert "system-info.json" in names
        assert "README.txt" in names
        info = json.loads(archive.read("system-info.json"))
        assert "version" in info and "pool" in info
