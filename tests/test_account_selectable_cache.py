"""1.9.65: account selection/index helpers share the cached credential projection.

``_is_account_selectable`` runs for every account on dashboard stats, quota
counts and per-row availability checks; ``classify_account_for_index`` runs on
every index rebuild.  Both now use the minute-bucketed shared cache.  These
tests pin the classification semantics and that repeated calls hit the cache
while token rotation is picked up.
"""

from __future__ import annotations

import base64
import json
import time
from typing import Any

from services.account_credentials import project_upstream_credential_availability_cached
from services.account_service import AccountService, classify_account_for_index


def _jwt(expires_in_seconds: int) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
    claims = {"exp": int(time.time()) + expires_in_seconds, "iat": int(time.time()) - 60}
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"{header}.{payload}.signature"


def _account(**overrides: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "access_token": _jwt(48 * 3600),
        "refresh_token": "rt-alpha",
        "status": "正常",
        "quota": 10,
        "image_quota_unknown": False,
        "last_remote_check_result": "",
        "refresh_token_invalid_at": None,
        "pending_auth_scope": "",
    }
    record.update(overrides)
    return record


def test_is_account_selectable_uses_cached_projection() -> None:
    project_upstream_credential_availability_cached.cache_clear()
    valid = _account()
    assert AccountService._is_account_selectable(valid, allow_limited=False) is True
    info_after_first = project_upstream_credential_availability_cached.cache_info()
    assert info_after_first.misses >= 1
    assert AccountService._is_account_selectable(dict(valid), allow_limited=False) is True
    assert project_upstream_credential_availability_cached.cache_info().hits >= 1

    # Expired access token + missing refresh token => unavailable => not selectable.
    dead = _account(access_token=_jwt(-3600), refresh_token="")
    assert AccountService._is_account_selectable(dead, allow_limited=False) is False

    # Expired access token with a valid refresh token is recoverable => selectable.
    recoverable = _account(access_token=_jwt(-3600))
    assert AccountService._is_account_selectable(recoverable, allow_limited=False) is True

    # Status gating and pending remote-check rules are unchanged.
    assert AccountService._is_account_selectable(_account(status="限流"), allow_limited=False) is False
    assert AccountService._is_account_selectable(_account(status="限流"), allow_limited=True) is True
    pending = _account(last_remote_check_result="pending")
    assert AccountService._is_account_selectable(pending, allow_limited=False) is False
    assert (
        AccountService._is_account_selectable(
            _account(last_remote_check_result="pending", pending_auth_scope="image"),
            allow_limited=False,
            allow_image_pending=True,
        )
        is True
    )

    # Rotating to a fresh token is reflected immediately (new cache key).
    rotated = _account(access_token=_jwt(3600))
    assert AccountService._is_account_selectable(rotated, allow_limited=False) is True


def test_classify_account_for_index_shares_cached_projection() -> None:
    project_upstream_credential_availability_cached.cache_clear()
    account = _account()
    first = classify_account_for_index(account)
    second = classify_account_for_index(dict(account))
    assert first == second
    assert project_upstream_credential_availability_cached.cache_info().hits >= 1

    dead = classify_account_for_index(_account(access_token=_jwt(-3600), refresh_token=""))
    assert dead != first
