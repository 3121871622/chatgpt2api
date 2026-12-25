"""1.9.54: account list keyword search and credential filtering.

The placeholder promises ID / email / token / plan / source search, but the old
matcher never looked at management_id or display_name and always lowercased the
full access token for every account.  Tokens are now opt-in via
``search_token=true``; short identity fields come first.  The ``at_expiring``
credential filter uses the same bucket as credential-summary.access.expiring.
"""

from __future__ import annotations

import base64
import json
import time
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.accounts as accounts_api

TOKEN = "test-auth-key"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


def _jwt(expires_in_seconds: int | None) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
    claims: dict[str, object] = {}
    if expires_in_seconds is not None:
        claims["exp"] = int(time.time()) + expires_in_seconds
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"{header}.{payload}.signature"


def _records() -> list[dict[str, Any]]:
    return [
        {
            "access_token": "alpha-token-tokensecretalpha",
            "refresh_token": "rt-alpha",
            "management_id": "acct_alpha0000000000000001",
            "email": "alpha@example.com",
            "display_name": "Alpha Display",
            "user_id": "user-alpha",
            "account_id": "acct-upstream-alpha",
            "type": "plus",
            "plan_type": "pro",
            "source_type": "web",
            "status": "正常",
        },
        {
            "access_token": _jwt(3600),
            "refresh_token": "rt-beta",
            "management_id": "acct_beta00000000000000002",
            "email": "beta@example.com",
            "user_id": "user-beta",
            "type": "free",
            "source_type": "web",
            "status": "正常",
        },
        {
            "access_token": _jwt(48 * 3600),
            "refresh_token": "rt-gamma",
            "management_id": "acct_gamma0000000000000003",
            "email": "gamma@example.com",
            "user_id": "user-gamma",
            "type": "plus",
            "source_type": "codex",
            "status": "限流",
        },
        {
            "access_token": _jwt(-3600),
            "refresh_token": "rt-delta",
            "management_id": "acct_delta0000000000000004",
            "email": "delta@example.com",
            "user_id": "user-delta",
            "type": "free",
            "source_type": "web",
            "status": "正常",
        },
    ]


class _FakeAccountService:
    def __init__(self, records: list[dict[str, Any]]) -> None:
        self._records = list(records)

    def account_count(self) -> int:
        return len(self._records)

    def iter_account_records(self):
        return iter(self._records)

    def iter_account_window(self, start: int, stop: int) -> list[dict[str, Any]]:
        return [dict(item) for item in self._records[start:stop]]


@pytest.fixture()
def list_client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(accounts_api, "account_service", _FakeAccountService(_records()))
    app = FastAPI()
    app.include_router(accounts_api.create_router())
    with TestClient(app) as client:
        yield client


def _get(client: TestClient, **params: Any) -> dict[str, Any]:
    response = client.get("/api/accounts", headers=HEADERS, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_keyword_search_matches_short_identity_fields_by_default(
    list_client: TestClient,
) -> None:
    for keyword, expected_emails in (
        ("alpha@example.com", ["alpha@example.com"]),
        ("acct_alpha0000000000000001", ["alpha@example.com"]),
        ("Alpha Display", ["alpha@example.com"]),
        ("user-alpha", ["alpha@example.com"]),
        ("acct-upstream-alpha", ["alpha@example.com"]),
        ("plus", ["alpha@example.com", "gamma@example.com"]),
        ("free", ["beta@example.com", "delta@example.com"]),
        ("codex", ["gamma@example.com"]),
        ("限流", ["gamma@example.com"]),
    ):
        payload = _get(list_client, keyword=keyword)
        assert payload["total"] == len(expected_emails), (keyword, payload["total"])
        assert sorted(item["email"] for item in payload["items"]) == sorted(expected_emails)


def test_token_search_is_opt_in(list_client: TestClient) -> None:
    default = _get(list_client, keyword="tokensecretalpha")
    assert default["total"] == 0
    assert default["items"] == []

    explicit = _get(list_client, keyword="tokensecretalpha", search_token="true")
    assert explicit["total"] == 1
    assert explicit["items"][0]["email"] == "alpha@example.com"
    # The console sends 1/0 query values.
    numeric_flag = _get(list_client, keyword="tokensecretalpha", search_token="1")
    assert numeric_flag["total"] == 1
    assert _get(list_client, keyword="tokensecretalpha", search_token="0")["total"] == 0
    # search_token alone must not turn an empty keyword into a filter.
    unfiltered = _get(list_client, search_token="true")
    assert unfiltered["total"] == 4


def test_credential_filter_at_expiring_matches_summary_bucket(
    list_client: TestClient,
) -> None:
    expiring = _get(list_client, credential="at_expiring")
    assert expiring["total"] == 1
    assert expiring["items"][0]["email"] == "beta@example.com"
    assert expiring["items"][0]["access_token_status"] == "expiring"

    combined = _get(
        list_client,
        credential="at_expiring",
        keyword="beta@example.com",
    )
    assert combined["total"] == 1

    records = _records()
    assert accounts_api._credential_matches_filter(records[1], "at_expiring") is True
    for record in (records[0], records[2], records[3]):
        assert accounts_api._credential_matches_filter(record, "at_expiring") is False


def test_selection_preview_filter_respects_search_token(list_client: TestClient) -> None:
    def preview(**selection: Any) -> dict[str, Any]:
        response = list_client.post(
            "/api/accounts/selection-preview",
            headers=HEADERS,
            json={
                "selection": {
                    "mode": "filter",
                    "keyword": selection.get("keyword", ""),
                    "search_token": selection.get("search_token", False),
                    "status": "all",
                    "group_id": "all",
                    "credential": "all",
                }
            },
        )
        assert response.status_code == 200, response.text
        return response.json()

    assert preview(keyword="tokensecretalpha")["matching_count"] == 0
    assert preview(keyword="tokensecretalpha", search_token=True)["matching_count"] == 1
    assert preview(keyword="Alpha Display")["matching_count"] == 1
    assert preview(keyword="acct_beta00000000000000002")["matching_count"] == 1
