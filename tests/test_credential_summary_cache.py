"""1.9.54: credential-summary caching and store-version invalidation.

``GET /api/accounts/credential-summary`` scans the whole pool.  The result is
cached for 5 seconds and invalidated as soon as the account store version
changes (import/delete/update/refresh), so tests can deterministically observe
both cache hits and invalidation without sleeping.
"""

from __future__ import annotations

import base64
import hashlib
import json
import time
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


def _jwt(expires_in_seconds: int, subject: str = "") -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
    claims: dict[str, object] = {"exp": int(time.time()) + expires_in_seconds}
    if subject:
        claims["sub"] = subject
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"{header}.{payload}.signature"


def _account(
    label: str,
    *,
    expires_in: int,
    rt: str | None = "rt",
    rt_invalid: bool = False,
) -> dict[str, Any]:
    digest = hashlib.sha256(label.encode("utf-8")).hexdigest()[:24]
    record: dict[str, Any] = {
        "access_token": _jwt(expires_in, label),
        "management_id": f"acct_{digest}",
        "status": "正常",
    }
    if rt is not None:
        record["refresh_token"] = rt
    if rt_invalid:
        record["refresh_token_invalid_at"] = "2026-10-24T00:00:00Z"
    return record


def _summary_records() -> list[dict[str, Any]]:
    return [
        {**_account("valid-jwt", expires_in=48 * 3600, rt="rt-1"), "email": "valid@example.com"},
        {**_account("expiring-jwt", expires_in=3600, rt="rt-2"), "email": "expiring@example.com"},
        {**_account("recoverable-jwt", expires_in=-3600, rt="rt-3"), "email": "recoverable@example.com"},
        {
            **_account(
                "unavailable-jwt",
                expires_in=-3600,
                rt="rt-4",
                rt_invalid=True,
            ),
            "email": "unavailable@example.com",
        },
        {
            **_account("unavailable-no-rt-jwt", expires_in=-3600, rt=None),
            "email": "no-rt@example.com",
        },
    ]


class _FakeSummaryAccounts:
    def __init__(self, records: list[dict[str, Any]]) -> None:
        self.records = list(records)
        self.version = 1
        self.iter_calls = 0

    def store_version(self) -> int:
        return self.version

    def account_count(self) -> int:
        return len(self.records)

    def iter_account_records(self):
        self.iter_calls += 1
        return iter(self.records)


@pytest.fixture(autouse=True)
def _clear_summary_cache() -> None:
    accounts_api._invalidate_credential_summary_cache()
    yield
    accounts_api._invalidate_credential_summary_cache()


@pytest.fixture()
def summary_client(monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, _FakeSummaryAccounts]:
    fake = _FakeSummaryAccounts(_summary_records())
    monkeypatch.setattr(accounts_api, "account_service", fake)
    app = FastAPI()
    app.include_router(accounts_api.create_router())
    with TestClient(app) as client:
        yield client, fake


