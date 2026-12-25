from __future__ import annotations

import base64
import json
from datetime import datetime, timedelta, timezone

from api.accounts import _account_credential_bucket, _credential_matches_filter


def _jwt(expires_in_seconds: int | None) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
    claims: dict[str, object] = {}
    if expires_in_seconds is not None:
        claims["exp"] = int(datetime.now(tz=timezone.utc).timestamp()) + expires_in_seconds
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"{header}.{payload}.signature"


def _account(*, at_expires_in: int | None, rt: str = "rt", rt_invalid: bool = False) -> dict:
    return {
        "access_token": _jwt(at_expires_in),
        "refresh_token": rt,
        "refresh_token_invalid_at": "2026-10-24T00:00:00Z" if rt_invalid else None,
    }


def test_buckets_cover_the_three_states() -> None:
    usable = _account(at_expires_in=3600)
    recoverable = _account(at_expires_in=-3600)
    unavailable = _account(at_expires_in=-3600, rt_invalid=True)

    assert _account_credential_bucket(usable)[0] == "usable"
    assert _account_credential_bucket(recoverable)[0] == "recoverable"
    assert _account_credential_bucket(unavailable)[0] == "unavailable"


def test_rt_invalid_keeps_access_usable() -> None:
    """RT 失效不影响未过期的 AT：这类账号仍然可用。"""
    account = _account(at_expires_in=3600, rt_invalid=True)
    availability, refresh_status = _account_credential_bucket(account)
    assert availability == "usable"
    assert refresh_status == "invalid"
    assert _credential_matches_filter(account, "usable")
    assert _credential_matches_filter(account, "rt_invalid")
    assert _credential_matches_filter(account, "at_valid_rt_invalid")
    assert not _credential_matches_filter(account, "unavailable")


def test_rt_missing_keeps_access_usable() -> None:
    account = _account(at_expires_in=3600, rt="")
    assert _account_credential_bucket(account) == ("usable", "missing")
    assert _credential_matches_filter(account, "rt_missing")


def test_filters_are_inclusive_by_default() -> None:
    account = _account(at_expires_in=3600)
    assert _credential_matches_filter(account, "all")
    assert _credential_matches_filter(account, "")
