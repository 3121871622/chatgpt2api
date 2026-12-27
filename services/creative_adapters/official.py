"""Official-pool creative adapter (P0).

The official route does not call an external HTTP endpoint.  It delegates to
the existing built-in handlers so account-pool switching, content handling and
billing stay exactly as they were.  Only protocols with a registered adapter
may be returned as callable by the creative catalog.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from services.protocol.openai_v1_chat_complete import handle as chat_complete_handle
from services.protocol.openai_v1_image_edit import handle as image_edit_handle
from services.protocol.openai_v1_image_generations import handle as image_generation_handle


class OfficialCreativeAdapter:
    protocol = "official"
    operations = frozenset({"chat.complete", "image.generate", "image.edit"})

    def is_ready(self, channel: dict[str, Any] | None) -> bool:
        return True

    def handler_for(
        self, operation: str, *, channel: dict[str, Any] | None = None
    ) -> Callable[[dict[str, Any]], Any]:
        if operation == "image.generate":
            return image_generation_handle
        if operation == "image.edit":
            return image_edit_handle
        if operation == "chat.complete":
            return chat_complete_handle
        raise ValueError(f"official adapter does not support operation: {operation}")
