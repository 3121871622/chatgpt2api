"""Capability handling in image account selection.

Regression guard for the opposite bug: `image_capabilities` is written on
success only, so a missing entry means "never verified", not "unsupported".
Hard-filtering on it excluded almost the whole pool from GIF / image-edit
requests and produced `no_available_account` errors on a healthy 10k pool
(only 113 of 10186 accounts carried both `gif` and `file_upload`).

These tests pin the corrected behaviour: capabilities may rank candidates but
must never exclude them.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from services.account_service import AccountService
from services.storage.database_storage import DatabaseStorageBackend


@pytest.fixture()
def service(tmp_path: Path) -> AccountService:
    url = f"sqlite:///{(tmp_path / 'cap.db').as_posix()}"
    return AccountService(DatabaseStorageBackend(url))


def _set_capabilities(service: AccountService, token: str, capabilities: dict) -> None:
    with service._lock:
        account = dict(service._accounts[token])
        account["image_capabilities"] = capabilities
        service._accounts[token] = account


def _ready_account(service: AccountService, token: str) -> None:
    with service._lock:
        account = dict(service._accounts[token])
        account["status"] = "正常"
        account["quota"] = 5
        account["image_quota_unknown"] = False
        service._accounts[token] = account


def test_gif_requirement_does_not_exclude_unverified_accounts(
        service: AccountService,
) -> None:
    """An account with no `gif` record must stay selectable for GIF requests."""
    tokens = [f"tok-{index}" for index in range(8)]
    service.add_accounts(tokens, return_items=False)
    for token in tokens:
        _ready_account(service, token)
        # Every account only ever recorded image_generation: none has `gif`.
        _set_capabilities(service, token, {"image_generation": 1})

    leased = service._acquire_next_candidate_token(required_capabilities={"gif"})
    try:
        assert leased in tokens, (
            "capabilities are a preference, not a filter: an account that was "
            "never asked to render a GIF must still be eligible"
        )
    finally:
        if leased:
            service.release_image_slot(leased)


def test_file_upload_requirement_keeps_pool_eligible(service: AccountService) -> None:
    tokens = [f"tok-{index}" for index in range(6)]
    service.add_accounts(tokens, return_items=False)
    for token in tokens:
        _ready_account(service, token)
        _set_capabilities(service, token, {"image_generation": 1})

    leased = service._acquire_next_candidate_token(
        required_capabilities={"gif", "file_upload"}
    )
    try:
        assert leased in tokens
    finally:
        if leased:
            service.release_image_slot(leased)


def test_capability_requirement_does_not_leak_the_image_slot(
        service: AccountService,
) -> None:
    tokens = [f"tok-{index}" for index in range(6)]
    service.add_accounts(tokens, return_items=False)
    for token in tokens:
        _ready_account(service, token)
        _set_capabilities(service, token, {"image_generation": 1})

    leased = service._acquire_next_candidate_token(required_capabilities={"gif"})
    try:
        assert leased in tokens
        assert set(service._image_inflight) == {leased}
    finally:
        service.release_image_slot(leased)
    assert service._image_inflight == {}


def test_preferred_capability_still_ranks_higher() -> None:
    """Scoring keeps genuinely capable accounts ahead of unverified ones."""
    from services.account_scoring import capability_match_score

    capable = {"image_capabilities": {"image_generation": 1, "gif": 1}}
    unverified = {"image_capabilities": {"image_generation": 1}}

    assert capability_match_score(capable, {"gif"}) > capability_match_score(
        unverified, {"gif"}
    )
