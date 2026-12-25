"""WS1: text chat switches accounts on retryable upstream failures.

Covered contract (see ``stream_text_deltas``):

* before the first delta, auth / rate-limit / upstream-5xx / transport failures
  switch to the next account (at most 3 accounts in total);
* once a delta reached the client the stream is never retried;
* a 429 marks the account limited, a 401 schedules the existing auth check;
* when every account fails, the original exception is raised (with
  ``account_email`` attached) so the API keeps its 502 mapping.
"""

from __future__ import annotations

import pytest

import services.protocol.conversation as conversation
from services.protocol.conversation import ConversationRequest, stream_text_deltas
from utils.helper import UpstreamHTTPError


class FakeAccountService:
    def __init__(self, tokens: list[str]) -> None:
        self.tokens = tokens
        self.get_text_calls: list[set[str]] = []
        self.marked: list[tuple[tuple[str, ...], dict]] = []
        self.auth_scheduled: list[str] = []
        self.used: list[str] = []

    def get_account(self, token: str) -> dict | None:
        if token not in self.tokens:
            return None
        return {
            "email": f"user{self.tokens.index(token) + 1}@example.test",
            "refresh_token": "refresh-token",
            "last_token_refresh_at": None,
        }

    def get_text_access_token(self, excluded: set[str] | None = None) -> str:
        excluded = set(excluded or set())
        self.get_text_calls.append(excluded)
        for token in self.tokens:
            if token not in excluded:
                return token
        return ""

    def mark_text_used(self, token: str) -> None:
        self.used.append(token)

    def update_accounts(self, tokens: list[str], updates: dict, **kwargs: object) -> None:
        self.marked.append((tuple(tokens), dict(updates)))

    def schedule_auth_verification(self, token: str, *args: object, **kwargs: object) -> None:
        self.auth_scheduled.append(token)


class FakeBackend:
    def __init__(self, access_token: str = "") -> None:
        self.access_token = access_token
        self.closed = False

    def close(self) -> None:
        self.closed = True


class LogRecorder:
    def __init__(self) -> None:
        self.warnings: list[dict] = []

    def warning(self, payload: object) -> None:
        if isinstance(payload, dict):
            self.warnings.append(payload)

    def info(self, payload: object) -> None:
        pass

    def debug(self, payload: object) -> None:
        pass

    def error(self, payload: object) -> None:
        pass


def _request() -> ConversationRequest:
    return ConversationRequest(prompt="hello", model="auto")


def _events_by_token(script: dict[str, list[object]]):
    def fake_events(backend: FakeBackend, **kwargs: object):
        for item in script.get(backend.access_token, []):
            if isinstance(item, BaseException):
                raise item
            yield item

    return fake_events


def _delta(text: str) -> dict:
    return {"type": "conversation.delta", "delta": text}


@pytest.fixture()
def harness(monkeypatch: pytest.MonkeyPatch):
    def install(tokens: list[str], script: dict[str, list[object]]):
        service = FakeAccountService(tokens)
        recorder = LogRecorder()
        monkeypatch.setattr(conversation, "account_service", service)
        monkeypatch.setattr(
            conversation,
            "OpenAIBackendAPI",
            lambda access_token="": FakeBackend(access_token),
        )
        monkeypatch.setattr(conversation, "conversation_events", _events_by_token(script))
        monkeypatch.setattr(conversation, "logger", recorder)
        return service, recorder

    return install


def test_switches_account_before_first_delta(harness) -> None:
    service, recorder = harness(
        ["tok-1", "tok-2"],
        {
            "tok-1": [UpstreamHTTPError("/backend-api/conversation", 429, {"error": "limited"})],
            "tok-2": [_delta("hello")],
        },
    )

    deltas = list(stream_text_deltas(FakeBackend("tok-1"), _request()))

    assert deltas == ["hello"]
    assert service.used == ["tok-2"]
    assert len(service.get_text_calls) == 1
    assert service.marked == [(("tok-1",), {"status": "限流"})]
    retry_events = [item for item in recorder.warnings if item.get("event") == "chat_account_retry"]
    assert len(retry_events) == 1
    assert retry_events[0]["error_code"] == "upstream_rate_limited"
    assert retry_events[0]["attempt"] == 2
    assert retry_events[0]["from_account"] == "user1@example.test"
    assert retry_events[0]["to_account"] == "user2@example.test"
    assert "tok-1" not in str(retry_events[0])
    assert "tok-2" not in str(retry_events[0])


def test_does_not_switch_after_output_started(harness) -> None:
    service, _recorder = harness(
        ["tok-1", "tok-2"],
        {
            "tok-1": [_delta("partial"), UpstreamHTTPError("/backend-api/conversation", 429, {})],
            "tok-2": [_delta("never")],
        },
    )

    received: list[str] = []
    with pytest.raises(UpstreamHTTPError):
        for delta in stream_text_deltas(FakeBackend("tok-1"), _request()):
            received.append(delta)

    assert received == ["partial"]
    assert service.get_text_calls == []
    assert service.used == []


def test_auth_failure_schedules_verification_and_switches(harness) -> None:
    service, _recorder = harness(
        ["tok-1", "tok-2"],
        {
            "tok-1": [UpstreamHTTPError("/backend-api/me", 401, {"error": "unauthorized"})],
            "tok-2": [_delta("ok")],
        },
    )

    assert list(stream_text_deltas(FakeBackend("tok-1"), _request())) == ["ok"]
    assert service.auth_scheduled == ["tok-1"]
    assert service.marked == []


def test_all_accounts_fail_raises_original_exception(harness) -> None:
    errors = [
        UpstreamHTTPError("/backend-api/conversation", 429, {"error": "limited"}),
        UpstreamHTTPError("/backend-api/conversation", 503, {"error": "unavailable"}),
        UpstreamHTTPError("/backend-api/conversation", 500, {"error": "boom"}),
    ]
    service, _recorder = harness(
        ["tok-1", "tok-2", "tok-3"],
        {"tok-1": [errors[0]], "tok-2": [errors[1]], "tok-3": [errors[2]]},
    )

    with pytest.raises(UpstreamHTTPError) as info:
        list(stream_text_deltas(FakeBackend("tok-1"), _request()))

    assert info.value is errors[2]
    assert getattr(info.value, "account_email") == "user3@example.test"
    # Only two switches are allowed: the third account is the last attempt.
    assert len(service.get_text_calls) == 2
    assert service.used == []


def test_request_shaped_failure_is_not_retried(harness) -> None:
    from services.image_failure import ImageGenerationError, image_failure

    policy_error = ImageGenerationError(
        "blocked",
        failure=image_failure("content_policy_violation"),
    )
    service, _recorder = harness(
        ["tok-1", "tok-2"],
        {"tok-1": [policy_error], "tok-2": [_delta("never")]},
    )

    with pytest.raises(ImageGenerationError):
        list(stream_text_deltas(FakeBackend("tok-1"), _request()))
    assert service.get_text_calls == []
