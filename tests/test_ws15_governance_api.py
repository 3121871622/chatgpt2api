"""WS15: governance confirmation + credential-cleanup API safety.

The API layer must validate ``confirm`` *before* it calls the governance
service, must never delete accounts from an unconfirmed destructive request,
and must keep read-only audits (duplicates, cleanup candidates) out of the
mutating paths. Stubs replace only the account/log collaborators; the routes,
request models, and services under test stay real.
"""

from __future__ import annotations

import base64
import json
import time
from pathlib import Path
from typing import Any, Iterator

import pytest
from fastapi.testclient import TestClient

import api.accounts as accounts_api
import api.system as system_api
from api.app import create_app
from services.account_governance_service import AccountGovernanceService
from services.account_service import AccountService

TOKEN = "test-auth-key"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(create_app()) as test_client:
        yield test_client


# --------------------------------------------------------------------------- helpers


def _jwt(
    expires_in: int = 3600,
    *,
    subject: str | None = None,
) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
    now = int(time.time())
    payload: dict[str, object] = {"iat": now, "exp": now + expires_in}
    if subject:
        payload["https://api.openai.com/auth"] = {"chatgpt_account_id": subject}
    encoded = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return f"{header}.{encoded}.signature"


def _account(
    management_id: str,
    *,
    expires_in: int = 3600,
    refresh_token: str | None = "rt",
    status: str = "正常",
    **extra: object,
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "access_token": _jwt(expires_in, subject=management_id),
        "management_id": management_id,
        "status": status,
        "created_at": "2026-10-24 00:00:00",
        "source_type": "web",
    }
    if refresh_token is not None:
        record["refresh_token"] = refresh_token
    record.update(extra)
    return record


class _GovernanceAccounts:
    def __init__(self, records: list[dict[str, Any]]) -> None:
        self._records = list(records)
        self.deleted: list[list[str]] = []
        self.updated: list[tuple[list[str], dict[str, Any]]] = []

    def iter_account_records(self):
        return iter(self._records)

    def delete_accounts(self, tokens, return_items: bool = False):
        self.deleted.append(list(tokens))
        return {
            "removed": len(tokens),
            "removed_ids": list(tokens),
            "missing_tokens": [],
        }

    def update_accounts(self, tokens, updates, *, quiet: bool = True):
        self.updated.append((list(tokens), dict(updates)))
        return {
            "updated_ids": list(tokens),
            "removed_ids": [],
            "missing_tokens": [],
        }


class _GovernanceLogs:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int, str]] = []

    def cleanup_old(self, retention_hours: int, *, record_type: str = ""):
        self.calls.append(("cleanup", retention_hours, record_type))
        return {"removed": 0, "kept": 0, "removed_size_bytes": 0}

    def preview_cleanup_old(self, retention_hours: int, *, record_type: str = ""):
        self.calls.append(("preview", retention_hours, record_type))
        return {"removed": 0, "kept": 0, "removed_size_bytes": 0}


def _governance_fixture(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    dead: int = 3,
    usable: int = 1,
) -> tuple[AccountGovernanceService, _GovernanceAccounts]:
    records = [_account(f"acct_usable_{index}") for index in range(usable)]
    records.extend(
        _account(
            f"acct_dead_{index}",
            expires_in=-3600,
            refresh_token_invalid_at="2026-10-24T00:00:00Z",
        )
        for index in range(dead)
    )
    accounts = _GovernanceAccounts(records)
    service = AccountGovernanceService(
        data_dir=tmp_path,
        account_service=accounts,
        log_service=_GovernanceLogs(),
    )
    monkeypatch.setattr(system_api, "account_governance_service", service)
    return service, accounts


