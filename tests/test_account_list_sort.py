"""1.9.80: server-side account list sorting before pagination.

Sorting is applied to the full filtered set, then the requested page is
projected; the default insertion-order path remains untouched.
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
            "access_token": _jwt(48 * 3600),
            "refresh_token": "rt-a",
            "management_id": "acct_a",
            "email": "a@example.com",
            "status": "正常",
            "quota": 5,
            "fail": 2,
            "last_used_at": 100,
            "created_at": 1000,
        },
        {
            "access_token": _jwt(3600),
            "refresh_token": "rt-b",
            "management_id": "acct_b",
            "email": "b@example.com",
            "status": "正常",
            "quota": 20,
            "fail": 0,
            "last_used_at": 300,
            "created_at": 3000,
        },
        {
            "access_token": _jwt(-3600),
            "refresh_token": "rt-c",
            "management_id": "acct_c",
            "email": "c@example.com",
            "status": "限流",
            "quota": 0,
            "fail": 5,
            "last_used_at": 200,
            "created_at": 2000,
        },
        {
            "access_token": "opaque-token-no-exp",
            "refresh_token": "rt-d",
            "management_id": "acct_d",
            "email": "d@example.com",
            "status": "正常",
            "quota": 999,
            "image_quota_unknown": True,
            "fail": 1,
            "last_used_at": 400,
            "created_at": 4000,
        },
        {
            "access_token": _jwt(5 * 3600),
            "refresh_token": "rt-e",
            "management_id": "acct_e",
            "email": "e@example.com",
            "status": "正常",
            "quota": 999,
            "fail": 0,
            "created_at": 5000,
            "_unlimited": True,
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

    def is_unlimited_image_quota_account(self, account: dict[str, Any]) -> bool:
        return bool(account.get("_unlimited"))


@pytest.fixture()
def list_client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(accounts_api, "account_service", _FakeAccountService(_records()))
    app = FastAPI()
    app.include_router(accounts_api.create_router())
    with TestClient(app) as client:
        yield client


def _emails(client: TestClient, **params: Any) -> list[str]:
    params.setdefault("page_size", 50)
    response = client.get("/api/accounts", headers=HEADERS, params=params)
    assert response.status_code == 200, response.text
    return [item["email"] for item in response.json()["items"]]


def test_account_sort_orders(list_client: TestClient) -> None:
    assert _emails(list_client) == [
        "a@example.com",
        "b@example.com",
        "c@example.com",
        "d@example.com",
        "e@example.com",
    ]
    assert _emails(list_client, sort="quota_asc") == [
        "c@example.com",
        "a@example.com",
        "b@example.com",
        "d@example.com",
        "e@example.com",
    ]
    assert _emails(list_client, sort="quota_desc") == [
        "e@example.com",
        "b@example.com",
        "a@example.com",
        "c@example.com",
        "d@example.com",
    ]
    assert _emails(list_client, sort="last_used_desc") == [
        "d@example.com",
        "b@example.com",
        "c@example.com",
        "a@example.com",
        "e@example.com",
    ]
    assert _emails(list_client, sort="last_used_asc") == [
        "e@example.com",
        "a@example.com",
        "c@example.com",
        "b@example.com",
        "d@example.com",
    ]
    assert _emails(list_client, sort="failures_desc") == [
        "c@example.com",
        "a@example.com",
        "d@example.com",
        "b@example.com",
        "e@example.com",
    ]
    assert _emails(list_client, sort="created_desc") == [
        "e@example.com",
        "d@example.com",
        "b@example.com",
        "c@example.com",
        "a@example.com",
    ]
    assert _emails(list_client, sort="created_asc") == [
        "a@example.com",
        "c@example.com",
        "b@example.com",
        "d@example.com",
        "e@example.com",
    ]
    assert _emails(list_client, sort="expires_asc") == [
        "c@example.com",
        "b@example.com",
        "e@example.com",
        "a@example.com",
        "d@example.com",
    ]


def test_account_sort_handles_filter_and_pagination(list_client: TestClient) -> None:
    response = list_client.get(
        "/api/accounts",
        headers=HEADERS,
        params={"sort": "quota_desc", "status": "正常", "page": 2, "page_size": 2},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total"] == 4
    assert payload["all_total"] == 5
    assert [item["email"] for item in payload["items"]] == [
        "a@example.com",
        "d@example.com",
    ]


def test_account_sort_invalid_falls_back_to_default(list_client: TestClient) -> None:
    assert _emails(list_client, sort="not-a-sort") == [
        "a@example.com",
        "b@example.com",
        "c@example.com",
        "d@example.com",
        "e@example.com",
    ]
    assert accounts_api._resolve_account_sort(None) == "default"


def test_epoch_sort_value_accepts_epoch_and_iso_strings() -> None:
    assert accounts_api._epoch_sort_value(1_700_000_000) == 1_700_000_000
    assert accounts_api._epoch_sort_value("1700000000") == 1_700_000_000
    assert accounts_api._epoch_sort_value("2023-11-14T22:13:20Z") == 1_700_000_000
    assert accounts_api._epoch_sort_value("") == 0
    assert accounts_api._epoch_sort_value(None) == 0
