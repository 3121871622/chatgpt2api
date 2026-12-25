"""Tests for services/gateway_client.py — no real network required."""
from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest
import requests

import services.gateway_client as gw


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _mock_post(path: str, payload: dict, **kwargs):
    """Simulate gateway responses based on the path."""
    if "upsert" in path:
        return {"changed": True}
    if "remove" in path:
        return {"removed": bool(payload.get("token"))}
    if "acquire" in path:
        excl = set(payload.get("excluded") or [])
        if "tok-a" not in excl:
            return {"ok": True, "token": "tok-a"}
        return {"ok": False, "token": ""}
    if "release" in path:
        return {"ok": True}
    return {}


def _patched(monkeypatch):
    monkeypatch.setenv("GATEWAY_TOKEN", "test-token-1234567890")
    monkeypatch.setenv("GATEWAY_URL", "http://127.0.0.1:8081")
    gw._cfg._refresh()
    monkeypatch.setattr(gw, "_post", _mock_post)
    return gw


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_disabled_when_no_token(monkeypatch):
    monkeypatch.setenv("GATEWAY_TOKEN", "")
    gw._cfg._refresh()
    assert not gw.is_enabled()
    assert gw.acquire() is None
    assert gw.upsert_account("tok") is None
    assert gw.remove_account("tok") is None


def test_upsert_returns_changed(monkeypatch):
    _patched(monkeypatch)
    result = gw.upsert_account("tok-x", plan="free", source="web", ready=True)
    assert result is True


def test_remove_returns_bool(monkeypatch):
    _patched(monkeypatch)
    assert gw.remove_account("tok-y") is True


def test_acquire_returns_token(monkeypatch):
    _patched(monkeypatch)
    tok = gw.acquire(plans=["free"], limit=1)
    assert tok == "tok-a"


def test_acquire_excluded_returns_empty(monkeypatch):
    _patched(monkeypatch)
    tok = gw.acquire(excluded=["tok-a"], limit=1)
    assert tok == ""


def test_release_best_effort(monkeypatch):
    _patched(monkeypatch)
    assert gw.release("tok-a") is True
    # Empty token: immediate False, no network call
    assert gw.release("") is False


def test_sync_accounts_counts(monkeypatch):
    _patched(monkeypatch)
    accounts = [
        {"access_token": f"t{i}", "type": "free", "source_type": "web",
         "status": "正常", "quota": 5, "image_quota_unknown": False}
        for i in range(5)
    ]
    sent, errors = gw.sync_accounts(accounts, request_timeout=1.0)
    assert sent == 5
    assert errors == 0


def test_sync_skips_empty_tokens(monkeypatch):
    _patched(monkeypatch)
    accounts = [
        {"access_token": "", "type": "free", "source_type": "web",
         "status": "正常", "quota": 5, "image_quota_unknown": False},
        {"access_token": "valid-tok", "type": "free", "source_type": "web",
         "status": "正常", "quota": 5, "image_quota_unknown": False},
    ]
    sent, errors = gw.sync_accounts(accounts)
    assert sent == 1


def test_sync_disabled_returns_zero(monkeypatch):
    monkeypatch.setenv("GATEWAY_TOKEN", "")
    gw._cfg._refresh()
    sent, errors = gw.sync_accounts([{"access_token": "t1"}])
    assert sent == 0 and errors == 0


def test_post_failure_counts_as_error(monkeypatch):
    monkeypatch.setenv("GATEWAY_TOKEN", "test-token-1234567890")
    gw._cfg._refresh()
    monkeypatch.setattr(gw, "_post", lambda *a, **kw: None)
    accounts = [{"access_token": "t1", "type": "free", "source_type": "web",
                 "status": "正常", "quota": 5, "image_quota_unknown": False}]
    sent, errors = gw.sync_accounts(accounts)
    assert sent == 0 and errors == 1


