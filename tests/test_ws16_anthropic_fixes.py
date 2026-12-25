"""WS16 回归：``/v1/messages`` 的 tool_result 内容块与 system 多段拼接。

上游一律打桩（``stream_text_deltas`` / ``text_backend``），不发起真实请求。覆盖：

- ``tool_result.content`` 为内容块数组时只抽取 ``text`` 块拼成纯文本，图片块直接忽略，
  不能把 Python ``list``/``dict`` 的 repr 塞进上游 prompt；
- ``system`` 为多个文本块时用空行（``\\n\\n``）连接，而不是首尾直接拼接；
- 既有 tool_use → tool_result 折叠与流式事件顺序保持不变。
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any, Iterator

import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from services.protocol import anthropic_v1_messages as anthropic
from services.protocol import openai_v1_chat_complete as chat
from services.protocol.chat_completion_cache import chat_completion_cache
from services.protocol.conversation import ConversationRequest

TOKEN = "test-auth-key"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}

READ_TOOL_USE = {
    "type": "tool_use",
    "id": "toolu_1",
    "name": "read",
    "input": {"file_path": "a.txt"},
}

ANTHROPIC_SHELL_TOOL = {
    "name": "run_shell",
    "description": "Run a shell command",
    "input_schema": {
        "type": "object",
        "properties": {"command": {"type": "string"}},
        "required": ["command"],
    },
}


class _StubBackend:
    """最小上游账号桩：只提供日志投影需要的 email。"""

    account_email = "stub@example.com"


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def _isolated_chat_cache() -> Iterator[None]:
    """默认开启的结果缓存会跨用例命中，导致桩函数根本没被调用。"""
    chat_completion_cache.clear()
    yield
    chat_completion_cache.clear()


@pytest.fixture()
def upstream(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """把文本上游换成可编排的桩，并记录每次 ConversationRequest。"""
    calls: list[ConversationRequest] = []
    replies: list[Any] = ["ok"]

    def fake_stream_text_deltas(backend: object, request: ConversationRequest) -> Iterator[str]:
        calls.append(request)
        reply = replies[min(len(calls) - 1, len(replies) - 1)]
        return iter(reply if isinstance(reply, list) else [reply])

    monkeypatch.setattr(chat, "stream_text_deltas", fake_stream_text_deltas)
    for module in (chat, anthropic):
        monkeypatch.setattr(module, "text_backend", _StubBackend)
    return SimpleNamespace(calls=calls, replies=replies)


def _history(tool_result_content: object) -> list[dict[str, Any]]:
    """构造一段 tool_use → tool_result 的 Anthropic 历史。"""
    return [
        {"role": "user", "content": "read a.txt"},
        {"role": "assistant", "content": [READ_TOOL_USE]},
        {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "toolu_1",
                    "content": tool_result_content,
                }
            ],
        },
    ]


def _send(
    client: TestClient,
    messages: list[dict[str, Any]],
    system: object = None,
    tools: list[dict[str, Any]] | None = None,
    stream: bool = False,
) -> Any:
    body: dict[str, Any] = {"model": "gpt-6", "max_tokens": 64, "messages": messages}
    if system is not None:
        body["system"] = system
    if tools is not None:
        body["tools"] = tools
    if stream:
        body["stream"] = True
    return client.post("/v1/messages", headers=HEADERS, json=body)


def _named_sse(response: Any) -> list[tuple[str, dict[str, Any]]]:
    """解析 Anthropic 风格 SSE（event + data 成对出现）为 (事件名, 载荷) 列表。"""
    events: list[tuple[str, dict[str, Any]]] = []
    for block in response.text.split("\n\n"):
        name = ""
        payload: dict[str, Any] | None = None
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line[len("event: "):].strip()
            elif line.startswith("data: "):
                payload = json.loads(line[len("data: "):])
        if payload is not None:
            events.append((name, payload))
    return events


# ---------------------------------------------------------------- tool_result 内容块


def test_tool_result_text_block_array_is_flattened(
    client: TestClient, upstream: SimpleNamespace
) -> None:
    upstream.replies[:] = ["ok"]
    response = _send(client, _history([{"type": "text", "text": "hello"}]))

    assert response.status_code == 200
    sent = upstream.calls[-1].messages
    assert all(isinstance(message["content"], str) for message in sent)
    assert sent[2] == {"role": "user", "content": "Tool result toolu_1: hello"}


def test_tool_result_multiple_text_blocks_join_with_newline(
    client: TestClient, upstream: SimpleNamespace
) -> None:
    upstream.replies[:] = ["ok"]
    response = _send(
        client,
        _history([{"type": "text", "text": "first"}, {"type": "text", "text": "second"}]),
    )

    assert response.status_code == 200
    assert upstream.calls[-1].messages[2] == {
        "role": "user",
        "content": "Tool result toolu_1: first\nsecond",
    }


def test_tool_result_image_block_is_ignored_without_repr(
    client: TestClient, upstream: SimpleNamespace
) -> None:
    upstream.replies[:] = ["ok"]
    response = _send(
        client,
        _history(
            [
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": "image/png", "data": "QUJD"},
                },
                {"type": "text", "text": "caption"},
            ]
        ),
    )

    assert response.status_code == 200
    content = upstream.calls[-1].messages[2]["content"]
    assert content == "Tool result toolu_1: caption"
    for leaked in ("source", "base64", "image/png", "QUJD", "{", "["):
        assert leaked not in content


def test_tool_result_image_only_content_keeps_no_repr(
    client: TestClient, upstream: SimpleNamespace
) -> None:
    upstream.replies[:] = ["ok"]
    response = _send(
        client,
        _history(
            [
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": "image/png", "data": "QUJD"},
                }
            ]
        ),
    )

    assert response.status_code == 200
    content = upstream.calls[-1].messages[2]["content"]
    assert isinstance(content, str)
    assert content.rstrip() == "Tool result toolu_1:"
    for leaked in ("source", "base64", "image/png", "QUJD", "{", "["):
        assert leaked not in content


def test_tool_result_string_content_and_folding_are_unchanged(
    client: TestClient, upstream: SimpleNamespace
) -> None:
    upstream.replies[:] = ["ok"]
    response = _send(client, _history("hello"))

    assert response.status_code == 200
    sent = upstream.calls[-1].messages
    assert json.loads(sent[1]["content"]) == {
        "tool_calls": [{"name": "read", "arguments": {"file_path": "a.txt"}}]
    }
    assert sent[2] == {"role": "user", "content": "Tool result toolu_1: hello"}


# ---------------------------------------------------------------- system 多段拼接


def test_system_text_blocks_join_with_blank_line(
    client: TestClient, upstream: SimpleNamespace
) -> None:
    upstream.replies[:] = ["ok"]
    response = _send(
        client,
        [{"role": "user", "content": "hi"}],
        system=[
            {"type": "text", "text": "BLOCK-ONE"},
            {"type": "text", "text": "BLOCK-TWO"},
            {"type": "text", "text": "BLOCK-THREE"},
        ],
    )

    assert response.status_code == 200
    assert upstream.calls[-1].messages[0] == {
        "role": "system",
        "content": "BLOCK-ONE\n\nBLOCK-TWO\n\nBLOCK-THREE",
    }


def test_system_blocks_keep_blank_line_before_tool_prompt(
    client: TestClient, upstream: SimpleNamespace
) -> None:
    upstream.replies[:] = ["ok"]
    response = _send(
        client,
        [{"role": "user", "content": "hi"}],
        system=[{"type": "text", "text": "BLOCK-ONE"}],
        tools=[ANTHROPIC_SHELL_TOOL],
    )

    assert response.status_code == 200
    system_text = upstream.calls[-1].messages[0]["content"]
    assert system_text.startswith("BLOCK-ONE\n\nYou are behind")
    assert "AVAILABLE_TOOLS" in system_text
    assert "BLOCK-ONEYou are" not in system_text


# ---------------------------------------------------------------- 流式行为不变


def test_streaming_with_tool_result_history_keeps_event_order(
    client: TestClient, upstream: SimpleNamespace
) -> None:
    upstream.replies[:] = [["Hello", " world"]]
    response = _send(client, _history([{"type": "text", "text": "hello"}]), stream=True)

    assert response.status_code == 200
    events = _named_sse(response)
    assert [name for name, _ in events] == [
        "message_start",
        "content_block_start",
        "content_block_delta",
        "content_block_delta",
        "content_block_stop",
        "message_delta",
        "message_stop",
    ]
    streamed = "".join(
        payload["delta"]["text"]
        for name, payload in events
        if name == "content_block_delta" and payload["delta"]["type"] == "text_delta"
    )
    assert streamed == "Hello world"
    message_delta = next(payload for name, payload in events if name == "message_delta")
    assert message_delta["delta"]["stop_reason"] == "end_turn"
    assert upstream.calls[-1].messages[2] == {
        "role": "user",
        "content": "Tool result toolu_1: hello",
    }