def _account_service_shell(
    records: list[dict[str, Any]],
    deleted: list[list[str]],
) -> AccountService:
    """An AccountService shell whose only input is a read-only record list."""
    service = object.__new__(AccountService)

    def fake_delete(tokens, return_items: bool = False):
        deleted.append(list(tokens))
        return {
            "removed": len(tokens),
            "removed_ids": list(tokens),
            "missing_tokens": [],
            "items": [],
        }

    service.iter_account_records = lambda: iter(records)  # type: ignore[method-assign]
    service.delete_accounts = fake_delete  # type: ignore[method-assign]
    return service


def _patch_account_service(
    monkeypatch: pytest.MonkeyPatch,
    records: list[dict[str, Any]],
) -> list[list[str]]:
    deleted: list[list[str]] = []
    monkeypatch.setattr(
        accounts_api,
        "account_service",
        _account_service_shell(records, deleted),
    )
    return deleted


# --------------------------------------------------------------- governance run


@pytest.mark.parametrize("mode", ["purge", "disable"])
def test_unconfirmed_destructive_mode_previews_without_mutating(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    mode: str,
) -> None:
    _service, accounts = _governance_fixture(monkeypatch, tmp_path)

    response = client.post(
        "/api/system/account-governance/run",
        headers=HEADERS,
        json={"mode": mode, "dry_run": False},
    )

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["error"]["code"] == "confirmation_required"
    preview = detail["preview"]
    assert preview["effective_mode"] == mode
    assert preview["would_touch"] == 3
    assert preview["candidate_fingerprint"]
    assert preview["confirmation"]["preview_only"] is True
    assert accounts.deleted == []
    assert accounts.updated == []


