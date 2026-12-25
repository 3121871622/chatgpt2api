"""1.9.62: LRU caches for account row sub-projections.

``account_row`` builds credential presentation, proxy and memory blocks for
every row of a page; those projections are pure functions of account fields
(plus a minute bucket for token expiry).  These tests pin semantics and that
changed fields bypass the cache while rows remain independent copies.
"""

from __future__ import annotations

import base64
import json
import time
from typing import Any

import services.account_view as view
from services.proxy_management_service import project_proxy_assignment


def _jwt(expires_in_seconds: int) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
    claims = {"exp": int(time.time()) + expires_in_seconds, "iat": int(time.time()) - 60}
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"{header}.{payload}.signature"


def _account(**overrides: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "access_token": _jwt(48 * 3600),
        "refresh_token": "rt-alpha",
        "management_id": "acct_alpha0000000000000001",
        "email": "alpha@example.com",
        "user_id": "user-alpha",
        "type": "plus",
        "source_type": "codex",
        "status": "正常",
        "proxy": "",
        "proxy_group_id": "",
        "group_id": "",
        "memory_state": "",
        "memory_disable_result": "",
        "memory_settings": None,
        "last_remote_check_result": "",
        "refresh_token_invalid_at": None,
    }
    record.update(overrides)
    return record


def test_credential_lifecycle_cache_hits_and_tracks_changes() -> None:
    view._credential_lifecycle_cached.cache_clear()
    account = _account()
    first = view._credential_lifecycle(account)
    second = view._credential_lifecycle(dict(account))
    assert first == second
    assert first["access_token_status"] == "valid"
    assert first["credential_availability"] == "usable"
    assert view._credential_lifecycle_cached.cache_info().hits >= 1

    # Token rotation produces a new cache key and a new projection.
    rotated = _account(access_token=_jwt(3600))
    changed = view._credential_lifecycle(rotated)
    assert changed["access_token_status"] == "expiring"
    assert changed["access_token_expires_at"] != first["access_token_expires_at"]


def test_credential_lifecycle_redacts_refresh_error_and_handles_unhashable_fields() -> None:
    account = _account(
        last_token_refresh_error="failed with token " + _account()["access_token"],
    )
    lifecycle = view._credential_lifecycle(account)
    assert lifecycle["last_token_refresh_error"]
    assert account["access_token"] not in lifecycle["last_token_refresh_error"]

    # Unhashable proxy payloads fall back to the direct path instead of raising.
    odd = _account(proxy={"url": "http://proxy:8080"})
    assert view._credential_lifecycle(odd)["credential_availability"] == "usable"


def test_proxy_projection_matches_direct_call_and_tracks_changes() -> None:
    view._proxy_cached.cache_clear()
    account = _account(proxy="http://user:pass@proxy.example.com:8080")
    projection = project_proxy_assignment(account["proxy"], legacy_group_id="")
    mode = "custom" if projection.mode == "profile" else projection.mode
    safe_reference = "custom" if projection.mode == "custom" else projection.reference
    expected = (safe_reference, mode, projection.group_id, projection.label)
    assert view._proxy(account) == expected
    assert view._proxy(dict(account)) == expected
    assert view._proxy_cached.cache_info().hits >= 1

    changed = _account(proxy="")
    assert view._proxy(changed) != expected


def test_memory_projection_states_and_cache_refresh() -> None:
    view._memory_projection_cached.cache_clear()
    enabled = _account(memory_state="enabled")
    assert view._memory_projection(enabled)["memory_state"] == "enabled"
    assert view._memory_projection(enabled)["memory_label"] == "记忆开"

    cleared = _account(memory_state="cleared")
    assert view._memory_projection(cleared)["memory_state"] == "cleared"

    disabled = _account(memory_state="disabled")
    assert view._memory_projection(disabled)["memory_label"] == "记忆关"

    failed = _account(memory_state="failed")
    assert view._memory_projection(failed)["memory_state"] == "failed"

    # Flags-only disable: m3m explicitly false and no other memory mode.
    flags_off = _account(memory_settings={"m3m": False, "sunshine": False, "moonshine": False})
    assert view._memory_projection(flags_off)["memory_state"] == "disabled"
    flags_on = _account(memory_settings={"m3m": True, "sunshine": False, "moonshine": False})
    assert view._memory_projection(flags_on)["memory_state"] == "enabled"
    unknown = _account()
    assert view._memory_projection(unknown)["memory_state"] == "unknown"
    assert view._memory_projection_cached.cache_info().hits >= 1


def test_memory_projection_unhashable_flag_value_falls_back() -> None:
    odd = _account(memory_settings={"m3m": False, "sunshine": {"nested": True}})
    projection = view._memory_projection(odd)
    assert projection["memory_state"] in {"disabled", "enabled", "unknown", "cleared", "failed"}


def test_account_row_returns_independent_copy() -> None:
    account = _account(memory_state="enabled")
    row = view.account_row(account, available=True, unlimited_quota=False, group_name="g")
    row["memory_state"] = "mutated"
    row["access_token_status"] = "mutated"
    fresh = view.account_row(account, available=True, unlimited_quota=False, group_name="g")
    assert fresh["memory_state"] == "enabled"
    assert fresh["access_token_status"] == "valid"
    assert fresh["group_name"] == "g"
