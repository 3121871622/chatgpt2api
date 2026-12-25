from __future__ import annotations

import base64
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from services.account_governance_service import AccountGovernanceService, normalize_config


class _StubAccounts:
    def __init__(self, dead: int = 0, usable: int = 0) -> None:
        self._records: list[dict] = []
        for _ in range(usable):
            self._records.append({"access_token": _jwt(3600), "refresh_token": "rt"})
        for _ in range(dead):
            self._records.append(
                {
                    "access_token": _jwt(-3600),
                    "refresh_token": "rt",
                    "refresh_token_invalid_at": "2026-10-24T00:00:00Z",
                }
            )
        self.deleted: list[list[str]] = []
        self.updated: list[tuple[list[str], dict]] = []

    def iter_account_records(self):
        return iter(self._records)

    def delete_accounts(self, tokens, return_items: bool = False):
        self.deleted.append(list(tokens))
        return {"removed": len(tokens), "removed_ids": list(tokens), "missing_tokens": []}

    def update_accounts(self, tokens, updates, *, quiet: bool = True):
        self.updated.append((list(tokens), dict(updates)))
        return {"updated_ids": list(tokens), "removed_ids": [], "missing_tokens": []}


class _StubLogs:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int, str]] = []

    def cleanup_old(self, retention_hours: int, *, record_type: str = ""):
        self.calls.append(("cleanup", retention_hours, record_type))
        return {"removed": 12, "kept": 3, "removed_size_bytes": 4096}

    def preview_cleanup_old(self, retention_hours: int, *, record_type: str = ""):
        self.calls.append(("preview", retention_hours, record_type))
        return {"removed": 12, "kept": 3, "removed_size_bytes": 4096}


def _jwt(expires_in: int) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
    payload = base64.urlsafe_b64encode(
        json.dumps({"exp": int(datetime.now(tz=timezone.utc).timestamp()) + expires_in}).encode()
    ).decode().rstrip("=")
    return f"{header}.{payload}.signature"


def _service(tmp_path: Path, *, dead: int = 3, usable: int = 2):
    accounts = _StubAccounts(dead=dead, usable=usable)
    logs = _StubLogs()
    service = AccountGovernanceService(
        data_dir=tmp_path,
        account_service=accounts,
        log_service=logs,
    )
    return service, accounts, logs


def test_report_mode_counts_without_touching_accounts(tmp_path: Path) -> None:
    service, accounts, logs = _service(tmp_path)
    report = service.run_once(mode_override="report")
    assert report["dead_accounts"] == 3
    assert accounts.deleted == [] and accounts.updated == []
    assert logs.calls == [("cleanup", 168, "account")]


def test_disable_mode_disables_dead_accounts(tmp_path: Path) -> None:
    service, accounts, _logs = _service(tmp_path)
    report = service.run_once(mode_override="disable")
    assert report["disabled"] == 3
    assert accounts.updated[0][1] == {"status": "禁用"}
    assert accounts.deleted == []


def test_purge_mode_deletes_dead_accounts(tmp_path: Path) -> None:
    service, accounts, _logs = _service(tmp_path)
    report = service.run_once(mode_override="purge")
    assert report["removed"] == 3
    assert len(accounts.deleted[0]) == 3
    assert report["account_logs_removed"] == 12


def test_dry_run_previews_without_changes(tmp_path: Path) -> None:
    service, accounts, logs = _service(tmp_path)
    report = service.run_once(mode_override="purge", dry_run=True)
    assert report["would_touch"] == 3
    assert accounts.deleted == []
    assert logs.calls[0][0] == "preview"


def test_max_per_run_guard_falls_back_to_report(tmp_path: Path) -> None:
    service, accounts, _logs = _service(tmp_path, dead=5)
    service.save_config({"mode": "purge", "max_per_run": 2})
    report = service.run_once()
    assert report["effective_mode"] == "report"
    assert report["warnings"]
    assert accounts.deleted == []


def test_config_normalized(tmp_path: Path) -> None:
    service, _accounts, _logs = _service(tmp_path)
    saved = service.save_config(
        {"mode": "bogus", "run_every_hours": 0, "account_log_retention_hours": 99999, "max_per_run": 0}
    )
    assert saved["mode"] == "report"
    assert saved["run_every_hours"] == 1
    assert saved["account_log_retention_hours"] == 8760
    assert saved["max_per_run"] == 1
    assert normalize_config({"mode": "PURGE"})["mode"] == "purge"
