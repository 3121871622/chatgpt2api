from __future__ import annotations

import base64
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from services import upstream_diagnostics
from services.account_service import AccountService
from services.storage.database_storage import DatabaseStorageBackend


def _jwt(expires_in: int, nonce: str = "") -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
    claims = {"exp": int(datetime.now(tz=timezone.utc).timestamp()) + expires_in}
    if nonce:
        claims["jti"] = nonce
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"{header}.{payload}.signature"


@pytest.fixture()
def db_url(tmp_path: Path) -> str:
    return f"sqlite:///{(tmp_path / 'text.db').as_posix()}"


def test_mark_text_used_persists_single_row(db_url: str) -> None:
    token = _jwt(3600)
    service = AccountService(DatabaseStorageBackend(db_url))
    service.add_accounts([token], return_items=False)

    service.mark_text_used(token)

    # A fresh instance must see the persisted last_used_at.
    reopened = AccountService(DatabaseStorageBackend(db_url))
    account = reopened.get_account(token) or {}
    assert account.get("last_used_at"), account


def test_mark_text_used_keeps_other_accounts(db_url: str) -> None:
    tokens = [_jwt(3600, nonce=f"n{index}") for index in range(3)]
    service = AccountService(DatabaseStorageBackend(db_url))
    service.add_accounts(tokens, return_items=False)

    service.mark_text_used(tokens[1])

    reopened = AccountService(DatabaseStorageBackend(db_url))
    assert reopened.account_count() == 3
    used = [bool((reopened.get_account(token) or {}).get("last_used_at")) for token in tokens]
    assert used == [False, True, False]


def test_upstream_diagnose_reports_structure(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_resolve(host: str) -> dict[str, object]:
        return {
            "host": host,
            "ok": True,
            "addresses": ["104.18.32.47"],
            "ipv4": ["104.18.32.47"],
            "ipv6": [],
            "duration_ms": 0.1,
        }

    def fake_tcp_tls(host: str, timeout: float = 8.0) -> dict[str, object]:
        return {
            "host": host,
            "ok": True,
            "tcp_ms": 0.1,
            "tls_ms": 0.2,
            "tls_version": "TLSv1.3",
        }

    # The diagnosis is a network probe in production; keep the test offline and
    # deterministic while preserving the report shape produced by diagnose().
    monkeypatch.setattr(upstream_diagnostics, "_resolve", fake_resolve)
    monkeypatch.setattr(upstream_diagnostics, "_tcp_tls", fake_tcp_tls)

    report = upstream_diagnostics.diagnose()
    assert "checks" in report and "advice" in report
    assert isinstance(report["checks"]["dns"], list)
    assert isinstance(report["checks"]["direct"], list)
    assert report["advice"]
    expected_hosts = set(upstream_diagnostics.HOSTS)
    assert {item["host"] for item in report["checks"]["dns"]} == expected_hosts
    assert {item["host"] for item in report["checks"]["direct"]} == expected_hosts
