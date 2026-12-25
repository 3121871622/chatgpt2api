"""1.9.66: prune stale gateway accounts after a complete snapshot sync.

The gateway pool used to keep accounts from older pool generations forever
(41k tracked vs 8.4k locally), so leases could hand out revoked credentials and
open auth-bypass windows.  Python now calls ``retain_accounts`` only after an
error-free upsert pass, with a cutoff just before the sync started; the gateway
deletes rows older than that cutoff.  These tests pin the client contract and
the sync/retain orchestration (including the safety conditions).
"""

from __future__ import annotations

import time

import pytest

import services.account_service as account_module
import services.gateway_client as gw
from services.account_service import AccountService


def _enable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GATEWAY_TOKEN", "test-token-1234567890")
    monkeypatch.setenv("GATEWAY_URL", "http://127.0.0.1:8081")
    gw._cfg._refresh()


def test_retain_accounts_formats_epoch_and_posts(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable(monkeypatch)
    calls: list[tuple[str, dict, float]] = []

    def fake_post(path: str, payload: dict, *, timeout: float = 2.0):
        calls.append((path, payload, timeout))
        return {"ok": True, "removed": 3, "scheduler_removed": 3}

    monkeypatch.setattr(gw, "_post", fake_post)
    result = gw.retain_accounts(1797377820.0, request_timeout=7.0)
    assert result == {"ok": True, "removed": 3, "scheduler_removed": 3}
    assert len(calls) == 1
    path, payload, timeout = calls[0]
    assert path == "/v1/accounts/retain"
    assert payload == {"updated_before": "2026-12-15T23:37:00Z"}
    assert timeout == 7.0


def test_retain_accounts_accepts_string_and_rejects_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable(monkeypatch)
    calls: list[dict] = []
    monkeypatch.setattr(
        gw,
        "_post",
        lambda path, payload, **kw: calls.append(payload) or {"ok": True},
    )
    assert gw.retain_accounts("2026-12-16T00:00:00Z") == {"ok": True}
    assert calls == [{"updated_before": "2026-12-16T00:00:00Z"}]
    calls.clear()
    assert gw.retain_accounts("") is None
    assert gw.retain_accounts("   ") is None
    assert calls == []


def test_retain_accounts_disabled_or_failed_returns_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GATEWAY_TOKEN", "")
    gw._cfg._refresh()
    assert gw.retain_accounts(1797377820.0) is None

    _enable(monkeypatch)
    monkeypatch.setattr(gw, "_post", lambda *a, **kw: None)
    assert gw.retain_accounts(1797377820.0) is None
    monkeypatch.setattr(gw, "_post", lambda *a, **kw: ["not", "a", "dict"])
    assert gw.retain_accounts(1797377820.0) is None


def _install_gateway(
    monkeypatch: pytest.MonkeyPatch,
    *,
    sync_result: tuple[int, int],
    retain_result: object = {"ok": True, "removed": 5},
) -> dict[str, list]:
    captured: dict[str, list] = {"sync": [], "retain": []}

    def fake_sync(accounts: list[dict], **kwargs):
        captured["sync"].append((len(accounts), kwargs))
        return sync_result

    def fake_retain(updated_before: float, **kwargs):
        captured["retain"].append((updated_before, kwargs))
        return retain_result

    monkeypatch.setattr(account_module._gw, "sync_accounts", fake_sync)
    monkeypatch.setattr(account_module._gw, "retain_accounts", fake_retain)
    return captured


def test_push_gateway_accounts_retains_after_clean_sync(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = _install_gateway(monkeypatch, sync_result=(3, 0))
    before = time.time()
    AccountService._push_gateway_accounts(None, [{"access_token": "t1"}])  # type: ignore[arg-type]
    after = time.time()
    assert captured["sync"] == [(1, {"request_timeout": 10.0})]
    assert len(captured["retain"]) == 1
    updated_before, kwargs = captured["retain"][0]
    assert kwargs == {"request_timeout": 10.0}
    # Cutoff = sync start - 60s (tolerance for test scheduling).
    assert before - 61 <= updated_before <= after - 59


def test_push_gateway_accounts_skips_retain_on_sync_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = _install_gateway(monkeypatch, sync_result=(2, 1))
    AccountService._push_gateway_accounts(None, [{"access_token": "t1"}])  # type: ignore[arg-type]
    assert len(captured["sync"]) == 1
    assert captured["retain"] == []


def test_push_gateway_accounts_skips_retain_when_nothing_sent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = _install_gateway(monkeypatch, sync_result=(0, 0))
    AccountService._push_gateway_accounts(None, [{"access_token": "t1"}])  # type: ignore[arg-type]
    assert captured["retain"] == []


def test_push_gateway_accounts_tolerates_missing_or_failed_retain(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = _install_gateway(monkeypatch, sync_result=(1, 0))
    monkeypatch.setattr(account_module._gw, "retain_accounts", None)
    AccountService._push_gateway_accounts(None, [{"access_token": "t1"}])  # type: ignore[arg-type]
    assert captured["sync"]

    captured = _install_gateway(monkeypatch, sync_result=(1, 0), retain_result=None)
    AccountService._push_gateway_accounts(None, [{"access_token": "t1"}])  # type: ignore[arg-type]
    assert len(captured["retain"]) == 1

    def boom(*args, **kwargs):
        raise RuntimeError("retain boom")

    monkeypatch.setattr(account_module._gw, "sync_accounts", lambda accounts, **kw: (1, 0))
    monkeypatch.setattr(account_module._gw, "retain_accounts", boom)
    # Failure is non-fatal: the gateway path is optional.
    AccountService._push_gateway_accounts(None, [{"access_token": "t1"}])  # type: ignore[arg-type]
