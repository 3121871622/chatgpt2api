"""WS9: account governance confirmation, dead-account safety, and dedup audits.

The governance tests inject small read-only stubs, matching the existing
``tests/test_account_governance_service.py`` style. The AccountService audit
tests call the new read-only methods on a shell instance so no storage or
mutation is involved.
"""

from __future__ import annotations

import base64
import copy
import json
import time
from pathlib import Path

from services import account_governance_service as governance_module
from services.account_governance_service import (
    AccountGovernanceService,
    normalize_config,
)


# --------------------------------------------------------------------------- helpers


def _jwt(
    expires_in: int = 3600,
    *,
    email: str | None = None,
    subject: str | None = None,
) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
    now = int(time.time())
    payload_data: dict[str, object] = {"iat": now, "exp": now + expires_in}
    if email:
        payload_data["https://api.openai.com/profile"] = {"email": email}
    if subject:
        payload_data["https://api.openai.com/auth"] = {
            "chatgpt_account_id": subject,
        }
    payload = base64.urlsafe_b64encode(
        json.dumps(payload_data).encode()
    ).decode().rstrip("=")
    return f"{header}.{payload}.signature"


def _account(
    management_id: str,
    *,
    expires_in: int = 3600,
    refresh_token: str | None = "rt",
    email: str | None = None,
    user_id: str | None = None,
    status: str = "正常",
    created_at: str = "2026-10-24 00:00:00",
    source_type: str = "web",
    **extra: object,
) -> dict:
    access_token = _jwt(expires_in, email=email, subject=user_id)
    record: dict[str, object] = {
        "access_token": access_token,
        "management_id": management_id,
        "status": status,
        "created_at": created_at,
        "source_type": source_type,
    }
    if refresh_token is not None:
        record["refresh_token"] = refresh_token
    if email:
        record["email"] = email
    if user_id:
        record["user_id"] = user_id
    record.update(extra)
    return record


class _StubAccounts:
    def __init__(self, records: list[dict] | None = None, *, dead: int = 0, usable: int = 0):
        self._records: list[dict] = list(records or [])
        for _ in range(usable):
            self._records.append(_account(f"acct_usable_{_}", expires_in=3600))
        for index in range(dead):
            self._records.append(
                _account(
                    f"acct_dead_{index}",
                    expires_in=-3600,
                    refresh_token="rt",
                    refresh_token_invalid_at="2026-10-24T00:00:00Z",
                )
            )
        self.deleted: list[list[str]] = []
        self.updated: list[tuple[list[str], dict]] = []

    def iter_account_records(self):
        return iter(self._records)

    def delete_accounts(self, tokens, return_items: bool = False):
        self.deleted.append(list(tokens))
        return {
            "removed": len(tokens),
            "removed_ids": list(tokens),
            "missing_tokens": [],
        }

    def update_accounts(self, tokens, updates, *, quiet: bool = True):
        self.updated.append((list(tokens), dict(updates)))
        return {
            "updated_ids": list(tokens),
            "removed_ids": [],
            "missing_tokens": [],
        }


class _PagedStubAccounts(_StubAccounts):
    def __init__(self, records: list[dict]):
        super().__init__(records)
        self.window_calls: list[tuple[int, int]] = []
        self.iter_calls = 0

    def account_count(self) -> int:
        return len(self._records)

    def iter_account_window(self, start: int, stop: int) -> list[dict]:
        self.window_calls.append((start, stop))
        return [dict(record) for record in self._records[start:stop]]

    def iter_account_records(self):
        self.iter_calls += 1
        return super().iter_account_records()


class _RevalidatingStub(_StubAccounts):
    def __init__(self, records: list[dict], recovered_token: str):
        super().__init__(records)
        self.recovered_token = recovered_token

    def get_account_by_token_identity(self, token: str):
        for record in self._records:
            if record.get("access_token") != token:
                continue
            if token == self.recovered_token:
                return {
                    **record,
                    "access_token": _jwt(3600),
                    "refresh_token": "rt-recovered",
                    "refresh_token_invalid_at": None,
                    "last_remote_check_result": "ok",
                }
            return dict(record)
        return None


