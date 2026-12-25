"""WS10 协议面回归：``/v1/chat/completions``、``/v1/responses``、``/v1/messages``。

上游一律打桩（``stream_text_deltas`` / ``text_backend`` / 图片池），不发起任何真实请求。
覆盖 Codex 风格客户端依赖的协议面：工具调用、tool/function 历史折叠、连续对话、流式事件
顺序、端点与模型强校验，以及长历史压缩预算（60 条 / 6 万字符）。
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
from services.protocol import openai_v1_image_generations as image_generations
from services.protocol import openai_v1_response as responses
from services.protocol.chat_completion_cache import chat_completion_cache
from services.protocol.conversation import ConversationRequest, ImageOutput
from services.protocol.history import (
    DEFAULT_MAX_CHARS,
    DEFAULT_MAX_MESSAGES,
    compact_history,
)

TOKEN = "test-auth-key"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}

SHELL_TOOL = {
    "type": "function",
    "function": {
        "name": "run_shell",
        "description": "Run a shell command",
        "parameters": {
            "type": "object",
            "properties": {"command": {"type": "string"}},
            "required": ["command"],
        },
    },
}

# Responses 的 tools 是扁平结构（Codex 就是这么发的），不是 chat 的 {"function": {...}}。
CODEX_SHELL_TOOL = {
    "type": "function",
    "name": "shell",
    "description": "Run a shell command",
    "parameters": {
        "type": "object",
        "properties": {"command": {"type": "string"}},
        "required": ["command"],
    },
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

TOOL_ARGUMENTS = '{"command": "git status"}'
TOOL_ENVELOPE = json.dumps({"tool_calls": [{"name": "run_shell", "arguments": {"command": "git status"}}]})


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
    """把文本上游换成可编排的桩，并记录每次 ConversationRequest。

    ``replies`` 里放字符串表示「整轮只有一个增量」，放列表表示多段流式增量。
    """
    calls: list[ConversationRequest] = []
    replies: list[Any] = ["ok"]

    def fake_stream_text_deltas(backend: object, request: ConversationRequest) -> Iterator[str]:
        calls.append(request)
        reply = replies[min(len(calls) - 1, len(replies) - 1)]
        return iter(reply if isinstance(reply, list) else [reply])

    for module in (chat, responses):
        monkeypatch.setattr(module, "stream_text_deltas", fake_stream_text_deltas)
    for module in (chat, responses, anthropic):
        monkeypatch.setattr(module, "text_backend", _StubBackend)
    return SimpleNamespace(calls=calls, replies=replies)


def _sse_payloads(response: Any) -> list[dict[str, Any]]:
    """解析 OpenAI 风格 SSE（只有 data 行）为事件列表。"""
    payloads: list[dict[str, Any]] = []
    for block in response.text.split("\n\n"):
        lines = [line for line in block.splitlines() if line.startswith("data: ")]
        if not lines:
            continue
        raw = "\n".join(line[len("data: "):] for line in lines)
        if not raw.strip() or raw.strip() == "[DONE]":
            continue
        payloads.append(json.loads(raw))
    return payloads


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


# ---------------------------------------------------------------- chat completions


def test_chat_completion_returns_tool_calls(client: TestClient, upstream: SimpleNamespace) -> None:
    upstream.replies[:] = [TOOL_ENVELOPE]
    response = client.post(
        "/v1/chat/completions",
        headers=HEADERS,
        json={
            "model": "gpt-6",
            "messages": [{"role": "user", "content": "git status"}],
            "tools": [SHELL_TOOL],
        },
    )

    assert response.status_code == 200
    choice = response.json()["choices"][0]
    assert choice["finish_reason"] == "tool_calls"
    assert choice["message"]["content"] is None
    call = choice["message"]["tool_calls"][0]
    assert call["type"] == "function"
    assert call["id"]
    assert call["function"]["name"] == "run_shell"
    assert json.loads(call["function"]["arguments"]) == {"command": "git status"}

    # 上游没有原生 tool 通道：历史里只能出现折叠后的纯文本契约。
    sent = upstream.calls[-1].messages
    assert all(message["role"] not in {"tool", "function"} for message in sent)
    assert "AVAILABLE_TOOLS" in str(sent[-1]["content"])


def test_chat_completion_streams_tool_calls(client: TestClient, upstream: SimpleNamespace) -> None:
    upstream.replies[:] = [TOOL_ENVELOPE]
    response = client.post(
        "/v1/chat/completions",
        headers=HEADERS,
        json={
            "model": "gpt-6",
            "messages": [{"role": "user", "content": "git status"}],
            "tools": [SHELL_TOOL],
            "stream": True,
        },
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    chunks = _sse_payloads(response)
    deltas = [
        item
        for chunk in chunks
        for item in (chunk["choices"][0]["delta"].get("tool_calls") or [])
    ]
    assert deltas[0]["function"]["name"] == "run_shell"
    assert deltas[0]["id"]
    arguments = "".join(str(item.get("function", {}).get("arguments") or "") for item in deltas)
    assert json.loads(arguments) == {"command": "git status"}
    assert chunks[-1]["choices"][0]["finish_reason"] == "tool_calls"


def test_chat_completion_folds_tool_role_history(client: TestClient, upstream: SimpleNamespace) -> None:
    upstream.replies[:] = ["Done."]
    response = client.post(
        "/v1/chat/completions",
        headers=HEADERS,
        json={
            "model": "gpt-6",
            "messages": [
                {"role": "user", "content": "git status"},
                {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {"name": "run_shell", "arguments": TOOL_ARGUMENTS},
                        }
                    ],
                },
                {"role": "tool", "tool_call_id": "call_1", "content": " M CHANGELOG.md"},
                {"role": "user", "content": "summarize"},
            ],
            "tools": [SHELL_TOOL],
        },
    )

    assert response.status_code == 200
    assert response.json()["choices"][0]["message"]["content"] == "Done."

    sent = upstream.calls[-1].messages
    roles = [message["role"] for message in sent]
    assert "tool" not in roles and "function" not in roles
    assert roles[0] == "user" and roles[-1] == "user"

    assistant_text = next(str(m["content"]) for m in sent if m["role"] == "assistant")
    assert "run_shell" in assistant_text and "git status" in assistant_text
    tool_result = next(str(m["content"]) for m in sent if "Tool result call_1" in str(m["content"]))
    assert "M CHANGELOG.md" in tool_result
    # 工具契约必须挂在最后一条 user 上（网页后端只稳定遵循 user 轮次）。
    assert "AVAILABLE_TOOLS" in str(sent[-1]["content"])
    assert "summarize" in str(sent[-1]["content"])


def test_chat_completion_keeps_multi_turn_history(client: TestClient, upstream: SimpleNamespace) -> None:
    upstream.replies[:] = ["first answer", "second answer"]

    first = client.post(
        "/v1/chat/completions",
        headers=HEADERS,
        json={"model": "gpt-6", "messages": [{"role": "user", "content": "turn one"}]},
    )
    assert first.status_code == 200
    assert first.json()["choices"][0]["message"]["content"] == "first answer"

    second = client.post(
        "/v1/chat/completions",
        headers=HEADERS,
        json={
            "model": "gpt-6",
            "messages": [
                {"role": "user", "content": "turn one"},
                {"role": "assistant", "content": "first answer"},
                {"role": "user", "content": "turn two"},
            ],
        },
    )
    assert second.status_code == 200
    assert second.json()["choices"][0]["message"]["content"] == "second answer"
    assert [(m["role"], m["content"]) for m in upstream.calls[-1].messages] == [
        ("user", "turn one"),
        ("assistant", "first answer"),
        ("user", "turn two"),
    ]


def test_chat_completion_auto_model_defaults(client: TestClient, upstream: SimpleNamespace) -> None:
    upstream.replies[:] = ["PONG", ["PONG", "!"]]

    response = client.post(
        "/v1/chat/completions",
        headers=HEADERS,
        json={"messages": [{"role": "user", "content": "ping"}]},
    )
    assert response.status_code == 200
    assert response.json()["model"] == "auto"
    assert upstream.calls[-1].model == "auto"

    streamed = client.post(
        "/v1/chat/completions",
        headers=HEADERS,
        json={"messages": [{"role": "user", "content": "ping again"}], "stream": True},
    )
    assert streamed.status_code == 200
    chunks = _sse_payloads(streamed)
    assert {chunk["model"] for chunk in chunks} == {"auto"}
    assert chunks[-1]["choices"][0]["finish_reason"] == "stop"
    assert chat.collect_chat_content(chunks) == "PONG!"


# ---------------------------------------------------------------- responses


def test_responses_codex_request_returns_function_call(
    client: TestClient, upstream: SimpleNamespace
) -> None:
    upstream.replies[:] = [TOOL_ENVELOPE]
    response = client.post(
        "/v1/responses",
        headers=HEADERS,
        json={
            "model": "gpt-6",
            "instructions": "You are Codex, a coding agent.",
            "input": [{"role": "user", "content": [{"type": "input_text", "text": "run git status"}]}],
            "tools": [CODEX_SHELL_TOOL],
            "tool_choice": "auto",
            "reasoning": {"effort": "medium"},
            "store": False,
            "include": ["reasoning.encrypted_content"],
            "parallel_tool_calls": False,
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["object"] == "response"
    assert payload["status"] == "completed"
    assert payload["id"].startswith("resp_")
    assert payload["output_text"] == ""
    item = payload["output"][0]
    assert item["type"] == "function_call"
    assert item["name"] == "shell"
    assert item["call_id"]
    assert json.loads(item["arguments"]) == {"command": "git status"}

    request = upstream.calls[-1]
    assert request.model == "gpt-6"
    assert request.thinking_effort == "medium"
    assert request.messages[0] == {"role": "system", "content": "You are Codex, a coding agent."}
    last_user = str(request.messages[-1]["content"])
    assert "AVAILABLE_TOOLS" in last_user
    assert "run git status" in last_user


def test_responses_stream_event_order(client: TestClient, upstream: SimpleNamespace) -> None:
    upstream.replies[:] = [["Hello", " world"]]
    response = client.post(
        "/v1/responses",
        headers=HEADERS,
        json={"model": "gpt-6", "input": "hi", "instructions": "be brief", "stream": True},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = _sse_payloads(response)
    assert [event["type"] for event in events] == [
        "response.created",
        "response.output_item.added",
        "response.output_text.delta",
        "response.output_text.delta",
        "response.output_text.done",
        "response.output_item.done",
        "response.completed",
    ]
    deltas = "".join(event["delta"] for event in events if event["type"] == "response.output_text.delta")
    assert deltas == "Hello world"
    done = next(event for event in events if event["type"] == "response.output_text.done")
    assert done["text"] == "Hello world"
    completed = events[-1]["response"]
    assert completed["output"][0]["content"][0]["text"] == "Hello world"


def test_responses_tool_stream_event_order(client: TestClient, upstream: SimpleNamespace) -> None:
    upstream.replies[:] = [TOOL_ENVELOPE]
    response = client.post(
        "/v1/responses",
        headers=HEADERS,
        json={
            "model": "gpt-6",
            "input": "run git status",
            "stream": True,
            "tools": [CODEX_SHELL_TOOL],
        },
    )

    assert response.status_code == 200
    events = _sse_payloads(response)
    assert [event["type"] for event in events] == [
        "response.created",
        "response.output_item.added",
        "response.function_call_arguments.delta",
        "response.output_item.done",
        "response.completed",
    ]
    added = events[1]["item"]
    assert added["type"] == "function_call"
    assert added["status"] == "in_progress"
    assert added["arguments"] == ""
    assert json.loads(events[2]["delta"]) == {"command": "git status"}
    done = events[3]["item"]
    assert done["status"] == "completed"
    assert done["call_id"] == added["call_id"]
    assert json.loads(done["arguments"]) == {"command": "git status"}
    assert events[-1]["response"]["output"][0]["type"] == "function_call"


# ---------------------------------------------------------------- messages


def test_messages_tool_use_block(client: TestClient, upstream: SimpleNamespace) -> None:
    upstream.replies[:] = [TOOL_ENVELOPE]
    response = client.post(
        "/v1/messages",
        headers=HEADERS,
        json={
            "model": "gpt-6",
            "max_tokens": 1024,
            "system": "You are a coding agent.",
            "messages": [{"role": "user", "content": "run git status"}],
            "tools": [ANTHROPIC_SHELL_TOOL],
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["type"] == "message"
    assert payload["role"] == "assistant"
    assert payload["stop_reason"] == "tool_use"
    block = payload["content"][-1]
    assert block["type"] == "tool_use"
    assert block["name"] == "run_shell"
    assert block["input"] == {"command": "git status"}
    assert payload["usage"]["input_tokens"] > 0

    system_text = str(upstream.calls[-1].messages[0]["content"])
    assert "You are a coding agent." in system_text
    assert "AVAILABLE_TOOLS" in system_text


def test_messages_tool_use_and_tool_result_history(
    client: TestClient, upstream: SimpleNamespace
) -> None:
    upstream.replies[:] = ["ok"]
    response = client.post(
        "/v1/messages",
        headers=HEADERS,
        json={
            "model": "gpt-6",
            "max_tokens": 64,
            "messages": [
                {"role": "user", "content": "read a.txt"},
                {
                    "role": "assistant",
                    "content": [
                        {"type": "tool_use", "id": "toolu_1", "name": "read", "input": {"file_path": "a.txt"}}
                    ],
                },
                {
                    "role": "user",
                    "content": [{"type": "tool_result", "tool_use_id": "toolu_1", "content": "hello"}],
                },
            ],
        },
    )

    assert response.status_code == 200
    assert response.json()["stop_reason"] == "end_turn"
    sent = upstream.calls[-1].messages
    assert all(isinstance(message["content"], str) for message in sent)
    assert json.loads(sent[1]["content"]) == {
        "tool_calls": [{"name": "read", "arguments": {"file_path": "a.txt"}}]
    }
    assert sent[2] == {"role": "user", "content": "Tool result toolu_1: hello"}


def test_messages_system_prompt_is_injected(client: TestClient, upstream: SimpleNamespace) -> None:
    upstream.replies[:] = ["ok"]
    response = client.post(
        "/v1/messages",
        headers=HEADERS,
        json={
            "model": "gpt-6",
            "max_tokens": 16,
            "system": "SYSTEM-MARKER",
            "messages": [{"role": "user", "content": "hi"}],
        },
    )

    assert response.status_code == 200
    sent = upstream.calls[-1].messages
    assert sent[0] == {"role": "system", "content": "SYSTEM-MARKER"}
    assert sent[1] == {"role": "user", "content": "hi"}


def test_messages_stream_event_order(client: TestClient, upstream: SimpleNamespace) -> None:
    upstream.replies[:] = [["Hello", " world"]]
    response = client.post(
        "/v1/messages",
        headers=HEADERS,
        json={
            "model": "gpt-6",
            "max_tokens": 16,
            "messages": [{"role": "user", "content": "hi"}],
            "stream": True,
        },
    )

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


def test_messages_stream_tool_use(client: TestClient, upstream: SimpleNamespace) -> None:
    upstream.replies[:] = [TOOL_ENVELOPE]
    response = client.post(
        "/v1/messages",
        headers=HEADERS,
        json={
            "model": "gpt-6",
            "max_tokens": 16,
            "messages": [{"role": "user", "content": "run git status"}],
            "tools": [ANTHROPIC_SHELL_TOOL],
            "stream": True,
        },
    )

    assert response.status_code == 200
    events = _named_sse(response)
    assert [name for name, _ in events] == [
        "message_start",
        "content_block_start",
        "content_block_delta",
        "content_block_stop",
        "message_delta",
        "message_stop",
    ]
    start = events[1][1]["content_block"]
    assert start["type"] == "tool_use"
    assert start["name"] == "run_shell"
    delta = events[2][1]["delta"]
    assert delta["type"] == "input_json_delta"
    assert json.loads(delta["partial_json"]) == {"command": "git status"}
    assert events[-2][1]["delta"]["stop_reason"] == "tool_use"


# ---------------------------------------------------------------- 端点-模型强校验


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        (
            "/v1/chat/completions",
            {"model": "gpt-image-2", "messages": [{"role": "user", "content": "hi"}]},
        ),
        ("/v1/responses", {"model": "gpt-image-2", "input": "hi"}),
    ],
)
def test_image_model_on_openai_text_endpoints_is_rejected(
    client: TestClient, path: str, payload: dict[str, Any]
) -> None:
    response = client.post(path, headers=HEADERS, json=payload)

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "model_endpoint_mismatch"
    assert error["type"] == "invalid_request_error"
    assert "gpt-image-2" in error["message"]


def test_image_model_on_messages_is_rejected(client: TestClient) -> None:
    response = client.post(
        "/v1/messages",
        headers=HEADERS,
        json={"model": "gpt-image-2", "max_tokens": 16, "messages": [{"role": "user", "content": "hi"}]},
    )

    assert response.status_code == 400
    payload = response.json()
    assert payload["type"] == "error"
    assert payload["error"]["type"] == "invalid_request_error"
    assert "gpt-image-2" in payload["error"]["message"]


def test_text_model_on_image_endpoint_is_rejected(client: TestClient) -> None:
    response = client.post(
        "/v1/images/generations",
        headers=HEADERS,
        json={"model": "gpt-6", "prompt": "a cat"},
    )

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "unsupported_model"
    assert error["type"] == "invalid_request_error"
    assert "gpt-image-2" in error["message"]


@pytest.mark.parametrize(
    ("requested", "expected"),
    [("auto", "gpt-image-2"), ("gpt-image-2.5", "gpt-image-2.5")],
)
def test_image_endpoint_normalizes_model(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    requested: str,
    expected: str,
) -> None:
    seen_models: list[str] = []

    def fake_image_outputs(request: ConversationRequest) -> Iterator[ImageOutput]:
        seen_models.append(request.model)
        yield ImageOutput(
            kind="result",
            model=request.model,
            index=0,
            total=1,
            data=[{"b64_json": "aGVsbG8="}],
        )

    monkeypatch.setattr(image_generations, "stream_image_outputs_with_pool", fake_image_outputs)
    response = client.post(
        "/v1/images/generations",
        headers=HEADERS,
        json={"model": requested, "prompt": "a cat"},
    )

    assert response.status_code == 200
    assert seen_models == [expected]
    assert response.json()["data"][0]["b64_json"] == "aGVsbG8="


# ---------------------------------------------------------------- 长历史压缩


def test_long_history_is_compacted_to_message_limit(
    client: TestClient, upstream: SimpleNamespace
) -> None:
    upstream.replies[:] = ["ok"]
    messages = [
        {"role": "user" if index % 2 == 0 else "assistant", "content": f"m{index:03d}"}
        for index in range(70)
    ]

    response = client.post(
        "/v1/chat/completions",
        headers=HEADERS,
        json={"model": "gpt-6", "messages": messages},
    )

    assert response.status_code == 200
    sent = upstream.calls[-1].messages
    assert DEFAULT_MAX_MESSAGES == 60
    assert len(sent) == DEFAULT_MAX_MESSAGES
    assert [message["content"] for message in sent] == [f"m{index:03d}" for index in range(10, 70)]


def test_long_history_is_compacted_to_char_budget(
    client: TestClient, upstream: SimpleNamespace
) -> None:
    upstream.replies[:] = ["ok"]
    messages = [
        {
            "role": "user" if index % 2 == 0 else "assistant",
            "content": f"L{index:03d}-" + "x" * 1200,
        }
        for index in range(70)
    ]

    response = client.post(
        "/v1/chat/completions",
        headers=HEADERS,
        json={"model": "gpt-6", "messages": messages},
    )

    assert response.status_code == 200
    sent = upstream.calls[-1].messages
    assert DEFAULT_MAX_CHARS == 60_000
    assert sum(len(str(message["content"])) for message in sent) <= DEFAULT_MAX_CHARS
    assert len(sent) < DEFAULT_MAX_MESSAGES  # 字符预算比条数预算更早触发
    assert sent[-1]["content"] == messages[-1]["content"]
    # 保留的是一段连续的最近历史，不是随机抽样。
    assert [message["content"][:5] for message in sent] == [
        f"L{index:03d}-" for index in range(70 - len(sent), 70)
    ]


def test_compact_history_keeps_system_and_latest_turns() -> None:
    messages = [{"role": "system", "content": "SYS"}] + [
        {"role": "user", "content": f"m{index:03d}"} for index in range(70)
    ]

    compacted = compact_history(messages)

    assert compacted[0] == {"role": "system", "content": "SYS"}
    assert len(compacted) == DEFAULT_MAX_MESSAGES + 1
    assert compacted[1]["content"] == "m010"
    assert compacted[-1]["content"] == "m069"


# WS16 修复后保留为普通回归用例（原 strict xfail 标记已移除）。
def test_messages_tool_result_block_array_keeps_text(
    client: TestClient, upstream: SimpleNamespace
) -> None:
    upstream.replies[:] = ["ok"]
    response = client.post(
        "/v1/messages",
        headers=HEADERS,
        json={
            "model": "gpt-6",
            "max_tokens": 64,
            "messages": [
                {"role": "user", "content": "read a.txt"},
                {
                    "role": "assistant",
                    "content": [
                        {"type": "tool_use", "id": "toolu_1", "name": "read", "input": {"file_path": "a.txt"}}
                    ],
                },
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": "toolu_1",
                            "content": [{"type": "text", "text": "hello"}],
                        }
                    ],
                },
            ],
        },
    )

    assert response.status_code == 200
    sent = upstream.calls[-1].messages
    assert sent[2] == {"role": "user", "content": "Tool result toolu_1: hello"}


# WS17 修复后保留为普通回归用例（原 strict xfail 标记已移除）。
def test_responses_function_call_output_array_is_folded(
    client: TestClient, upstream: SimpleNamespace
) -> None:
    upstream.replies[:] = ["ok"]
    response = client.post(
        "/v1/responses",
        headers=HEADERS,
        json={
            "model": "gpt-6",
            "input": [
                {"role": "user", "content": "run ls"},
                {
                    "type": "function_call",
                    "call_id": "call_1",
                    "name": "shell",
                    "arguments": '{"command":"ls"}',
                },
                {
                    "type": "function_call_output",
                    "call_id": "call_1",
                    "output": [{"type": "input_text", "text": "a.txt"}],
                },
            ],
            "tools": [CODEX_SHELL_TOOL],
        },
    )

    assert response.status_code == 200
    sent = upstream.calls[-1].messages
    # 契约要求把 input_text 数组折成纯文本工具结果；不再是 str(list) 的 Python repr。
    assert str(sent[-1]["content"]).endswith("Tool result call_1:\na.txt")
