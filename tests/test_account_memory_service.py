import base64
import json

from services import account_memory_service as memory_module
from services.account_memory_service import AccountMemoryService


def _jwt() -> str:
    payload = {
        "https://api.openai.com/auth": {
            "chatgpt_account_id": "acct-test-1",
        }
    }
    encoded = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return f"header.{encoded}.signature"


class _FakeBackend:
    def __init__(self) -> None:
        self.flags = {
            "m3m": True,
            "sunshine": True,
            "moonshine": True,
            "m3m_opted_out": False,
        }
        self.calls: list[tuple[str, bool]] = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get_account_user_settings(self, account_id=""):
        return {"settings": dict(self.flags)}

    def set_account_user_setting(self, feature, value, account_id=""):
        self.calls.append((feature, value))
        if feature == "m3m":
            self.flags.update(m3m=bool(value), sunshine=bool(value), moonshine=bool(value))
        return {feature: value}

    def get_account_memories(self, account_id=""):
        return {"memories": [{"id": "m1"}] if getattr(self, "has_memories", True) else []}

    def clear_account_memories(self, account_id=""):
        self.has_memories = False
        return {"status": "ok"}

    def delete_account_memory(self, memory_id, account_id=""):
        self.has_memories = False
        return {"status": "ok"}


def test_disable_one_turns_m3m_off_and_persists(monkeypatch):
    backend = _FakeBackend()
    marked: dict = {}
    monkeypatch.setattr(memory_module, "OpenAIBackendAPI", lambda token: backend)
    monkeypatch.setattr(
        memory_module.account_service,
        "get_account",
        lambda token: {"access_token": token},
    )
    monkeypatch.setattr(
        memory_module.account_service,
        "mark_memory_state",
        lambda token, **kwargs: marked.update(kwargs),
    )
    monkeypatch.setattr(memory_module, "account_processing_slot", lambda: _NullSlot())

    result = AccountMemoryService().disable_one(_jwt())

    assert result["status"] == "disabled"
    assert backend.calls == [("m3m", False)]
    assert marked["success"] is True


def test_enable_one_turns_m3m_on(monkeypatch):
    backend = _FakeBackend()
    backend.flags.update(m3m=False, sunshine=False, moonshine=False)
    marked: dict = {}
    monkeypatch.setattr(memory_module, "OpenAIBackendAPI", lambda token: backend)
    monkeypatch.setattr(
        memory_module.account_service,
        "get_account",
        lambda token: {"access_token": token, "memory_state": "disabled"},
    )
    monkeypatch.setattr(
        memory_module.account_service,
        "mark_memory_state",
        lambda token, **kwargs: marked.update(kwargs),
    )
    monkeypatch.setattr(memory_module, "account_processing_slot", lambda: _NullSlot())

    result = AccountMemoryService().enable_one(_jwt())

    assert result["status"] == "enabled"
    assert backend.calls == [("m3m", True)]
    assert marked["state"] == "enabled"


def test_clear_one_deletes_memories(monkeypatch):
    backend = _FakeBackend()
    marked: dict = {}
    monkeypatch.setattr(memory_module, "OpenAIBackendAPI", lambda token: backend)
    monkeypatch.setattr(
        memory_module.account_service,
        "get_account",
        lambda token: {"access_token": token},
    )
    monkeypatch.setattr(
        memory_module.account_service,
        "mark_memory_state",
        lambda token, **kwargs: marked.update(kwargs),
    )
    monkeypatch.setattr(memory_module, "account_processing_slot", lambda: _NullSlot())

    result = AccountMemoryService().clear_one(_jwt())

    assert result["status"] == "cleared"
    assert marked["state"] == "cleared"


def test_disable_one_skips_already_disabled(monkeypatch):
    monkeypatch.setattr(
        memory_module.account_service,
        "get_account",
        lambda token: {
            "access_token": token,
            "memory_disabled_at": "2026-11-07T00:00:00+00:00",
            "memory_disable_result": "disabled",
        },
    )
    result = AccountMemoryService().disable_one(_jwt())
    assert result["status"] == "skipped"


class _NullSlot:
    def __enter__(self):
        return None

    def __exit__(self, *args):
        return False