class _StubLogs:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int, str]] = []

    def cleanup_old(self, retention_hours: int, *, record_type: str = ""):
        self.calls.append(("cleanup", retention_hours, record_type))
        return {"removed": 12, "kept": 3, "removed_size_bytes": 4096}

    def preview_cleanup_old(self, retention_hours: int, *, record_type: str = ""):
        self.calls.append(("preview", retention_hours, record_type))
        return {"removed": 12, "kept": 3, "removed_size_bytes": 4096}


def _service(tmp_path: Path, accounts: _StubAccounts | None = None):
    accounts = accounts or _StubAccounts(dead=3, usable=2)
    logs = _StubLogs()
    service = AccountGovernanceService(
        data_dir=tmp_path,
        account_service=accounts,
        log_service=logs,
    )
    return service, accounts, logs


def _account_service_shell(records: list[dict]):
    """An AccountService shell whose only input is a read-only record list."""
    from services.account_service import AccountService

    service = object.__new__(AccountService)
    service.iter_account_records = lambda: iter(records)  # type: ignore[method-assign]
    return service


# --------------------------------------------------------------- confirmation


def test_preview_is_read_only_and_exposes_fingerprint(tmp_path: Path) -> None:
    service, accounts, logs = _service(tmp_path)

    report = service.preview_once(mode_override="purge")

    assert report["dead_accounts"] == 3
    assert report["would_touch"] == 3
    assert report["requires_confirmation"] is True
    assert report["candidate_fingerprint"]
    assert report["confirmation"]["preview_only"] is True
    assert accounts.deleted == [] and accounts.updated == []
    assert logs.calls == [("preview", 168, "account")]


def test_confirm_false_blocks_purge_even_without_dry_run(tmp_path: Path) -> None:
    service, accounts, logs = _service(tmp_path)

    report = service.run_once(mode_override="purge", confirm=False)

    assert report["effective_mode"] == "purge"
    assert report["executed"] is False
    assert report["would_touch"] == 3
    assert accounts.deleted == []
    assert logs.calls[0][0] == "preview"


def test_two_step_preview_then_apply_purges_the_confirmed_set(tmp_path: Path) -> None:
    service, accounts, logs = _service(tmp_path)

    preview = service.preview_once(mode_override="purge")
    report = service.apply_once(
        mode_override="purge",
        expected_fingerprint=preview["candidate_fingerprint"],
    )

    assert report["confirmation"]["confirmed"] is True
    assert report["executed"] is True
    assert report["removed"] == 3
    assert len(accounts.deleted) == 1 and len(accounts.deleted[0]) == 3
    assert logs.calls[-1][0] == "cleanup"


def test_stale_fingerprint_blocks_execution(tmp_path: Path) -> None:
    service, accounts, logs = _service(tmp_path)

    report = service.run_once(
        mode_override="purge",
        confirm=True,
        expected_fingerprint="stale-fingerprint",
    )

    assert report["confirmation_stale"] is True
    assert report["effective_mode"] == "report"
    assert report["requires_confirmation"] is True
    assert accounts.deleted == []
    assert logs.calls[0][0] == "preview"


def test_disable_requires_confirmation(tmp_path: Path) -> None:
    service, accounts, _logs = _service(tmp_path)

    preview = service.run_once(mode_override="disable", confirm=False)
    assert preview["would_touch"] == 3
    assert accounts.updated == []

    report = service.run_once(mode_override="disable", confirm=True)
    assert report["disabled"] == 3
    assert accounts.updated[0][1] == {"status": "禁用"}
    assert accounts.deleted == []


def test_legacy_confirm_none_still_runs_with_warning(tmp_path: Path) -> None:
    service, accounts, _logs = _service(tmp_path)

    report = service.run_once(mode_override="purge")

    assert report["removed"] == 3
    assert any("兼容" in warning for warning in report["warnings"])


