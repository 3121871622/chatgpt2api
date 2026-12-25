from __future__ import annotations

import json
from typing import Any

import pytest

from services.openai_backend_api import OpenAIBackendAPI
from services.protocol.openai_tool_bridge import tool_system_prompt
from utils.helper import UpstreamHTTPError


def _tool(index: int) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": f"tool_{index}",
            "description": "x" * 500,
            "parameters": {
                "type": "object",
                "properties": {f"arg_{n}": {"type": "string"} for n in range(10)},
            },
        },
    }


def test_tool_prompt_is_capped_for_large_tool_sets() -> None:
    prompt = tool_system_prompt([_tool(index) for index in range(200)])
    assert len(prompt) < 26_000
    assert "AVAILABLE_TOOLS" in prompt


def test_shrink_payload_fits_target() -> None:
    api = OpenAIBackendAPI(access_token="dummy")
    payload = {
        "messages": [
            {
                "id": f"m{index}",
                "author": {"role": "user"},
                "content": {"content_type": "text", "parts": ["y" * 20_000]},
            }
            for index in range(20)
        ]
    }
    before = api._conversation_payload_bytes(payload)
    after = api._shrink_conversation_payload(payload, 50_000)
    assert before > 50_000
    assert after <= 50_000


class _Response:
    status_code = 200

    def close(self) -> None:
        return None


class _FakeSession:
    def __init__(self, failures: int) -> None:
        self.failures = failures
        self.payloads: list[dict[str, Any]] = []

    def post(self, url: str, **kwargs: Any) -> _Response:
        payload = kwargs.get("json")
        self.payloads.append(json.loads(json.dumps(payload, ensure_ascii=False, default=str)))
        if len(self.payloads) <= self.failures:
            raise UpstreamHTTPError("conversation", 413, "")
        return _Response()


def _prepare(api: OpenAIBackendAPI, session: _FakeSession) -> None:
    api.session = session  # type: ignore[assignment]
    api._bootstrap = lambda: None  # type: ignore[method-assign]
    api._get_chat_requirements = lambda: {}  # type: ignore[method-assign]
    api._chat_target = lambda: ("/backend-api/conversation", "Asia/Shanghai")  # type: ignore[method-assign]
    api._conversation_headers = lambda *args, **kwargs: {}  # type: ignore[method-assign]


def test_stream_retries_413_with_compacted_payload(monkeypatch) -> None:
    import services.openai_backend_api as backend_module

    monkeypatch.setattr(backend_module, "iter_sse_payloads", lambda response: iter(()))
    api = OpenAIBackendAPI(access_token="dummy")
    session = _FakeSession(failures=1)
    _prepare(api, session)

    messages = [
        {"role": "user", "content": "z" * 30_000},
        {"role": "assistant", "content": "ok"},
        {"role": "user", "content": "go"},
    ]
    assert list(api.stream_conversation(messages=messages, model="gpt-6")) == []
    assert len(session.payloads) == 2
    first = len(json.dumps(session.payloads[0], ensure_ascii=False))
    second = len(json.dumps(session.payloads[1], ensure_ascii=False))
    assert second < first


def test_stream_raises_413_after_second_failure(monkeypatch) -> None:
    import services.openai_backend_api as backend_module

    monkeypatch.setattr(backend_module, "iter_sse_payloads", lambda response: iter(()))
    api = OpenAIBackendAPI(access_token="dummy")
    session = _FakeSession(failures=2)
    _prepare(api, session)

    with pytest.raises(UpstreamHTTPError) as info:
        list(api.stream_conversation(messages=[{"role": "user", "content": "go"}], model="gpt-6"))
    assert info.value.status_code == 413
