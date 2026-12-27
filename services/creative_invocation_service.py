"""Shared creative invocation helpers (P0 + P1).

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

    def handler_for(
        self,
        operation: str,
        *,
        protocol: str = "official",
        channel_id: int | str | None = None,
    ) -> Callable[[dict[str, Any]], Any]:
        """Return a synchronous handler bound to the selected channel.

        Official routes keep using the in-process handlers and ignore the
        channel record.  For HTTP adapters the server-side-only channel
        execution config (including the decrypted API key) is loaded here and
        captured by the returned closure; it is never exposed in a response,
        a log record or an exception.
        """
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

        channel: dict[str, Any] | None = None
        if str(protocol or "").strip().lower() != "official":
            if channel_id in (None, ""):
                raise HTTPException(
                    status_code=409,
                    detail={"error": "该模型暂无可用渠道", "code": "model_not_available"},
                )
            try:
                channel_number = int(channel_id)
            except (TypeError, ValueError):
                raise HTTPException(
                    status_code=409,
                    detail={"error": "该模型暂无可用渠道", "code": "model_not_available"},
                ) from None
            channel = self.catalog_service._channels().get_channel_execution_config(channel_number)
            if (
                not channel
                or channel.get("enabled") is not True
                or str(channel.get("protocol") or "").strip().lower() != str(protocol or "").strip().lower()
            ):
                raise HTTPException(
                    status_code=409,
                    detail={"error": "该模型暂无可用渠道", "code": "model_not_available"},
                )
        try:
            return adapter.handler_for(operation, channel=channel)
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
    def attach_route_metadata(call: Any, decision: dict[str, Any]) -> None:
        """Record which channel was selected without persisting any secret."""
        metadata = getattr(call, "trace_metadata", None)
        if not isinstance(metadata, dict):
            return
        route = {
            key: decision.get(key)
            for key in ("channel_id", "channel_name", "protocol", "operation", "model")
            if decision.get(key) not in (None, "")
        }
        if route:
            metadata["creative_route"] = route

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