def test_max_per_run_guard_keeps_confirm_runs_in_preview(tmp_path: Path) -> None:
    service, accounts, _logs = _service(tmp_path, accounts=_StubAccounts(dead=5))
    service.save_config({"mode": "purge", "max_per_run": 2})

    report = service.run_once(confirm=True)

    assert report["over_limit"] is True
    assert report["effective_mode"] == "report"
    assert report["suggested_chunks"] == 3
    assert accounts.deleted == []


def test_off_mode_does_not_scan_or_clean_logs(tmp_path: Path) -> None:
    service, accounts, logs = _service(tmp_path)

    report = service.run_once(mode_override="off", confirm=True)

    assert report["skipped"] == "mode_off"
    assert report["scanned_accounts"] == 0
    assert accounts.deleted == [] and accounts.updated == []
    assert logs.calls == []


def test_revalidation_skips_accounts_that_recovered(tmp_path: Path) -> None:
    tokens = [_jwt(-3600, subject=f"dead-{index}") for index in range(3)]
    records = [
        {
            "access_token": token,
            "refresh_token": "rt",
            "refresh_token_invalid_at": "2026-10-24T00:00:00Z",
        }
        for token in tokens
    ]
    accounts = _RevalidatingStub(records, tokens[0])
    service, _accounts, _logs = _service(tmp_path, accounts=accounts)

    report = service.run_once(mode_override="purge", confirm=True)

    assert report["revalidation"]["supported"] is True
    assert report["revalidation"]["recovered"] == 1
    assert report["would_touch"] == 2
    assert report["removed"] == 2
    assert len(accounts.deleted[0]) == 2
    assert tokens[0] not in accounts.deleted[0]


# --------------------------------------------------------------- dead policy


def test_dead_breakdown_separates_missing_and_invalid_refresh_tokens(
    tmp_path: Path,
) -> None:
    records = [
        _account("acct_usable", expires_in=3600),
        _account("acct_recoverable", expires_in=-3600),
        _account(
            "acct_rt_invalid",
            expires_in=-3600,
            refresh_token_invalid_at="2026-10-24T00:00:00Z",
        ),
        _account("acct_rt_missing", expires_in=-3600, refresh_token=None),
    ]
    service, accounts, _logs = _service(tmp_path, accounts=_StubAccounts(records))

    report = service.run_once(mode_override="purge", confirm=False)

    assert report["credential_counts"] == {
        "usable": 1,
        "recoverable": 1,
        "unavailable": 2,
    }
    assert report["dead_breakdown"] == {"rt_invalid": 1, "rt_missing": 1}
    assert report["would_touch"] == 2
    assert accounts.deleted == []