def test_credential_summary_caches_scan_and_invalidates_on_store_version(
    summary_client: tuple[TestClient, _FakeSummaryAccounts],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, fake = summary_client
    first = client.get("/api/accounts/credential-summary", headers=HEADERS)
    assert first.status_code == 200, first.text
    payload = first.json()
    assert payload["total"] == 5
    assert payload["availability"] == {"usable": 2, "recoverable": 1, "unavailable": 2}
    assert payload["access"] == {"valid": 1, "expiring": 1, "invalid": 3}
    assert payload["refresh"] == {"valid": 3, "missing": 1, "invalid": 1}
    assert payload["cleanup_candidates"] == 2
    assert "cleanup_tokens" not in payload
    assert fake.iter_calls == 1

    second = client.get("/api/accounts/credential-summary", headers=HEADERS)
    assert second.status_code == 200
    assert second.json() == payload
    assert fake.iter_calls == 1

    # A store mutation bumps the version; the next request must rescan at once.
    fake.version += 1
    fake.records.append(
        {**_account("new-valid-jwt", expires_in=48 * 3600, rt="rt-5"), "email": "new@example.com"}
    )
    third = client.get("/api/accounts/credential-summary", headers=HEADERS)
    assert third.status_code == 200
    assert third.json()["total"] == 6
    assert third.json()["availability"]["usable"] == 3
    assert fake.iter_calls == 2

    # TTL expiry now serves the previous snapshot immediately (SWR) and
    # refreshes it in one background scan.
    monkeypatch.setattr(accounts_api, "_CREDENTIAL_SUMMARY_CACHE_TTL_SECONDS", 0.0)
    previous_cached_at = accounts_api._CREDENTIAL_SUMMARY_CACHE[2]
    fourth = client.get("/api/accounts/credential-summary", headers=HEADERS)
    assert fourth.status_code == 200
    assert fourth.json() == third.json()
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        cached = accounts_api._CREDENTIAL_SUMMARY_CACHE
        if (
            cached is not None
            and cached[2] > previous_cached_at
            and not accounts_api._CREDENTIAL_SUMMARY_REFRESH_ACTIVE
        ):
            break
        time.sleep(0.01)
    assert fake.iter_calls == 3
    monkeypatch.setattr(accounts_api, "_CREDENTIAL_SUMMARY_CACHE_TTL_SECONDS", 60.0)
    fifth = client.get("/api/accounts/credential-summary", headers=HEADERS)
    assert fifth.status_code == 200
    assert fifth.json() == third.json()
    assert fake.iter_calls == 3


def test_credential_summary_returns_copies_and_supports_include_tokens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeSummaryAccounts(_summary_records())
    monkeypatch.setattr(accounts_api, "account_service", fake)

    first = accounts_api._credential_summary()
    assert "cleanup_tokens" not in first
    first["availability"]["usable"] = 999
    first["access"]["expiring"] = 999

    second = accounts_api._credential_summary()
    assert second["availability"]["usable"] == 2
    assert second["access"]["expiring"] == 1
    assert "cleanup_tokens" not in second
    assert fake.iter_calls == 1

    with_tokens = accounts_api._credential_summary(include_tokens=True)
    assert len(with_tokens["cleanup_tokens"]) == 2
    assert set(with_tokens["cleanup_tokens"]) == {
        record["access_token"]
        for record in fake.records
        if record["email"] in {"unavailable@example.com", "no-rt@example.com"}
    }
    assert fake.iter_calls == 1

    expiring = [
        record
        for record in fake.records
        if accounts_api._credential_matches_filter(record, "at_expiring")
    ]
    assert len(expiring) == second["access"]["expiring"] == 1
    assert expiring[0]["email"] == "expiring@example.com"


def test_real_account_mutations_invalidate_credential_summary_cache(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = AccountService(
        DatabaseStorageBackend(f"sqlite:///{(tmp_path / 'summary-cache.db').as_posix()}"),
    )
    sealed = _jwt(48 * 3600, "sealed")
    unavailable = _jwt(-3600, "unavailable")
    service.add_account_items(
        [
            {
                "access_token": sealed,
                "refresh_token": "rt-sealed",
                "email": "sealed@example.com",
            },
            {
                "access_token": unavailable,
                "refresh_token": "rt-dead",
                "refresh_token_invalid_at": "2026-10-24T00:00:00Z",
                "email": "dead@example.com",
            },
        ],
        return_items=False,
        restore=True,
    )
    monkeypatch.setattr(accounts_api, "account_service", service)
    accounts_api._invalidate_credential_summary_cache()

    iter_calls: list[int] = []
    original_iter = service.iter_account_records

    def counting_iter():
        iter_calls.append(1)
        return original_iter()

    monkeypatch.setattr(service, "iter_account_records", counting_iter)

    first = accounts_api._credential_summary()
    assert first["total"] == 2
    assert first["availability"] == {"usable": 1, "recoverable": 0, "unavailable": 1}
    assert accounts_api._credential_summary() == first
    assert len(iter_calls) == 1

    added = _jwt(48 * 3600, "added")
    service.add_accounts([added], return_items=False)
    second = accounts_api._credential_summary()
    assert second["total"] == 3
    assert second["availability"]["usable"] == 2
    assert len(iter_calls) == 2

    service.delete_accounts([unavailable], return_items=False)
    third = accounts_api._credential_summary()
    assert third["total"] == 2
    assert third["availability"]["unavailable"] == 0
    assert len(iter_calls) == 3
