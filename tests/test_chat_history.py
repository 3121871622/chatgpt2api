from __future__ import annotations

from services.protocol.history import compact_history, prepare_chat_history


def _msg(role: str, content: str) -> dict:
    return {"role": role, "content": content}


def test_compact_keeps_system_and_recent_turns() -> None:
    messages = [_msg("system", "sys")] + [
        _msg("user" if index % 2 == 0 else "assistant", f"m{index}") for index in range(20)
    ]
    compacted = compact_history(messages, max_messages=6)
    assert compacted[0] == _msg("system", "sys")
    assert len(compacted) == 7  # system + last 6
    assert compacted[-1]["content"] == "m19"


def test_compact_respects_char_budget() -> None:
    messages = [_msg("user", "x" * 500), _msg("assistant", "y" * 500), _msg("user", "z" * 500)]
    compacted = compact_history(messages, max_messages=10, max_chars=1200)
    total = sum(len(str(item["content"])) for item in compacted)
    assert total <= 1200
    assert compacted[-1]["content"].startswith("z")


def test_prepare_converts_tool_history() -> None:
    prepared = prepare_chat_history([
        _msg("assistant", "调用前"),
        {"role": "tool", "tool_call_id": "c1", "content": "结果"},
        _msg("user", "继续"),
    ])
    assert all(item["role"] in {"system", "user", "assistant"} for item in prepared)
    assert any("【工具结果" in str(item["content"]) for item in prepared)