def test_scan_is_paginated_through_account_window(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(governance_module, "_SCAN_PAGE_SIZE", 2)
    records = [
        _account(
            f"acct_{index}",
            expires_in=-3600,
            refresh_token_invalid_at="2026-10-24T00:00:00Z",
        )
        for index in range(5)
    ]
    accounts = _PagedStubAccounts(records)
    service, _accounts, _logs = _service(tmp_path, accounts=accounts)

    report = service.run_once(mode_override="report", dry_run=True)

    assert report["scanned_accounts"] == 5
    assert report["dead_accounts"] == 5
    assert report["scan_pages"] == 3
    assert accounts.window_calls == [(0, 2), (2, 4), (4, 5)]
    assert accounts.iter_calls == 0


# --------------------------------------------------------------- duplicate report


def test_duplicate_report_groups_email_subject_and_shared_refresh_token() -> None:
    records = [
        _account(
            "acct_a1",
            expires_in=3600,
            refresh_token="rt-shared",
            email="Same@Example.com",
            user_id="sub-1",
            created_at="2026-10-23 10:00:00",
        ),
        _account(
            "acct_a2",
            expires_in=-3600,
            refresh_token="rt-shared",
            email="same@example.com",
            user_id="sub-1",
            created_at="2026-10-24 10:00:00",
            refresh_token_invalid_at="2026-10-24T00:00:00Z",
        ),
        _account(
            "acct_a3",
            user_id="sub-2",
            refresh_token="rt-3",
            created_at="2026-10-22 10:00:00",
        ),
        _account(
            "acct_a4",
            user_id="sub-2",
            refresh_token="rt-4",
            created_at="2026-10-24 11:00:00",
        ),
        {
            "access_token": "opaque-not-a-jwt",
            "management_id": "acct_a5",
            "status": "正常",
            "created_at": "2026-10-24 12:00:00",
            "source_type": "web",
        },
    ]
    before = copy.deepcopy(records)

    report = _account_service_shell(records).scan_account_duplicates()

    assert report["read_only"] is True
    assert report["total_accounts"] == 5
    assert report["accounts_with_email"] == 2
    assert report["missing_email"] == 3
    assert report["missing_identity"] == 1
    assert report["duplicate_email"]["group_count"] == 1
    email_group = report["duplicate_email"]["items"][0]
    assert email_group["email"] == "same@example.com"
    assert email_group["count"] == 2
    assert email_group["suggested_keep"] == "acct_a1"
    assert "same_refresh_token" in email_group["signals"]
    assert email_group["suspected_import_duplicate"] is True
    assert report["duplicate_email"]["suspected_import_accounts"] == 1
    assert report["duplicate_upstream_subject"]["group_count"] == 2
    assert report["duplicate_refresh_token"]["group_count"] == 1
    assert report["duplicate_refresh_token"]["items"][0]["count"] == 2
    assert records == before

    serialized = json.dumps(report, ensure_ascii=False)
    assert "rt-shared" not in serialized
    assert "opaque-not-a-jwt" not in serialized
    assert "signature" not in serialized


def test_duplicate_report_truncates_group_and_member_lists() -> None:
    records = [
        _account(
            f"acct_{index}",
            email="dup@example.com",
            user_id="sub-dup",
            refresh_token="rt-dup",
        )
        for index in range(5)
    ]

    report = _account_service_shell(records).scan_account_duplicates(
        max_groups=1,
        max_members=2,
    )

    group = report["duplicate_email"]["items"][0]
    assert group["count"] == 5
    assert len(group["members"]) == 2
    assert group["members_truncated"] is True
    assert report["limits"] == {"max_groups": 1, "max_members": 2}


# --------------------------------------------------------------- cleanup policy


def test_credential_cleanup_candidates_split_strict_and_rt_missing() -> None:
    records = [
        _account("acct_usable", expires_in=3600),
        _account("acct_recoverable", expires_in=-3600),
        _account(
            "acct_strict",
            expires_in=-3600,
            refresh_token_invalid_at="2026-10-24T00:00:00Z",
        ),
        _account("acct_rt_missing", expires_in=-3600, refresh_token=None),
        _account(
            "acct_confirmed_invalid",
            expires_in=3600,
            refresh_token_invalid_at="2026-10-24T00:00:00Z",
            last_remote_check_result="invalid",
        ),
    ]
    before = copy.deepcopy(records)

    report = _account_service_shell(records).scan_credential_cleanup_candidates()

    assert report["read_only"] is True
    assert report["total_accounts"] == 5
    assert report["availability"] == {
        "usable": 1,
        "recoverable": 1,
        "unavailable": 3,
    }
    assert report["access_invalid"] == 4
    assert report["strict_cleanup"] == 2
    assert report["refresh_missing"] == 1
    assert report["rt_present_unconfirmed"] == 1
    assert set(report["strict_cleanup_ids"]) == {
        "acct_strict",
        "acct_confirmed_invalid",
    }
    assert report["refresh_missing_ids"] == ["acct_rt_missing"]
    assert records == before

    serialized = json.dumps(report, ensure_ascii=False)
    assert "signature" not in serialized
    assert "rt-" not in serialized


def test_governance_config_normalization_keeps_supported_modes() -> None:
    assert normalize_config({"mode": "PURGE"})["mode"] == "purge"
    assert normalize_config({"mode": "bogus"})["mode"] == "report"
    assert normalize_config({"run_every_hours": 0})["run_every_hours"] == 1
