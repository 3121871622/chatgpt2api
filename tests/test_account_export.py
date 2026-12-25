"""1.9.54: account export paths (TXT token-only, ZIP structure, fields option)."""

from __future__ import annotations

import base64
import io
import json
import re
import time
import zipfile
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


def _jwt(subject: str, expires_in: int = 3600) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
    now = int(time.time())
    claims = {"sub": subject, "iat": now, "exp": now + expires_in}
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"{header}.{payload}.signature"


class _RecordingAudit:
    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []

    def record(
        self,
        action: str,
        *,
        target: str = "",
        detail: dict[str, Any] | None = None,
        actor: str = "admin",
    ) -> None:
        self.entries.append(
            {
                "action": action,
                "target": target,
                "detail": dict(detail or {}),
                "actor": actor,
            }
        )


@pytest.fixture()
def export_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[TestClient, AccountService, _RecordingAudit, list[str], list[str]]:
    service = AccountService(
        DatabaseStorageBackend(f"sqlite:///{(tmp_path / 'export.db').as_posix()}"),
    )
    tokens = [_jwt("export-a"), _jwt("export-b")]
    service.add_account_items(
        [
            {
                "access_token": tokens[0],
                "refresh_token": "rt-export-a",
                "email": "export-a@example.com",
                "status": "正常",
            },
            {
                "access_token": tokens[1],
                "refresh_token": "rt-export-b",
                "email": "export-b@example.com",
                "status": "正常",
            },
        ],
        return_items=False,
    )
    ids = [account["management_id"] for account in service.iter_account_records()]
    audit = _RecordingAudit()
    monkeypatch.setattr(accounts_api, "account_service", service)
    monkeypatch.setattr(accounts_api, "audit_service", audit)
    app = FastAPI()
    app.include_router(accounts_api.create_router())
    with TestClient(app) as client:
        yield client, service, audit, tokens, ids


def test_txt_export_uses_token_only_path(
    export_env: tuple[TestClient, AccountService, _RecordingAudit, list[str], list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, service, audit, tokens, ids = export_env
    build_items_calls: list[bool] = []
    token_calls: list[list[str]] = []
    original_build_tokens = service.build_export_tokens

    def forbidden_build_items(access_tokens, *, full=False):
        build_items_calls.append(full)
        raise AssertionError("TXT export must not build full export items")

    def counting_build_tokens(access_tokens=None):
        token_calls.append(list(access_tokens or []))
        return original_build_tokens(access_tokens)

    monkeypatch.setattr(service, "build_export_items", forbidden_build_items)
    monkeypatch.setattr(service, "build_export_tokens", counting_build_tokens)

    response = client.post(
        "/api/accounts/export",
        headers=HEADERS,
        json={"account_ids": ids, "format": "txt"},
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/plain")
    assert response.text == "\n".join(tokens) + "\n"
    assert response.headers["x-export-requested"] == "2"
    assert response.headers["x-exported"] == "2"
    assert response.headers["x-skipped"] == "0"
    assert re.fullmatch(
        r'attachment; filename="codex-access-tokens-\d{8}-\d{6}\.txt"',
        response.headers["content-disposition"],
    )
    assert build_items_calls == []
    assert token_calls == [[tokens[0], tokens[1]]]

    entry = audit.entries[-1]
    assert entry["action"] == "account.export"
    assert entry["target"] == "2 个账号"
    assert "admin" in entry["actor"]
    assert entry["detail"]["format"] == "txt"
    assert entry["detail"]["fields"] == "token"
    assert entry["detail"]["exported"] == 2
    serialized = json.dumps(entry, ensure_ascii=False)
    for token in tokens:
        assert token not in serialized


def test_zip_export_contains_json_members_and_default_compact_fields(
    export_env: tuple[TestClient, AccountService, _RecordingAudit, list[str], list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, service, audit, tokens, ids = export_env
    build_calls: list[bool] = []
    original_build_items = service.build_export_items

    def counting_build_items(access_tokens, *, full=False):
        build_calls.append(bool(full))
        return original_build_items(access_tokens, full=full)

    monkeypatch.setattr(service, "build_export_items", counting_build_items)

    response = client.post(
        "/api/accounts/export",
        headers=HEADERS,
        json={"account_ids": ids, "format": "zip"},
    )
    assert response.status_code == 200, response.text
    assert response.content[:2] == b"PK"
    assert response.headers["content-type"] == "application/zip"
    assert re.fullmatch(
        r'attachment; filename="codex-accounts-\d{8}-\d{6}\.zip"',
        response.headers["content-disposition"],
    )
    assert response.headers["x-exported"] == "2"
    assert build_calls == [False]

    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert sorted(archive.namelist()) == [
        "export-a-example.com.json",
        "export-b-example.com.json",
    ]
    exported = [
        json.loads(archive.read(name).decode("utf-8"))
        for name in sorted(archive.namelist())
    ]
    assert sorted(item["access_token"] for item in exported) == sorted(tokens)
    for item in exported:
        assert item["refresh_token"].startswith("rt-export-")
        assert item["type"] == "codex"
        assert item["expired"] and item["last_refresh"]
        # Compact rows keep the compatibility shape (no management_id).
        assert "management_id" not in item

    audit_entry = audit.entries[-1]
    assert audit_entry["action"] == "account.export"
    assert audit_entry["detail"]["format"] == "zip"
    assert audit_entry["detail"]["fields"] == "compact"
    assert audit_entry["detail"]["exported"] == 2

    # Explicit fields=full opts into the legacy full account rows for ZIP.
    full_response = client.post(
        "/api/accounts/export",
        headers=HEADERS,
        json={"account_ids": ids, "format": "zip", "fields": "full"},
    )
    assert full_response.status_code == 200, full_response.text
    assert build_calls == [False, True]
    full_archive = zipfile.ZipFile(io.BytesIO(full_response.content))
    full_items = [
        json.loads(full_archive.read(name).decode("utf-8"))
        for name in full_archive.namelist()
    ]
    assert all(item.get("management_id") for item in full_items)
    assert audit.entries[-1]["detail"]["fields"] == "full"


def test_json_export_defaults_full_and_supports_compact_fields(
    export_env: tuple[TestClient, AccountService, _RecordingAudit, list[str], list[str]],
) -> None:
    client, _service, audit, tokens, ids = export_env
    full_response = client.post(
        "/api/accounts/export",
        headers=HEADERS,
        json={"account_ids": [ids[0]], "format": "json"},
    )
    assert full_response.status_code == 200, full_response.text
    assert full_response.headers["content-type"].startswith("application/json")
    assert re.fullmatch(
        r'attachment; filename="codex-accounts-\d{8}-\d{6}\.json"',
        full_response.headers["content-disposition"],
    )
    full_item = full_response.json()
    assert isinstance(full_item, dict)
    assert full_item["access_token"] == tokens[0]
    assert full_item["management_id"] == ids[0]
    assert full_item["email"] == "export-a@example.com"
    assert audit.entries[-1]["detail"]["fields"] == "full"

    compact_response = client.post(
        "/api/accounts/export",
        headers=HEADERS,
        json={"account_ids": [ids[0]], "format": "json", "fields": "compact"},
    )
    assert compact_response.status_code == 200, compact_response.text
    compact_item = compact_response.json()
    assert compact_item["access_token"] == tokens[0]
    assert compact_item["email"] == "export-a@example.com"
    assert "management_id" not in compact_item
    assert audit.entries[-1]["detail"]["fields"] == "compact"
