from __future__ import annotations

import base64
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from services.pool_alert_service import PoolAlertService, normalize_config


class _StubAccounts:
    def __init__(self, accounts: list[dict]) -> None:
        self._accounts = accounts

    def iter_account_records(self):
        return iter(self._accounts)


def _jwt(expires_in: int) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
    payload = base64.urlsafe_b64encode(
        json.dumps({"exp": int(datetime.now(tz=timezone.utc).timestamp()) + expires_in}).encode()
    ).decode().rstrip("=")
    return f"{header}.{payload}.signature"


def _accounts(usable: int, dead: int, refresh_valid: int) -> list[dict]:
    items: list[dict] = []
    for index in range(usable):
        items.append({
            "access_token": _jwt(3600),
            "refresh_token": "rt" if index < refresh_valid else "",
        })
    for _ in range(dead):
        items.append({
            "access_token": _jwt(-3600),
            "refresh_token": "rt",
            "refresh_token_invalid_at": "2026-10-24T00:00:00Z",
        })
    return items


def _service(tmp_path: Path, accounts: list[dict], sent: list[dict] | None = None):
    sent = sent if sent is not None else []

    def notifier(url: str, payload: dict) -> tuple[bool, str]:
        sent.append({"url": url, "payload": payload})
        return True, ""

    return (
        PoolAlertService(
            data_dir=tmp_path,
            account_service=_StubAccounts(accounts),
            notifier=notifier,
        ),
        sent,
    )


def test_measure_counts_buckets_and_refresh_ratio(tmp_path: Path) -> None:
    service, _ = _service(tmp_path, _accounts(usable=7, dead=3, refresh_valid=2))
    metrics = service.measure()
    assert metrics["total"] == 10
    assert metrics["usable"] == 7
    assert metrics["unavailable"] == 3
    assert metrics["recoverable"] == 0
    assert metrics["refresh_valid"] == 2
    assert metrics["refresh_ratio_percent"] == 20.0


def test_evaluate_flags_low_usable_and_refresh(tmp_path: Path) -> None:
    service, _ = _service(tmp_path, _accounts(usable=1, dead=9, refresh_valid=0))
    warnings = service.evaluate(
        service.measure(),
        {"enabled": True, "min_usable": 5, "min_refresh_ratio_percent": 10},
    )
    assert any("可用账号 1 低于阈值 5" in item for item in warnings)
    assert any("可续期账号占比" in item for item in warnings)


def test_run_once_notifies_and_respects_cooldown(tmp_path: Path) -> None:
    service, sent = _service(tmp_path, _accounts(usable=0, dead=5, refresh_valid=0))
    service.save_config({
        "enabled": True,
        "webhook_url": "https://example.com/hook",
        "min_usable": 1,
        "cooldown_seconds": 3600,
    })
    first = service.run_once()
    assert first["notified"] is True
    assert len(sent) == 1
    assert sent[0]["payload"]["event"] == "pool_health"

    second = service.run_once()
    assert second["notified"] is False
    assert second["cooldown_active"] is True
    assert len(sent) == 1


def test_dry_run_does_not_notify(tmp_path: Path) -> None:
    service, sent = _service(tmp_path, _accounts(usable=0, dead=2, refresh_valid=0))
    service.save_config({"enabled": True, "webhook_url": "https://example.com/hook"})
    report = service.run_once(dry_run=True)
    assert report["warnings"]
    assert sent == []


def test_config_is_normalized(tmp_path: Path) -> None:
    service, _ = _service(tmp_path, [])
    saved = service.save_config({
        "enabled": True,
        "webhook_url": "ftp://nope",
        "min_usable": -3,
        "check_interval_seconds": 5,
        "cooldown_seconds": 1,
        "min_refresh_ratio_percent": 500,
    })
    assert saved["webhook_url"] == ""
    assert saved["min_usable"] == 0
    assert saved["check_interval_seconds"] == 300
    assert saved["cooldown_seconds"] == 600
    assert saved["min_refresh_ratio_percent"] == 100


def test_normalize_rejects_bad_types() -> None:
    config = normalize_config({"enabled": "yes", "webhook_url": "https://x.test/h"})
    assert config["enabled"] is True
    assert config["webhook_url"] == "https://x.test/h"
