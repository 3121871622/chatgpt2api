"""WS17：WS10 暴露的三处 Responses 协议缺陷的回归用例。

1. ``function_call_output.output`` 为内容块数组时抽取 ``input_text`` / ``output_text`` /
   ``text`` 文本，而不是 ``str(list)`` 的 Python repr；
2. 工具桥折叠数组内容时同样识别 ``input_text`` / ``output_text``；
3. ``/v1/responses`` 图片分支把 ``auto`` 和文本模型解析为默认图片模型 ``gpt-image-2``，
   不再以 ``unsupported image model`` 失败。

上游一律打桩（``stream_text_deltas`` / ``text_backend`` / 图片池），不发起任何真实请求。
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any, Iterator

import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from services.protocol import openai_v1_chat_complete as chat
from services.protocol import openai_v1_response as responses
from services.protocol.chat_completion_cache import chat_completion_cache
from services.protocol.conversation import ConversationRequest, ImageOutput
from services.protocol.openai_tool_bridge import to_upstream_messages
from services.protocol.openai_v1_response import (
    function_call_output_text,
    response_image_model,
    tool_messages_from_input,
)

TOKEN = "test-auth-key"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}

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

CHAT_SHELL_TOOL = {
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

TOOL_ARGUMENTS = '{"command": "git status"}'
TOOL_ENVELOPE = json.dumps(
    {"tool_calls": [{"name": "run_shell", "arguments": {"command": "git status"}}]}
)


class _StubBackend:
    """最小上游账号桩：只提供日志投影需要的 email。"""

    account_email = "ws17@example.com"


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

    for module in (chat, responses):
        monkeypatch.setattr(module, "stream_text_deltas", fake_stream_text_deltas)
        monkeypatch.setattr(module, "text_backend", _StubBackend)
    return SimpleNamespace(calls=calls, replies=replies)


# ---------------------------------------------------------------- function_call_output 数组


def test_function_call_output_array_text_is_extracted() -> None:
    messages = tool_messages_from_input(
        [
            {"role": "user", "content": "run ls"},
            {
                "type": "function_call",
                "call_id": "call_1",
                "name": "shell",
                "arguments": TOOL_ARGUMENTS,
            },
            {
                "type": "function_call_output",
                "call_id": "call_1",
                "output": [
                    {"type": "input_text", "text": "a.txt"},
                    {"type": "output_text", "text": "b.txt"},
                    {"type": "text", "text": "c.txt"},
                ],
            },
        ]
    )

    tool_message = messages[-1]
    assert tool_message["role"] == "tool"
    assert tool_message["tool_call_id"] == "call_1"
    assert tool_message["content"] == "a.txt\nb.txt\nc.txt"
    assert "input_text" not in str(tool_message["content"])
    assert "output_text" not in str(tool_message["content"])


def test_function_call_output_scalar_and_part_shapes() -> None:
    assert function_call_output_text("plain text") == "plain text"
    assert function_call_output_text({"type": "output_text", "text": "done"}) == "done"
    assert function_call_output_text({"type": "input_text", "text": "a.txt"}) == "a.txt"
    assert function_call_output_text(None) == ""
    assert function_call_output_text([]) == ""
    assert function_call_output_text(7) == "7"


def test_function_call_output_non_text_blocks_fall_back_to_json() -> None:
    output = [{"type": "input_image", "image_url": "https://example.test/a.png"}]

    text = function_call_output_text(output)

    # 不是 Python repr；无法抽取文本时用 JSON 保留结构。
    assert json.loads(text) == output
    assert text != str(output)


def test_responses_function_call_output_array_endpoint(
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
                    "arguments": TOOL_ARGUMENTS,
                },
                {
                    "type": "function_call_output",
                    "call_id": "call_1",
                    "output": [
                        {"type": "input_text", "text": "a.txt"},
                        {"type": "output_text", "text": "b.txt"},
                    ],
                },
            ],
            "tools": [CODEX_SHELL_TOOL],
        },
    )

    assert response.status_code == 200
    content = str(upstream.calls[-1].messages[-1]["content"])
    assert content.endswith("Tool result call_1:\na.txt\nb.txt")
    assert "{'type'" not in content


# ---------------------------------------------------------------- 工具桥数组折叠


def test_tool_bridge_folds_input_and_output_text_parts() -> None:
    messages = to_upstream_messages(
        [
            {"role": "user", "content": "run ls"},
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
            {
                "role": "tool",
                "tool_call_id": "call_1",
                "content": [
                    {"type": "input_text", "text": "a.txt"},
                    {"type": "output_text", "text": "b.txt"},
                ],
            },
        ],
        [CHAT_SHELL_TOOL],
    )

    tool_result = next(
        message for message in messages if str(message.get("content") or "").startswith("Tool result call_1:")
    )
    assert tool_result["role"] == "user"
    assert tool_result["content"] == "Tool result call_1:\na.txt\nb.txt"
    assert "input_text" not in tool_result["content"]
    assert "output_text" not in tool_result["content"]


def test_chat_tool_role_content_array_endpoint(
    client: TestClient, upstream: SimpleNamespace
) -> None:
    upstream.replies[:] = [TOOL_ENVELOPE]
    response = client.post(
        "/v1/chat/completions",
        headers=HEADERS,
        json={
            "model": "gpt-6",
            "messages": [
                {"role": "user", "content": "run git status"},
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
                {
                    "role": "tool",
                    "tool_call_id": "call_1",
                    "content": [
                        {"type": "input_text", "text": "a.txt"},
                        {"type": "output_text", "text": "b.txt"},
                    ],
                },
                {"role": "user", "content": "summarize"},
            ],
            "tools": [CHAT_SHELL_TOOL],
        },
    )

    assert response.status_code == 200
    sent = upstream.calls[-1].messages
    tool_result = next(
        message for message in sent if "Tool result call_1" in str(message.get("content") or "")
    )
    assert tool_result["content"] == "Tool result call_1:\na.txt\nb.txt"
    assert "input_text" not in str(tool_result["content"])
    assert "output_text" not in str(tool_result["content"])


# ---------------------------------------------------------------- 图片分支模型解析


def test_response_image_model_resolution() -> None:
    assert response_image_model("auto") == "gpt-image-2"
    assert response_image_model("AUTO") == "gpt-image-2"
    assert response_image_model("") == "gpt-image-2"
    assert response_image_model(None) == "gpt-image-2"
    # 文本模型也回落到默认图片模型，而不是以 unsupported image model 失败。
    assert response_image_model("gpt-6") == "gpt-image-2"
    assert response_image_model("gpt-image-2.5") == "gpt-image-2.5"


@pytest.mark.parametrize("requested", ["auto", "gpt-6"])
def test_responses_image_branch_resolves_default_image_model(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    requested: str,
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

    monkeypatch.setattr(responses, "stream_image_outputs_with_pool", fake_image_outputs)
    response = client.post(
        "/v1/responses",
        headers=HEADERS,
        json={
            "model": requested,
            "input": "draw a cat",
            "tools": [{"type": "image_generation"}],
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert seen_models == ["gpt-image-2"]
    assert payload["model"] == "gpt-image-2"
    assert payload["output"][0]["type"] == "image_generation_call"
    assert payload["output"][0]["result"] == "aGVsbG8="
