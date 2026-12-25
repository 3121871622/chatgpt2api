"""1.9.54: per-job batch concurrency settings and account-page batch routes.

``account_batch_concurrency`` (default 16) caps refresh/sync jobs and
``account_check_batch_concurrency`` (default 32) caps detection jobs.  The three
account-page batch endpoints must pass the configured cap to the shared queue
and record an audit entry that is traceable by job id and target count.
"""

from __future__ import annotations

import copy
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

import api.accounts as accounts_api
from contracts.settings import SettingsPatch, SettingsValues
from contracts.settings_specification import numeric_setting_spec, normalize_integer_setting
from services.account_service import AccountService
from services.config import config
from services.settings_management_service import SettingsManagementService
from services.storage.database_storage import DatabaseStorageBackend

TOKEN = "test-auth-key"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


class _FakeConfigStore:
    def __init__(self, data: dict[str, Any] | None = None) -> None:
        self.data = copy.deepcopy(data or {})
        self._lock = threading.RLock()
        self.base_url = ""

    @property
    def mutation_lock(self) -> threading.RLock:
        return self._lock

    def get(self) -> dict[str, Any]:
        return copy.deepcopy(self.data)

    def update(self, updates: dict[str, Any]) -> dict[str, Any]:
        self.data.update(copy.deepcopy(updates))
        return copy.deepcopy(self.data)


class _RecordingQueue:
    def __init__(self) -> None:
        self.submissions: list[dict[str, Any]] = []

    def submit(self, **kwargs: Any) -> dict[str, Any]:
        tokens = list(kwargs["tokens"])
        kwargs["tokens"] = tokens
        self.submissions.append(kwargs)
        return {
            "job_id": f"job-{len(self.submissions)}",
            "kind": kwargs["kind"],
            "lane": kwargs["kind"],
            "total": len(tokens),
            "max_active": kwargs.get("max_active", 0),
        }


class _RecordingAudit:
    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []

    def record(
        self,
        action: str,
        *,
        target: str = "",
        detail: dict[str, Any] | None = None,
        actor: str = "admin",
    ) -> None:
        self.entries.append(
            {
                "action": action,
                "target": target,
                "detail": dict(detail or {}),
                "actor": actor,
            }
        )


# ------------------------------------------------------------------ settings


def test_batch_concurrency_defaults_bounds_and_normalization() -> None:
    refresh_spec = numeric_setting_spec("account_batch_concurrency")
    check_spec = numeric_setting_spec("account_check_batch_concurrency")
    assert (refresh_spec.default, refresh_spec.minimum, refresh_spec.maximum) == (16, 0, 8192)
    assert (check_spec.default, check_spec.minimum, check_spec.maximum) == (32, 0, 8192)

    values = SettingsValues()
    assert values.account_batch_concurrency == 16
    assert values.account_check_batch_concurrency == 32
    patch = SettingsPatch(revision="rev")
    assert patch.account_batch_concurrency == 16
    assert patch.account_check_batch_concurrency == 32

    assert normalize_integer_setting("account_batch_concurrency", "24") == 24
    assert normalize_integer_setting("account_batch_concurrency", -5) == 0
    assert normalize_integer_setting("account_batch_concurrency", 100_000) == 8192
    assert normalize_integer_setting("account_check_batch_concurrency", None) == 32
    assert normalize_integer_setting("account_check_batch_concurrency", 999_999) == 8192

    with pytest.raises(ValidationError):
        SettingsPatch(revision="rev", account_batch_concurrency=-1)
    with pytest.raises(ValidationError):
        SettingsPatch(revision="rev", account_check_batch_concurrency=8193)


def test_batch_concurrency_settings_are_projected_and_updatable() -> None:
    store = _FakeConfigStore()
    service = SettingsManagementService(store)
    view = service.view()
    assert view.settings.account_batch_concurrency == 16
    assert view.settings.account_check_batch_concurrency == 32
    for field_name, default in (
        ("account_batch_concurrency", 16),
        ("account_check_batch_concurrency", 32),
    ):
        metadata = view.fields[field_name]
        assert metadata.default == default
        assert metadata.min == 0
        assert metadata.max == 8192
        assert metadata.source == "default"

    updated = service.update(
        SettingsPatch(
            revision=view.revision,
            account_batch_concurrency=12,
            account_check_batch_concurrency=20,
        )
    )
    assert updated.settings.account_batch_concurrency == 12
    assert updated.settings.account_check_batch_concurrency == 20
    assert "account_batch_concurrency" in updated.changed_fields
    assert "account_check_batch_concurrency" in updated.changed_fields

    configured = SettingsManagementService(
        _FakeConfigStore(
            {
                "account_batch_concurrency": 24,
                "account_check_batch_concurrency": 48,
            }
        )
    ).view()
    assert configured.settings.account_batch_concurrency == 24
    assert configured.settings.account_check_batch_concurrency == 48
    assert configured.fields["account_batch_concurrency"].source == "configured"
    assert configured.fields["account_check_batch_concurrency"].source == "configured"