def test_configured_destructive_mode_also_requires_confirmation(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    service, accounts = _governance_fixture(monkeypatch, tmp_path)
    service.save_config({"mode": "purge"})

    response = client.post(
        "/api/system/account-governance/run",
        headers=HEADERS,
        json={"dry_run": False},
    )

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["error"]["code"] == "confirmation_required"
    assert detail["preview"]["effective_mode"] == "purge"
    assert detail["preview"]["would_touch"] == 3
    assert accounts.deleted == []


def test_confirmed_purge_executes_after_preview(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _service, accounts = _governance_fixture(monkeypatch, tmp_path)

    preview = client.post(
        "/api/system/account-governance/run",
        headers=HEADERS,
        json={"mode": "purge", "dry_run": True},
    )
    assert preview.status_code == 200
    preview_report = preview.json()["report"]
    assert preview_report["executed"] is False
    assert preview_report["would_touch"] == 3
    assert accounts.deleted == []
    fingerprint = preview_report["candidate_fingerprint"]
    assert fingerprint

    confirmed = client.post(
        "/api/system/account-governance/run",
        headers=HEADERS,
        json={
            "mode": "purge",
            "dry_run": False,
            "confirm": True,
            "expected_fingerprint": fingerprint,
        },
    )

    assert confirmed.status_code == 200
    report = confirmed.json()["report"]
    assert report["confirmation"]["confirmed"] is True
    assert report["executed"] is True
    assert report["removed"] == 3
    assert len(accounts.deleted) == 1
    assert len(accounts.deleted[0]) == 3
    assert accounts.updated == []


def test_stale_fingerprint_blocks_execution(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _service, accounts = _governance_fixture(monkeypatch, tmp_path)

    response = client.post(
        "/api/system/account-governance/run",
        headers=HEADERS,
        json={
            "mode": "purge",
            "dry_run": False,
            "confirm": True,
            "expected_fingerprint": "stale-fingerprint",
        },
    )

    assert response.status_code == 200
    report = response.json()["report"]
    assert report["confirmation_stale"] is True
    assert report["executed"] is False
    assert report["effective_mode"] == "report"
    assert report["requires_confirmation"] is True
    assert accounts.deleted == []
    assert accounts.updated == []


# ---------------------------------------------------------- credential cleanup


def _cleanup_records() -> list[dict[str, Any]]:
    return [
        _account("acct_usable"),
        _account(
            "acct_strict",
            expires_in=-3600,
            refresh_token="rt-strict",
            refresh_token_invalid_at="2026-10-24T00:00:00Z",
        ),
        _account("acct_rt_missing", expires_in=-3600, refresh_token=None),
    ]


def test_credential_cleanup_strict_never_deletes_rt_missing(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    records = _cleanup_records()
    strict_token = str(records[1]["access_token"])
    missing_token = str(records[2]["access_token"])
    deleted = _patch_account_service(monkeypatch, records)

    dry = client.post(
        "/api/accounts/credential-cleanup",
        headers=HEADERS,
        json={},
    )
    assert dry.status_code == 200
    dry_body = dry.json()
    assert dry_body["dry_run"] is True
    assert dry_body["scope"] == "strict"
    assert dry_body["candidates"] == 1
    assert dry_body["strict_candidates"] == 1
    assert dry_body["refresh_missing_candidates"] == 1
    assert dry_body["rt_missing_excluded"] == 1
    assert dry_body["candidate_ids"] == ["acct_strict"]
    assert deleted == []

    all_scope = client.post(
        "/api/accounts/credential-cleanup",
        headers=HEADERS,
        json={"scope": "all"},
    )
    assert all_scope.status_code == 200
    assert all_scope.json()["candidates"] == 2
    assert all_scope.json()["rt_missing_excluded"] == 0
    assert deleted == []

    real = client.post(
        "/api/accounts/credential-cleanup",
        headers=HEADERS,
        json={"dry_run": False, "confirm": True},
    )
    assert real.status_code == 200
    real_body = real.json()
    assert real_body["removed"] == 1
    assert deleted == [[strict_token]]
    assert missing_token not in deleted[0]


def test_credential_cleanup_requires_confirmation(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deleted = _patch_account_service(monkeypatch, _cleanup_records())

    refused = client.post(
        "/api/accounts/credential-cleanup",
        headers=HEADERS,
        json={"dry_run": False},
    )

    assert refused.status_code == 400
    assert refused.json()["detail"]["error"]["code"] == "confirmation_required"
    assert deleted == []


def test_credential_cleanup_candidates_endpoint_is_read_only(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deleted = _patch_account_service(monkeypatch, _cleanup_records())

    response = client.get(
        "/api/accounts/credential-cleanup/candidates",
        headers=HEADERS,
        params={"limit": 10},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["read_only"] is True
    assert payload["strict_cleanup"] == 1
    assert payload["strict_cleanup_ids"] == ["acct_strict"]
    assert payload["refresh_missing"] == 1
    assert payload["refresh_missing_ids"] == ["acct_rt_missing"]
    assert deleted == []


# ------------------------------------------------------------------ duplicates


def test_duplicates_endpoint_returns_read_only_report(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    records = [
        _account("acct_a1", email="Same@Example.com", refresh_token="rt-1"),
        _account("acct_a2", email="same@example.com", expires_in=-3600, refresh_token="rt-2"),
        _account("acct_unique", email="other@example.com", refresh_token="rt-3"),
    ]
    deleted = _patch_account_service(monkeypatch, records)

    response = client.get(
        "/api/accounts/duplicates",
        headers=HEADERS,
        params={"max_groups": 5, "max_members": 2},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["read_only"] is True
    assert payload["total_accounts"] == 3
    assert payload["limits"] == {"max_groups": 5, "max_members": 2}
    assert payload["duplicate_email"]["group_count"] == 1
    group = payload["duplicate_email"]["items"][0]
    assert group["email"] == "same@example.com"
    assert group["count"] == 2
    assert group["suggested_keep"] == "acct_a1"
    assert [member["account_id"] for member in group["members"]] == ["acct_a1", "acct_a2"]
    assert payload["duplicate_upstream_subject"]["group_count"] == 0
    assert payload["duplicate_refresh_token"]["group_count"] == 0

    serialized = json.dumps(payload, ensure_ascii=False)
    assert "signature" not in serialized
    assert "rt-1" not in serialized
    assert deleted == []
