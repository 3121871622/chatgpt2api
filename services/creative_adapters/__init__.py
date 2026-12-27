"""Creative upstream-adapter registry (P0: official pool only)."""
from __future__ import annotations

from typing import Any

from services.creative_adapters.official import OfficialCreativeAdapter

_ADAPTERS: dict[str, Any] = {
    "official": OfficialCreativeAdapter(),
}


def get_adapter(protocol: object) -> Any | None:
    """Return the adapter implementing *protocol*, or None when not adapted yet."""
    return _ADAPTERS.get(str(protocol or "").strip().lower())


def adapter_operations(protocol: object) -> frozenset[str]:
    """Operations this protocol can actually execute on creative endpoints."""
    adapter = get_adapter(protocol)
    return frozenset(adapter.operations) if adapter is not None else frozenset()


__all__ = ["adapter_operations", "get_adapter"]