def test_config_properties_read_and_normalize_batch_concurrency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config, "reload_if_changed", lambda: None)
    monkeypatch.delitem(config.data, "account_batch_concurrency", raising=False)
    monkeypatch.delitem(config.data, "account_check_batch_concurrency", raising=False)
    assert config.account_batch_concurrency == 16
    assert config.account_check_batch_concurrency == 32

    monkeypatch.setitem(config.data, "account_batch_concurrency", "24")
    monkeypatch.setitem(config.data, "account_check_batch_concurrency", -5)
    assert config.account_batch_concurrency == 24
    assert config.account_check_batch_concurrency == 0

    monkeypatch.setitem(config.data, "account_batch_concurrency", 999_999)
    assert config.account_batch_concurrency == 8192


# ----------------------------------------------------------- account routes


@pytest.fixture()
def batch_route_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[TestClient, AccountService, _RecordingQueue, _RecordingAudit]:
    service = AccountService(
        DatabaseStorageBackend(f"sqlite:///{(tmp_path / 'batch-routes.db').as_posix()}"),
    )
    service.add_account_items(
        [
            {"access_token": "route-token-a", "refresh_token": "rt-a", "email": "a@example.com"},
            {"access_token": "route-token-b", "refresh_token": "rt-b", "email": "b@example.com"},
        ],
        return_items=False,
    )
    queue = _RecordingQueue()
    audit = _RecordingAudit()
    monkeypatch.setattr(accounts_api, "account_service", service)
    monkeypatch.setattr(accounts_api, "job_queue", lambda: queue)
    monkeypatch.setattr(accounts_api, "audit_service", audit)
    monkeypatch.setattr(
        accounts_api,
        "config",
        SimpleNamespace(account_batch_concurrency=7, account_check_batch_concurrency=9),
    )
    app = FastAPI()
    app.include_router(accounts_api.create_router())
    with TestClient(app) as client:
        yield client, service, queue, audit


def test_batch_routes_pass_configured_max_active_and_skip_per_token_locks(
    batch_route_env: tuple[TestClient, AccountService, _RecordingQueue, _RecordingAudit],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, service, queue, audit = batch_route_env
    account_ids = [account["management_id"] for account in service.iter_account_records()]
    get_account_calls: list[str] = []
    original_get_account = service.get_account

    def counting_get_account(token: str) -> dict[str, Any] | None:
        get_account_calls.append(token)
        return original_get_account(token)

    monkeypatch.setattr(service, "get_account", counting_get_account)

    cases = (
        ("/api/accounts/refresh-access-token", "refresh", 7, "account.refresh_access_token"),
        ("/api/accounts/sync", "sync", 7, "account.sync"),
        ("/api/accounts/check", "check", 9, "account.check"),
    )
    for path, expected_kind, expected_cap, expected_action in cases:
        response = client.post(
            path,
            headers=HEADERS,
            json={"account_ids": account_ids},
        )
        assert response.status_code == 200, (path, response.text)
        body = response.json()
        submission = queue.submissions[-1]
        assert submission["kind"] == expected_kind
        assert submission["max_active"] == expected_cap
        assert sorted(submission["tokens"]) == ["route-token-a", "route-token-b"]

        entry = audit.entries[-1]
        assert entry["action"] == expected_action
        assert "admin" in entry["actor"]
        assert entry["detail"]["job_id"] == body["job_id"]
        assert entry["detail"]["progress_id"] == body["progress_id"]
        assert entry["detail"]["targets"] == 2
        assert entry["detail"]["mode"] == "explicit"
        assert entry["detail"]["max_active"] == expected_cap
        serialized = str(entry)
        assert "route-token-a" not in serialized
        assert "route-token-b" not in serialized

    # Explicit-ID selection used to resolve every target via get_account().
    assert get_account_calls == []
