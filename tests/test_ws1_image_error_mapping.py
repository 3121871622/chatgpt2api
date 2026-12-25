"""WS1: image account-selection failures must map to 429/503, never 500.

Production symptom: with a pool full of free accounts whose image quota is 0,
``POST /v1/images/generations`` answered ``500`` almost instantly. The selector
raised ``ImageAccountSelectionError`` (or, on an unhandled code path, another
exception) before any upstream call; the protocol layer only mapped the
structured errors it knew about and the generic request handler turned the rest
into ``internal_error`` / HTTP 500.

The tests below pin the whole chain:

* the selector classifies an exhausted / empty pool as a structured error,
* the protocol layer maps ``quota_exhausted`` -> 429 and every other pool miss
  -> retryable 503,
* an unexpected exception inside account selection no longer escapes as 500.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("CHATGPT2API_AUTH_KEY", "test-auth-key")

from api.app import create_app  # noqa: E402
from services.account_service import (  # noqa: E402
    AccountService,
    ImageAccountSelectionError,
    account_service as global_account_service,
)
from services.image_failure import image_failure  # noqa: E402
from services.protocol.conversation import (  # noqa: E402
    _image_account_selection_failure,
)
from services.storage.database_storage import DatabaseStorageBackend  # noqa: E402

HEADERS = {"Authorization": "Bearer test-auth-key"}


def _image_body() -> dict[str, object]:
    return {"model": "gpt-image-2", "prompt": "blue square", "size": "1024x1024"}


@pytest.fixture(scope="module")
def client() -> TestClient:
    app = create_app()
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.fixture()
def service(tmp_path: Path) -> AccountService:
    database_url = f"sqlite:///{(tmp_path / 'accounts.db').as_posix()}"
    return AccountService(DatabaseStorageBackend(database_url))


def _tokens(count: int) -> list[str]:
    return [f"tok-ws1-{index}-{'x' * 40}" for index in range(count)]


# ---------------------------------------------------------------------------
# 1. The structured selection failure maps to the promised HTTP contract.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "expected_status", "expected_code"),
    [
        ("quota_exhausted", 429, "insufficient_quota"),
        ("unavailable", 503, "no_available_account"),
        ("deadline_exceeded", 503, "task_interrupted"),
    ],
)
def test_selection_kind_maps_to_failure_policy(
    kind: str,
    expected_status: int,
    expected_code: str,
) -> None:
    failure = _image_account_selection_failure(ImageAccountSelectionError(kind))
    assert failure.status_code == expected_status
    assert failure.code == expected_code
    # Every mapped code must be a real policy, not the upstream_error fallback.
    assert image_failure(failure.code).code == expected_code


def test_unknown_selection_kind_cannot_raise_or_become_500() -> None:
    exc = ImageAccountSelectionError("something_new")
    assert exc.kind == "unavailable"
    failure = _image_account_selection_failure(exc)
    assert failure.status_code == 503
    assert failure.code != "internal_error"


# ---------------------------------------------------------------------------
# 2. Real selector outcomes for an exhausted / empty pool.
# ---------------------------------------------------------------------------


def test_empty_pool_is_unavailable(service: AccountService) -> None:
    with pytest.raises(ImageAccountSelectionError) as info:
        service.get_available_access_token()
    assert info.value.kind == "unavailable"
    assert _image_account_selection_failure(info.value).status_code == 503


def test_remote_confirmed_quota_exhaustion_is_quota_exhausted(
    service: AccountService,
) -> None:
    tokens = _tokens(3)
    service.add_accounts(tokens, return_items=False)
    service.update_accounts(tokens, {"status": "限流"}, quiet=True)

    with pytest.raises(ImageAccountSelectionError) as info:
        service.get_available_access_token()
    assert info.value.kind == "quota_exhausted"
    failure = _image_account_selection_failure(info.value)
    assert failure.status_code == 429
    assert failure.code == "insufficient_quota"


def test_selector_internal_error_is_normalized_not_leaked(
    service: AccountService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A bug inside the selector must stay a retryable pool miss."""

    def explode(**kwargs: object) -> str:
        raise KeyError("account_email")

    monkeypatch.setattr(service, "_acquire_next_candidate_token", explode)

    with pytest.raises(ImageAccountSelectionError) as info:
        service.get_available_access_token()
    assert info.value.kind == "unavailable"
    assert isinstance(info.value.__cause__, KeyError)


# ---------------------------------------------------------------------------
# 3. End-to-end HTTP mapping through /v1/images/generations (no upstream call).
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "expected_status", "expected_code"),
    [
        ("quota_exhausted", 429, "insufficient_quota"),
        ("unavailable", 503, "no_available_account"),
        ("deadline_exceeded", 503, "task_interrupted"),
    ],
)
def test_endpoint_maps_selection_failure(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    expected_status: int,
    expected_code: str,
) -> None:
    def raise_selection(**kwargs: object) -> str:
        raise ImageAccountSelectionError(kind)

    monkeypatch.setattr(
        global_account_service,
        "get_available_access_token",
        raise_selection,
    )

    response = client.post("/v1/images/generations", headers=HEADERS, json=_image_body())

    assert response.status_code == expected_status
    body = response.json()
    assert body["error"]["code"] == expected_code
    assert body["error"]["type"] != "server_error" or expected_status == 503


def test_endpoint_does_not_leak_500_for_unexpected_selection_error(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def explode(**kwargs: object) -> str:
        raise AttributeError("account_email")

    monkeypatch.setattr(
        global_account_service,
        "get_available_access_token",
        explode,
    )

    response = client.post("/v1/images/generations", headers=HEADERS, json=_image_body())

    assert response.status_code == 503
    body = response.json()
    assert body["error"]["code"] == "no_available_account"
    assert body["error"]["code"] != "internal_error"
