"""1.9.61: cached keyword haystack and credential status for account filters.

The list/search filters scan the whole pool.  Rebuilding an 11-field lowercase
haystack and re-projecting credential lifecycles for every account on every
request dominated ``status=normal`` / keyword / ``credential=...`` latency.
Both projections are now LRU-cached; these tests pin the matching semantics and
that updates/time progression still produce fresh results.
"""

from __future__ import annotations

import base64
import json
import time
from typing import Any

import api.accounts as accounts_api


def _jwt(expires_in_seconds: int | None, *, issued_in_seconds: int | None = None) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
    claims: dict[str, object] = {}
    if expires_in_seconds is not None:
        claims["exp"] = int(time.time()) + expires_in_seconds
    if issued_in_seconds is not None:
        claims["iat"] = int(time.time()) + issued_in_seconds
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"{header}.{payload}.signature"


def _account(**overrides: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "access_token": _jwt(48 * 3600),
        "refresh_token": "rt-alpha",
        "management_id": "acct_alpha0000000000000001",
        "email": "alpha@example.com",
        "display_name": "Alpha Display",
        "user_id": "user-alpha",
        "account_id": "acct-upstream-alpha",
        "type": "plus",
        "plan_type": "pro",
        "source_type": "codex",
        "status": "正常",
        "proxy": "http://proxy-alpha:8080",
        "group_id": "group-alpha",
        "last_remote_check_result": "",
        "refresh_token_invalid_at": None,
    }
    record.update(overrides)
    return record


def test_keyword_haystack_matches_each_short_field_case_insensitively() -> None:
    account = _account()
    for keyword in (
        "ALPHA@EXAMPLE.COM",
        "ACCT_ALPHA0000000000000001",
        "alpha display",
        "USER-ALPHA",
        "acct-upstream-alpha",
        "plus",
        "pro",
        "codex",
        "正常",
        "proxy-alpha",
        "group-alpha",
    ):
        assert accounts_api._account_matches_keyword(account, keyword) is True, keyword


def test_keyword_haystack_does_not_cross_field_boundaries() -> None:
    account = _account()
    # Matches end with "example.com" and the next field starts with "acct_";
    # the separator must keep that from producing a phantom match.
    assert accounts_api._account_matches_keyword(account, "example.comacct_") is False


def test_keyword_token_search_remains_opt_in() -> None:
    account = _account(access_token="header.tokensecretalpha.signature")
    assert accounts_api._account_matches_keyword(account, "tokensecretalpha") is False
    assert (
        accounts_api._account_matches_keyword(account, "tokensecretalpha", search_token=True)
        is True
    )
    assert accounts_api._account_matches_keyword(account, "   ") is True
    assert (
        accounts_api._account_matches_keyword(account, "tokensecretalpha", search_token=False)
        is False
    )


def test_keyword_haystack_cache_hits_and_refreshes_on_field_change() -> None:
    accounts_api._cached_keyword_haystack.cache_clear()
    account = _account()
    assert accounts_api._account_matches_keyword(account, "alpha@example.com") is True
    info_after_first = accounts_api._cached_keyword_haystack.cache_info()
    assert info_after_first.misses == 1
    assert accounts_api._account_matches_keyword(account, "ALPHA@EXAMPLE.COM") is True
    info_after_second = accounts_api._cached_keyword_haystack.cache_info()
    assert info_after_second.hits == 1

    # A changed field produces a new key and is immediately searchable; the old
    # value no longer matches the updated record.
    account["email"] = "renamed@example.com"
    assert accounts_api._account_matches_keyword(account, "renamed@example.com") is True
    assert accounts_api._account_matches_keyword(account, "alpha@example.com") is False


def test_keyword_haystack_falls_back_for_unhashable_field_values() -> None:
    account = _account(proxy={"url": "http://nested-proxy:8080"})
    assert accounts_api._account_matches_keyword(account, "nested-proxy") is True


def test_credential_status_cache_matches_projection_and_hits() -> None:
    accounts_api._cached_credential_status.cache_clear()
    valid = _account(access_token=_jwt(48 * 3600))
    expiring = _account(access_token=_jwt(3600))
    invalid = _account(access_token=_jwt(-3600))
    missing_rt = _account(access_token=_jwt(-3600), refresh_token="")
    invalid_rt = _account(
        access_token=_jwt(-3600),
        refresh_token="rt-invalid",
        refresh_token_invalid_at=123456,
    )

    for record in (valid, expiring, invalid, missing_rt, invalid_rt):
        projection = accounts_api._account_credential_projection(record)
        assert accounts_api._credential_status_snapshot(record) == (
            projection.status,
            projection.refresh_status,
            projection.access.status,
        )
        assert accounts_api._account_credential_bucket(record) == (
            projection.status,
            projection.refresh_status,
        )

    assert accounts_api._credential_matches_filter(valid, "usable") is True
    assert accounts_api._credential_matches_filter(valid, "at_expiring") is False
    assert accounts_api._credential_matches_filter(expiring, "at_expiring") is True
    assert accounts_api._credential_matches_filter(expiring, "usable") is True
    # Expired access token with a valid refresh token is recoverable, not dead.
    assert accounts_api._credential_matches_filter(invalid, "recoverable") is True
    assert accounts_api._credential_matches_filter(missing_rt, "rt_missing") is True
    assert accounts_api._credential_matches_filter(missing_rt, "unavailable") is True
    assert accounts_api._credential_matches_filter(invalid_rt, "rt_invalid") is True
    assert accounts_api._credential_matches_filter(invalid_rt, "unavailable") is True
    assert accounts_api._credential_matches_filter(invalid, "rt_invalid") is False
    assert accounts_api._credential_matches_filter(valid, "all") is True
    assert accounts_api._credential_matches_filter(valid, "unknown-bucket") is True

    info = accounts_api._cached_credential_status.cache_info()
    assert info.hits >= 1


def test_credential_status_depends_on_minute_bucket_for_expiry_transition() -> None:
    # 24h skew: expiring when exp is <= 24h away.  A token expiring in 24h+30s
    # is still "valid" now and becomes "expiring" five minutes later.
    base_bucket = int(time.time()) // 60
    token = _jwt(24 * 3600 + 30)
    now_status = accounts_api._cached_credential_status(token, "rt", False, False, base_bucket)
    later_status = accounts_api._cached_credential_status(
        token, "rt", False, False, base_bucket + 5
    )
    assert now_status[2] == "valid"
    assert later_status[2] == "expiring"


def test_credential_status_invalid_flag_wins_over_future_expiry() -> None:
    record = _account(
        access_token=_jwt(48 * 3600),
        last_remote_check_result="invalid",
        refresh_token_invalid_at=123456,
    )
    availability, refresh_status, access_status = accounts_api._credential_status_snapshot(
        record
    )
    assert access_status == "invalid"
    assert refresh_status == "invalid"
    assert availability == "unavailable"
