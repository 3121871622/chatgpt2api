"""1.9.85: import accounting, observability and non-destructive post-import sync.

Production evidence (2026-12-19 read-only probe):

* the registration tool's auto-export logged 118 HTTP-200 imports (2026-12-06
  .. 2026-12-09) but only ~88 of those accounts existed in the pool;
* ``auto_remove_invalid_accounts`` is True there, so an import whose inline
  ``sync_after_import`` validation fails is added and then deleted inside the
  same request (``added=N`` / pool never grew);
* the re-import of an existing token with a new refresh_token was reported as
  plain ``skipped`` — indistinguishable from an unchanged duplicate.

These tests pin the fixes: an import-triggered sync no longer deletes rows,
the response/audit classify updated-existing vs skipped accurately, invalid
payload entries are counted, and audit records carry duration for diagnosis.
"""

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

HEADERS = {"Authorization": "Bearer test-auth-key"}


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


def _make_service(tmp_path: Path, name: str = "import-resilience.db") -> AccountService:
    return AccountService(
        DatabaseStorageBackend(f"sqlite:///{(tmp_path / name).as_posix()}")
    )


def _add_app() -> FastAPI:
    app = FastAPI()
    app.include_router(accounts_api.create_router())
    return app


def test_import_sync_keeps_the_row_when_validation_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The import sync must never auto-remove the account it just added."""
    service = _make_service(tmp_path)
    audit = _RecordingAudit()
    monkeypatch.setattr(accounts_api, "account_service", service)
    monkeypatch.setattr(accounts_api, "audit_service", audit)

    token = "fresh-import-token-" + "f" * 20
    seen_remove_flags: list[Any] = []

    def fake_fetch(token_in: str, event: str = "", remove_invalid: Any = None, **kwargs: Any) -> dict | None:
        # Production runs with auto_remove_invalid_accounts=True (config
        # default).  Passing remove_invalid=None used to delete the row here.
        seen_remove_flags.append(remove_invalid)
        service.handle_invalid_token(
            token_in,
            event or "sync_accounts_and_quota",
            error="token invalidated",
            remove=remove_invalid,
        )
        raise RuntimeError("token invalidated")

    monkeypatch.setattr(service, "fetch_remote_info", fake_fetch)

    with TestClient(_add_app()) as client:
        response = client.post(
            "/api/accounts",
            headers=HEADERS,
            json={
                "tokens": [token],
                "sync_after_import": True,
                "return_items": False,
            },
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["added"] == 1
    assert body["removed"] == 0
    assert body["removed_ids"] == []
    # The account is still in the pool even though its validation failed.
    assert service.get_account(token) is not None
    assert service.account_count() == 1
    assert seen_remove_flags == [False]

    entry = audit.entries[-1]
    assert entry["action"] == "account.import"
    assert entry["detail"]["auto_remove_invalid"] is False
    assert entry["detail"]["removed"] == 0
    assert entry["detail"]["still_present"] == 1
    assert isinstance(entry["detail"]["duration_ms"], int)
    assert entry["detail"]["duration_ms"] >= 0

    # Prove the regression is real: with remove_invalid=None (the old call)
    # handle_invalid_token honours auto_remove_invalid_accounts=True and drops
    # the account.
    other = service.add_account_items(
        [{"access_token": "other-token-" + "o" * 20}], return_items=False
    )
    assert other["added"] == 1
    service.handle_invalid_token("other-token-" + "o" * 20, "sync_accounts_and_quota", error="x")
    assert service.get_account("other-token-" + "o" * 20) is None


def test_import_sync_crash_still_returns_saved_counts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A post-write sync exception must not turn a saved import into a 500."""
    service = _make_service(tmp_path)
    audit = _RecordingAudit()
    monkeypatch.setattr(accounts_api, "account_service", service)
    monkeypatch.setattr(accounts_api, "audit_service", audit)

    def boom(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("sync backend exploded")

    monkeypatch.setattr(service, "sync_accounts_and_quota", boom)
    token = "survives-sync-crash-" + "c" * 20

    with TestClient(_add_app()) as client:
        response = client.post(
            "/api/accounts",
            headers=HEADERS,
            json={"tokens": [token], "sync_after_import": True, "return_items": False},
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["added"] == 1
    assert body["synced"] == 0
    assert body["removed"] == 0
    assert any(err.get("code") == "import_sync_failed" for err in body["errors"])
    assert service.get_account(token) is not None
    assert audit.entries[-1]["detail"]["sync_error"] is True
    assert audit.entries[-1]["detail"]["added"] == 1


def test_import_response_and_audit_classify_updated_vs_skipped(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _make_service(tmp_path)
    audit = _RecordingAudit()
    monkeypatch.setattr(accounts_api, "account_service", service)
    monkeypatch.setattr(accounts_api, "audit_service", audit)

    accounts = [
        {"access_token": "acct-import-a-" + "a" * 20, "refresh_token": "rt-a", "email": "a@example.com"},
        {"access_token": "acct-import-b-" + "b" * 20, "refresh_token": "rt-b", "email": "b@example.com"},
    ]
    with TestClient(_add_app()) as client:
        first = client.post(
            "/api/accounts",
            headers=HEADERS,
            json={"accounts": accounts, "sync_after_import": False, "return_items": False},
        )
        assert first.status_code == 200, first.text
        first_body = first.json()
        assert first_body["added"] == 2
        assert first_body["skipped"] == 0
        assert first_body["updated"] == 0
        assert first_body["invalid"] == 0

        same = client.post(
            "/api/accounts",
            headers=HEADERS,
            json={"accounts": accounts, "sync_after_import": False, "return_items": False},
        )
        assert same.status_code == 200, same.text
        same_body = same.json()
        assert same_body["added"] == 0
        assert same_body["skipped"] == 2
        assert same_body["updated"] == 0

        changed = [
            {**accounts[0], "refresh_token": "rt-a-rotated"},
            # unchanged duplicate: must not be counted as updated
            accounts[1],
        ]
        again = client.post(
            "/api/accounts",
            headers=HEADERS,
            json={"accounts": changed, "sync_after_import": False, "return_items": False},
        )
        assert again.status_code == 200, again.text
        again_body = again.json()
        assert again_body["added"] == 0
        assert again_body["skipped"] == 2
        assert again_body["updated"] == 1
        assert service.get_account(accounts[0]["access_token"])["refresh_token"] == "rt-a-rotated"

        # Malformed entries must be visible instead of vanishing silently.
        mixed = client.post(
            "/api/accounts",
            headers=HEADERS,
            json={
                "accounts": [{"email": "no-token@example.com"}, {"access_token": "acct-import-c-" + "c" * 20}],
                "sync_after_import": False,
                "return_items": False,
            },
        )
        assert mixed.status_code == 200, mixed.text
        assert mixed.json()["added"] == 1
        assert mixed.json()["invalid"] == 1

    last = audit.entries[-1]
    assert last["action"] == "account.import"
    assert last["detail"]["added"] == 1
    assert last["detail"]["invalid_payloads"] == 1
    assert last["detail"]["updated"] == 0
    assert isinstance(last["detail"]["duration_ms"], int)

    changed_entry = audit.entries[-2]
    assert changed_entry["detail"]["updated"] == 1
    assert changed_entry["detail"]["still_present"] == 2
    # audit never stores token values
    serialized = json.dumps(audit.entries, ensure_ascii=False)
    for item in accounts:
        assert item["access_token"] not in serialized


def test_account_sync_route_does_not_auto_remove_invalid_accounts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The batch sync action (used right after a UI import) is non-destructive."""
    service = _make_service(tmp_path)
    audit = _RecordingAudit()
    queue = _RecordingQueue()
    token = "sync-route-token-" + "s" * 20
    seeded = service.add_account_items(
        [{"access_token": token, "refresh_token": "rt-sync"}], return_items=False
    )
    assert seeded["added"] == 1
    account_id = service.get_account(token)["management_id"]

    monkeypatch.setattr(accounts_api, "account_service", service)
    monkeypatch.setattr(accounts_api, "audit_service", audit)
    monkeypatch.setattr(accounts_api, "job_queue", lambda: queue)
    monkeypatch.setattr(
        accounts_api,
        "config",
        type("_Cfg", (), {"account_batch_concurrency": 7})(),
    )

    flags: list[Any] = []

    def fake_fetch(token_in: str, event: str = "", remove_invalid: Any = None, **kwargs: Any) -> dict | None:
        flags.append(remove_invalid)
        if remove_invalid is None or remove_invalid:
            service.handle_invalid_token(token_in, event, error="bad", remove=remove_invalid)
            raise RuntimeError("bad token")
        # Nondestructive: mark the account 异常 but keep it.
        account = service.get_account(token_in)
        return account

    monkeypatch.setattr(service, "fetch_remote_info", fake_fetch)

    with TestClient(_add_app()) as client:
        response = client.post(
            "/api/accounts/sync",
            headers=HEADERS,
            json={"account_ids": [account_id]},
        )

    assert response.status_code == 200, response.text
    submission = queue.submissions[-1]
    assert submission["kind"] == "sync"
    worker = submission["worker"]
    for selected_token in submission["tokens"]:
        worker(selected_token)

    assert flags and all(flag is False for flag in flags)
    assert service.get_account(token) is not None
    assert service.account_count() == 1
