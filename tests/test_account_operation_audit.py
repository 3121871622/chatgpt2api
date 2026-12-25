"""1.9.54: audit coverage for group binding and selection scope details."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.accounts as accounts_api
from services.account_service import AccountService
from services.storage.database_storage import DatabaseStorageBackend

TOKEN = "test-auth-key"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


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


def test_selection_audit_detail_summarizes_scope_without_keyword_value() -> None:
    scope = accounts_api.AccountSelectionScope(
        mode="filter",
        keyword="tokensecret-should-not-leak",
        search_token=True,
        status="normal",
        group_id="vip",
        credential="at_expiring",
        excluded_account_ids=["acct_excluded"],
    )
    detail = accounts_api._selection_audit_detail(
        scope,
        targets_count=12,
        missing_count=2,
    )
    assert detail["mode"] == "filter"
    assert detail["targets"] == 12
    assert detail["missing"] == 2
    assert detail["requested"] == 14
    assert detail["filter_status"] == "normal"
    assert detail["filter_group_id"] == "vip"
    assert detail["filter_credential"] == "at_expiring"
    assert detail["filter_search_token"] is True
    assert detail["keyword_present"] is True
    assert "tokensecret" not in json.dumps(detail, ensure_ascii=False)


def test_group_bind_records_audit_and_never_leaks_token_keyword(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = AccountService(
        DatabaseStorageBackend(f"sqlite:///{(tmp_path / 'group-bind-audit.db').as_posix()}"),
    )
    token = "group-bind-tokensecret-" + "g" * 20
    service.add_account_items(
        [
            {
                "access_token": token,
                "email": "bind@example.com",
                "group_id": "old-group",
                "status": "正常",
            }
        ],
        return_items=False,
    )
    account_id = next(service.iter_account_records())["management_id"]
    audit = _RecordingAudit()
    monkeypatch.setattr(accounts_api, "account_service", service)
    monkeypatch.setattr(accounts_api, "audit_service", audit)
    app = FastAPI()
    app.include_router(accounts_api.create_router())

    with TestClient(app) as client:
        response = client.post(
            "/api/accounts/group",
            headers=HEADERS,
            json={
                "selection": {
                    "mode": "filter",
                    "keyword": "tokensecret",
                    "search_token": True,
                    "status": "all",
                    "group_id": "all",
                    "credential": "all",
                },
                "group_id": "__ungrouped__",
            },
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["group_id"] == ""
    assert body["updated_ids"] == [account_id]
    assert next(service.iter_account_records())["group_id"] == ""

    entry = audit.entries[-1]
    assert entry["action"] == "account.group_bind"
    assert entry["target"] == "1 个账号"
    assert "admin" in entry["actor"]
    assert entry["detail"]["mode"] == "filter"
    assert entry["detail"]["targets"] == 1
    assert entry["detail"]["filter_search_token"] is True
    assert entry["detail"]["keyword_present"] is True
    assert entry["detail"]["group_id"] == ""
    assert entry["detail"]["updated"] == 1
    serialized = json.dumps(entry, ensure_ascii=False)
    assert token not in serialized
    assert "tokensecret" not in serialized
