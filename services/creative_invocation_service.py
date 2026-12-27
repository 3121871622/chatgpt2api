"""Shared creative invocation helpers (P0).

The workshop endpoints keep doing their own payload preparation, content
filtering and ``LoggedCall`` construction.  This service owns the parts that
must be shared by all four entries: model/operation eligibility, the adapter
handler selected from that decision, and the owner-bound synthetic identity
used for wallet billing.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import HTTPException

from services.creative_adapters import get_adapter
from services.creative_catalog_service import CreativeCatalogService, creative_catalog_service


class CreativeInvocationService:
    def __init__(self, catalog_service: CreativeCatalogService | None = None) -> None:
        self._catalog_override = catalog_service

    @property
    def catalog_service(self) -> CreativeCatalogService:
        return self._catalog_override or creative_catalog_service

    def ensure_operation(self, user_id: str, operation: str, model: object) -> dict[str, Any]:
        """Return the resolved route or raise the catalog's user-readable error."""
        return self.catalog_service.resolve_for_invoke(user_id, operation, model)

    def handler_for(self, operation: str, *, protocol: str = "official") -> Callable[[dict[str, Any]], Any]:
        adapter = get_adapter(protocol)
        if adapter is None:
            raise HTTPException(
                status_code=422,
                detail={
                    "error": "该模型的接入协议尚未适配，暂不可用",
                    "code": "operation_not_supported",
                    "operation": operation,
                },
            )
        try:
            return adapter.handler_for(operation)
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail={
                    "error": "该模型不支持此操作",
                    "code": "operation_not_supported",
                    "operation": operation,
                },
            ) from exc

    @staticmethod
    def build_identity(user_id: str, *, name: str, operation: str = "") -> dict[str, Any]:
        """The cookie-session synthetic identity consumed by LoggedCall.

        ``id=""`` deliberately keeps this path out of per-API-key quota
        accounting; ``owner_user_id`` is the portal user and the only wallet
        that may be charged.  Never populate these fields from request data.
        """
        return {
            "id": "",
            "name": name,
            "role": "user",
            "owner_user_id": str(user_id),
            "model_limits": [],
            "quota_cents": 0,
        }


creative_invocation_service = CreativeInvocationService()

__all__ = ["CreativeInvocationService", "creative_invocation_service"]
