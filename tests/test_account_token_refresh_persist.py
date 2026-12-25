"""Token refresh must persist only the refreshed credential row (1.9.77).

AT renewal waves used to call the whole-pool ``_save_accounts()`` diff for every
credential while holding the global account lock.  That diff also wrote every
other dirty runtime row, so 47 renewals held the lock long enough to queue
``get_account()`` callers for 1.0-1.5s.  The focused save writes only the
rotated/refreshed credential; unrelated dirty rows stay pending for the next
regular save.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from services.account_service import AccountService
from services.storage.database_storage import DatabaseStorageBackend


@pytest.fixture()
def database_url(tmp_path: Path) -> str:
    return f"sqlite:///{(tmp_path / 'token-refresh-persist.db').as_posix()}"


def _seed(service: AccountService, count: int = 2) -> list[str]:
    payloads = [
        {
            "access_token": f"token-{index}-{'a' * 24}",
            "refresh_token": f"refresh-{index}",
            "email": f"user{index}@example.com",
            "status": "姝ｅ父",
            "quota": index + 10,
        }
        for index in range(count)
    ]
    service.add_account_items(payloads, return_items=False)
    tokens = [payload["access_token"] for payload in payloads]
    assert all(service.get_account(token) is not None for token in tokens)
    return tokens


def _capture_mutations(service: AccountService, monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    original = service.storage.mutate_accounts
    recorded: list[Any] = []

    def recording(mutation: Any) -> Any:
        recorded.append(mutation)
        return original(mutation)

    monkeypatch.setattr(service.storage, "mutate_accounts", recording)
    return recorded


def test_rotated_token_refresh_writes_only_the_refreshed_row(
    database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = AccountService(DatabaseStorageBackend(database_url))
    tokens = _seed(service, 2)
    target, other = tokens
    # Make the unrelated account dirty in memory without persisting it.
    service._accounts[other]["quota"] = 4242
    assert service._persisted_accounts[other]["quota"] != 4242

    recorded = _capture_mutations(service, monkeypatch)
    current = service.get_account(target)
    assert current is not None
    new_token = f"rotated-token-{'b' * 24}"
    rotated = service._apply_refreshed_tokens(
        target,
        {"access_token": new_token, "refresh_token": "refresh-rotated"},
        "test_refresh",
        expected_refresh_token=str(current.get("refresh_token") or ""),
        expected_last_token_refresh_at=str(current.get("last_token_refresh_at") or ""),
    )

    assert rotated == new_token
    assert recorded, "token refresh must persist the rotated credential"
    mutation = recorded[-1]
    upsert_tokens = [item.get("access_token") for item in mutation.upserts]
    assert upsert_tokens == [new_token]
    assert mutation.delete_keys == (target,)
    # The unrelated dirty account was not swept into this token-refresh save.
    assert other not in upsert_tokens
    assert service._persisted_accounts[other]["quota"] != 4242
    assert new_token in service._persisted_accounts
    assert target not in service._persisted_accounts

    reloaded = AccountService(DatabaseStorageBackend(database_url))
    persisted = reloaded.get_account(new_token)
    assert persisted is not None
    assert persisted.get("refresh_token") == "refresh-rotated"
    assert reloaded.get_account(target) is None
    assert reloaded.get_account(other)["quota"] != 4242


def test_same_token_refresh_upserts_only_one_row(
    database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = AccountService(DatabaseStorageBackend(database_url))
    target, other = _seed(service, 2)
    service._accounts[other]["quota"] = 777
    recorded = _capture_mutations(service, monkeypatch)
    current = service.get_account(target)
    assert current is not None

    returned = service._apply_refreshed_tokens(
        target,
        {"access_token": target, "refresh_token": "refresh-2"},
        "test_refresh",
        expected_refresh_token=str(current.get("refresh_token") or ""),
        expected_last_token_refresh_at=str(current.get("last_token_refresh_at") or ""),
    )

    assert returned == target
    mutation = recorded[-1]
    assert [item.get("access_token") for item in mutation.upserts] == [target]
    assert mutation.delete_keys == ()
    assert other not in [item.get("access_token") for item in mutation.upserts]
    reloaded = AccountService(DatabaseStorageBackend(database_url))
    persisted = reloaded.get_account(target)
    assert persisted is not None
    assert persisted.get("refresh_token") == "refresh-2"