def test_stats_returns_lease_observability_with_bearer(monkeypatch):
    """1.9.58 lease fields pass through /v1/stats with Bearer auth."""
    monkeypatch.setenv("GATEWAY_TOKEN", "test-token-1234567890")
    monkeypatch.setenv("GATEWAY_URL", "http://127.0.0.1:8081")
    gw._cfg._refresh()
    payload = {
        "index": {
            "tracked": 2,
            "ready": 1,
            "buckets": 1,
            "inflight": 1,
            "saturated": 0,
            "acquires": 3,
            "scanned": 4,
            "leases": 1,
            "expired": 2,
            "oldest_lease_secs": 12.5,
            "lease_ttl_secs": 900.0,
            "by_bucket": [
                {
                    "plan": "free",
                    "source": "web",
                    "ready": 1,
                    "inflight": 1,
                    "leases": 1,
                }
            ],
        },
        "db": {"normal": 2},
    }
    calls: list[dict[str, object]] = []

    class _Response:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, object]:
            return payload

    class _Session:
        def get(self, url, *, headers=None, timeout=None):  # noqa: ANN001
            calls.append({"url": url, "headers": headers, "timeout": timeout})
            return _Response()

    session = _Session()
    monkeypatch.setattr(gw, "_get_session", lambda: session)

    result = gw.stats()

    assert result == payload
    assert len(calls) == 1
    assert calls[0]["url"] == "http://127.0.0.1:8081/v1/stats"
    assert calls[0]["headers"] == {"Authorization": "Bearer test-token-1234567890"}
    assert calls[0]["timeout"] == 2.0


def test_ops_summary_success_with_bearer_and_short_timeout(monkeypatch):
    """1.9.60 ops summary uses Bearer auth and a short default timeout."""
    monkeypatch.setenv("GATEWAY_TOKEN", "test-token-1234567890")
    monkeypatch.setenv("GATEWAY_URL", "http://127.0.0.1:8081")
    gw._cfg._refresh()
    payload = {
        "ok": True,
        "uptime_secs": 1234.5,
        "db": {"limited": 46, "normal": 41552},
        "index": {
            "tracked": 2,
            "ready": 2,
            "buckets": 2,
            "inflight": 0,
            "saturated": 0,
            "acquires": 0,
            "scanned": 0,
            "leases": 0,
            "expired": 0,
            "oldest_lease_secs": 0,
            "lease_ttl_secs": 900.0,
            "by_bucket": [],
        },
        "imagebed": {
            "watch": {
                "enabled": True,
                "interval_secs": 60,
                "target": {
                    "base_url": "http://171.80.2.230",
                    "api_path": "/GPT/api.php",
                },
                "last_probe_at": "2026-12-16T04:14:48Z",
                "last_probe_ok": True,
                "last_ok_at": "2026-12-16T04:14:48Z",
                "consecutive_failures": 0,
                "last_error": "",
                "elapsed_ms": 12,
            },
            "last_cleanup": {
                "at": "2026-12-16T04:00:00Z",
                "removed": 26,
                "freed_mb": 31.1,
                "ok": True,
                "error": "",
                "elapsed_ms": 123,
            },
            "last_usage_at": "2026-12-16T04:10:00Z",
        },
    }
    calls: list[dict[str, object]] = []

    class _Response:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, object]:
            return payload

    class _Session:
        def get(self, url, *, headers=None, timeout=None):  # noqa: ANN001
            calls.append({"url": url, "headers": headers, "timeout": timeout})
            return _Response()

    monkeypatch.setattr(gw, "_get_session", lambda: _Session())

    assert gw.ops_summary() == payload
    assert len(calls) == 1
    assert calls[0]["url"] == "http://127.0.0.1:8081/v1/ops/summary"
    assert calls[0]["headers"] == {"Authorization": "Bearer test-token-1234567890"}
    assert calls[0]["timeout"] == 0.5

    calls.clear()
    assert gw.ops_summary(timeout=0.8) == payload
    assert calls[0]["timeout"] == 0.8


