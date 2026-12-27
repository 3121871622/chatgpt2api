"""Creative upstream-adapter registry (P1: official pool + OpenAI-compatible HTTP)."""
from __future__ import annotations

from typing import Any

from services.creative_adapters.official import OfficialCreativeAdapter
from services.creative_adapters.openai_compat import OpenAICompatAdapter

_ADAPTERS: dict[str, Any] = {
    "official": OfficialCreativeAdapter(),
    "openai": OpenAICompatAdapter(),
}


def get_adapter(protocol: object) -> Any | None:
    """Return the adapter implementing *protocol*, or None when not adapted yet."""
    return _ADAPTERS.get(str(protocol or "").strip().lower())


def adapter_operations(protocol: object) -> frozenset[str]:
    """Operations this protocol can actually execute on creative endpoints."""
    adapter = get_adapter(protocol)
    return frozenset(adapter.operations) if adapter is not None else frozenset()


def adapter_is_ready(protocol: object, channel: dict[str, Any] | None) -> bool:
    """Whether *channel* has the prerequisites for its registered adapter.

    Official routes need no credentials or base URL.  HTTP adapters must have
    a usable base URL and a configured API key.  A missing adapter is never
    ready, so the catalog never advertises a model it cannot dispatch.
    """
    adapter = get_adapter(protocol)
    if adapter is None:
        return False
    checker = getattr(adapter, "is_ready", None)
    if checker is None:
        return True
    try:
        return bool(checker(channel))
    except Exception:
        return False


__all__ = ["adapter_is_ready", "adapter_operations", "get_adapter"]
