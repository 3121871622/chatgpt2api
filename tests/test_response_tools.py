from __future__ import annotations

import json

from services.protocol.openai_v1_response import (
    _tool_choice_required,
    collect_response,
    function_call_item,
    function_response_tools,
    tool_messages_from_input,
)

TOOLS = [{
    "type": "function",
    "name": "shell",
    "description": "run a shell command",
    "parameters": {
        "type": "object",
        "properties": {"command": {"type": "string"}},
        "required": ["command"],
    },
}]


def test_function_tools_are_converted_to_chat_shape() -> None:
    converted = function_response_tools({"tools": TOOLS})
    assert converted[0]["type"] == "function"
    assert converted[0]["function"]["name"] == "shell"
    assert converted[0]["function"]["parameters"]["required"] == ["command"]
    assert function_response_tools({"tools": [{"type": "web_search"}]}) == []


def test_tool_choice_mapping() -> None:
    assert _tool_choice_required("required") is True
    assert _tool_choice_required({"type": "function", "name": "shell"}) is True
    assert _tool_choice_required("auto") is False
    assert _tool_choice_required(None) is False


def test_function_call_and_output_become_bridge_history() -> None:
    messages = tool_messages_from_input(
        [
            {"role": "user", "content": "run pwd"},
            {
                "type": "function_call",
                "call_id": "call_1",
                "name": "shell",
                "arguments": "{\"command\":\"pwd\"}",
            },
            {
                "type": "function_call_output",
                "call_id": "call_1",
                "output": "/opt/qingmeng",
            },
        ],
        instructions="be a bridge",
        tools=TOOLS,
    )
    roles = [message["role"] for message in messages]
    assert roles[0] == "system"
    assert "assistant" in roles and "user" in roles
    assistant = next(message for message in messages if message["role"] == "assistant")
    assert "tool_calls" in str(assistant.get("content")) or "tool_calls" in (assistant.get("tool_calls") or [])
    joined = json.dumps(messages, ensure_ascii=False)
    assert "/opt/qingmeng" in joined
    # The tool contract must travel in the last user message, not system.
    assert any("AVAILABLE_TOOLS" in str(message.get("content")) for message in messages if message["role"] == "user")


def test_function_call_item_shape() -> None:
    item = function_call_item(
        {
            "id": "call_1",
            "function": {"name": "shell", "arguments": "{\"command\":\"pwd\"}"},
        }
    )
    assert item["type"] == "function_call"
    assert item["call_id"] == "call_1"
    assert item["name"] == "shell"
    assert json.loads(item["arguments"]) == {"command": "pwd"}


def test_collect_response_exposes_output_text() -> None:
    events = [{
        "type": "response.completed",
        "response": {
            "id": "resp_1",
            "output": [
                {
                    "id": "msg_1",
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": "hello"}],
                }
            ],
        },
    }]
    response = collect_response(events)
    assert response["output_text"] == "hello"