@pytest.mark.parametrize(
    "failure",
    ["timeout", "http_error", "bad_json", "non_dict"],
)
def test_ops_summary_failures_return_none(monkeypatch, failure):
    """Timeout, non-2xx, bad JSON and non-object payloads all degrade to None."""
    monkeypatch.setenv("GATEWAY_TOKEN", "test-token-1234567890")
    monkeypatch.setenv("GATEWAY_URL", "http://127.0.0.1:8081")
    gw._cfg._refresh()

    class _Response:
        def raise_for_status(self) -> None:
            if failure == "http_error":
                raise requests.HTTPError("500 server error")

        def json(self):
            if failure == "bad_json":
                raise ValueError("invalid json")
            if failure == "non_dict":
                return ["not", "a", "dict"]
            return {"ok": True}

    class _Session:
        def get(self, url, *, headers=None, timeout=None):  # noqa: ANN001
            if failure == "timeout":
                raise requests.Timeout("timed out")
            return _Response()

    monkeypatch.setattr(gw, "_get_session", lambda: _Session())

    assert gw.ops_summary() is None


def test_ops_summary_disabled_or_missing_token_returns_none_without_request(monkeypatch):
    for token in ("", "   "):
        monkeypatch.setenv("GATEWAY_TOKEN", token)
        monkeypatch.setenv("GATEWAY_URL", "http://127.0.0.1:8081")
        gw._cfg._refresh()

        class _Session:
            def get(self, *args, **kwargs):  # noqa: ANN002, ANN003
                raise AssertionError("ops_summary must not hit the network when disabled")

        monkeypatch.setattr(gw, "_get_session", lambda: _Session())

        assert gw.ops_summary() is None


# ---------------------------------------------------------------------------
# Batched full-sync (1.9.77)
# ---------------------------------------------------------------------------

def _sync_accounts(count: int) -> list[dict]:
    return [
        {
            "access_token": f"batch-tok-{i}",
            "type": "free",
            "source_type": "web",
            "status": "正常",
            "quota": 5,
            "image_quota_unknown": False,
        }
        for i in range(count)
    ]


def test_sync_accounts_uses_one_batched_upsert_request(monkeypatch):
    _patched(monkeypatch)
    calls: list[tuple[str, dict]] = []

    def recording(path: str, payload: dict, **kwargs):
        calls.append((path, payload))
        return {"ok": True, "upserted": len(payload.get("accounts") or [])}

    monkeypatch.setattr(gw, "_post", recording)
    sent, errors = gw.sync_accounts(_sync_accounts(5), request_timeout=1.0)
    assert (sent, errors) == (5, 0)
    assert len(calls) == 1
    path, payload = calls[0]
    assert path == "/v1/accounts/upsert-batch"
    assert [item["token"] for item in payload["accounts"]] == [f"batch-tok-{i}" for i in range(5)]
    assert payload["accounts"][0]["status"] == "normal"
    assert payload["accounts"][0]["ready"] is True


def test_sync_accounts_chunks_batches_by_batch_size(monkeypatch):
    _patched(monkeypatch)
    sizes: list[int] = []

    def recording(path: str, payload: dict, **kwargs):
        if path == "/v1/accounts/upsert-batch":
            sizes.append(len(payload.get("accounts") or []))
            return {"ok": True}
        return {"changed": True}

    monkeypatch.setattr(gw, "_post", recording)
    sent, errors = gw.sync_accounts(_sync_accounts(5), batch_size=2, request_timeout=1.0)
    assert (sent, errors) == (5, 0)
    assert sizes == [2, 2, 1]


def test_sync_accounts_falls_back_to_single_upserts_when_batch_rejected(monkeypatch):
    _patched(monkeypatch)
    paths: list[str] = []

    def recording(path: str, payload: dict, **kwargs):
        paths.append(path)
        if path == "/v1/accounts/upsert-batch":
            return None  # older gateway / 404 / 500 / timeout
        return {"changed": True}

    monkeypatch.setattr(gw, "_post", recording)
    sent, errors = gw.sync_accounts(_sync_accounts(3), request_timeout=1.0)
    assert (sent, errors) == (3, 0)
    assert paths[0] == "/v1/accounts/upsert-batch"
    assert paths[1:] == ["/v1/accounts/upsert"] * 3


def test_sync_accounts_batch_fallback_counts_errors(monkeypatch):
    monkeypatch.setenv("GATEWAY_TOKEN", "test-token-1234567890")
    gw._cfg._refresh()
    monkeypatch.setattr(gw, "_post", lambda *a, **kw: None)
    sent, errors = gw.sync_accounts(_sync_accounts(2), request_timeout=1.0)
    assert (sent, errors) == (0, 2)
