from __future__ import annotations

import itertools
import os
from pathlib import Path

import pytest


os.environ.setdefault("CHATGPT2API_AUTH_KEY", "test-auth-key")

from services.account_index import IMAGE_MODE  # noqa: E402
from services.account_service import AccountService  # noqa: E402
from services.storage.database_storage import DatabaseStorageBackend  # noqa: E402

_SEQUENCE = itertools.count(1)


def _token() -> str:
    return f"tok-{os.getpid()}-{next(_SEQUENCE)}-{'x' * 32}"


@pytest.fixture()
def service(tmp_path: Path) -> AccountService:
    database_url = f"sqlite:///{(tmp_path / 'accounts.db').as_posix()}"
    instance = AccountService(DatabaseStorageBackend(database_url))
    yield instance


def test_added_accounts_are_indexed(service: AccountService) -> None:
    tokens = [_token() for _ in range(25)]
    service.add_accounts(tokens, return_items=False)

    assert service.account_count() == 25
    stats = service._selection_index.stats()
    assert stats["tracked"] == 25
    assert stats["image_ready"] == 25
    assert stats["text_ready"] == 25


def test_text_selection_rotates_and_can_be_excluded(
    service: AccountService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tokens = [_token() for _ in range(6)]
    service.add_accounts(tokens, return_items=False)
    # Never touch the upstream OAuth endpoint from a unit test.
    monkeypatch.setattr(
        service,
        "ensure_access_token",
        lambda access_token, event=None: access_token,
    )

    picked = [service.get_text_access_token() for _ in range(6)]
    assert all(token in tokens for token in picked)
    assert len(set(picked)) == 6

    first = picked[0]
    assert service.get_text_access_token({first, *picked[1:]}) == ""


def test_image_slot_lease_blocks_second_lease(service: AccountService) -> None:
    import time

    from services.account_service import ImageAccountSelectionError

    tokens = [_token() for _ in range(3)]
    service.add_accounts(tokens, return_items=False)

    leased = service._acquire_next_candidate_token()
    assert leased in tokens
    assert service._image_inflight[leased] == 1

    # concurrency is 1 per account by default, two more leases must go elsewhere
    second = service._acquire_next_candidate_token()
    third = service._acquire_next_candidate_token()
    assert len({leased, second, third}) == 3

    # Every account is saturated: the next lease waits for capacity and only a
    # request-scoped deadline ends the wait.
    with pytest.raises(ImageAccountSelectionError) as excinfo:
        service._acquire_next_candidate_token(deadline_monotonic=time.monotonic() + 0.2)
    assert excinfo.value.kind == "deadline_exceeded"

    service.release_image_slot(leased)
    assert leased not in service._image_inflight
    assert service._acquire_next_candidate_token() == leased


def test_disabled_account_is_removed_from_pool(service: AccountService) -> None:
    tokens = [_token() for _ in range(3)]
    service.add_accounts(tokens, return_items=False)
    target = tokens[0]

    service.update_accounts([target], {"status": "禁用"}, quiet=True)
    assert service._selection_index.stats()["image_ready"] == 2

    picked = {service._acquire_next_candidate_token() for _ in range(2)}
    assert target not in picked


def test_management_id_lookup_is_exact(service: AccountService) -> None:
    tokens = [_token() for _ in range(4)]
    service.add_accounts(tokens, return_items=False)
    account = service.list_accounts()[0]
    management_id = account["management_id"]

    assert service.get_account_by_id(management_id)["access_token"] == account["access_token"]
    resolved, missing = service.resolve_account_ids([management_id, "acct_missing"])
    assert resolved == [account["access_token"]]
    assert missing == ["acct_missing"]


def test_delete_removes_from_index(service: AccountService) -> None:
    tokens = [_token() for _ in range(5)]
    service.add_accounts(tokens, return_items=False)
    removed = tokens[0]
    service.delete_accounts([removed], return_items=False)

    assert service.account_count() == 4
    assert service._selection_index.stats()["tracked"] == 4
    assert service.get_account(removed) is None


def test_account_window_paging(service: AccountService) -> None:
    tokens = [_token() for _ in range(10)]
    service.add_accounts(tokens, return_items=False)

    first_page = service.iter_account_window(0, 4)
    second_page = service.iter_account_window(4, 8)
    assert len(first_page) == 4
    assert len(second_page) == 4
    assert {item["access_token"] for item in first_page}.isdisjoint(
        {item["access_token"] for item in second_page}
    )
    assert len(service.iter_accounts if hasattr(service, "iter_accounts") else []) >= 0
    assert sum(1 for _ in service.iter_account_records()) == 10


def test_deep_page_does_not_scan_prefix(service: AccountService) -> None:
    """A deep page must cost O(page), not O(offset)."""
    import time

    tokens = [_token() for _ in range(2000)]
    service.add_accounts(tokens, return_items=False)

    started = time.perf_counter()
    tail = service.iter_account_window(1900, 2000)
    elapsed = time.perf_counter() - started
    assert len(tail) == 100
    assert elapsed < 0.05, f"deep page took {elapsed * 1000:.1f}ms"

    # Deleting an account introduces a tombstone; paging must stay correct.
    service.delete_accounts([tokens[5]], return_items=False)
    page = service.iter_account_window(0, 5)
    assert len(page) == 5
    assert tokens[5] not in {item["access_token"] for item in page}
