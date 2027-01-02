"""Creative catalog and invocation eligibility for cookie-authenticated users.

The registered adapters are the official pool and OpenAI-compatible HTTP
channels (P1).  A model is callable for an operation when all of the
following hold:

* its price row exists and is enabled;
* the current user's group is allowed to use the model;
* an enabled channel bound to that group lists the model, the channel
  capability covers the operation, a registered adapter implements it and the
  channel has what that adapter needs (base URL + API key for HTTP channels);
* the model kind and its price unit match the operation's family.

The catalog returns callable items only.  Each item still carries
``callable`` / ``unavailable_reason`` so consumers can use one stable shape
when later phases expose pending items.  Protocols without an adapter or a
misconfigured HTTP channel never appear as callable.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable

from fastapi import HTTPException

from services.creative_adapters import adapter_is_ready, adapter_operations
import services.model_channel_service as channel_module
import services.model_profile_service as profile_module
import services.user_billing_service as billing_module

CHAT_COMPLETE = "chat.complete"
IMAGE_GENERATE = "image.generate"
IMAGE_EDIT = "image.edit"

OPERATIONS: tuple[str, ...] = (CHAT_COMPLETE, IMAGE_GENERATE, IMAGE_EDIT)

REQUIRED_CHANNEL_CAP: dict[str, str] = {
    CHAT_COMPLETE: "text",
    IMAGE_GENERATE: "image",
    IMAGE_EDIT: "image_edit",
}

UNIT_FOR_OPERATION: dict[str, str] = {
    CHAT_COMPLETE: "token",
    IMAGE_GENERATE: "image",
    IMAGE_EDIT: "image",
}

MODEL_KINDS_FOR_OPERATION: dict[str, frozenset[str]] = {
    CHAT_COMPLETE: frozenset({"chat"}),
    IMAGE_GENERATE: frozenset({"image"}),
    IMAGE_EDIT: frozenset({"image"}),
}


class CreativeCatalogError(HTTPException):
    """HTTP error with the portal-friendly ``detail.error`` + ``detail.code`` shape."""

    def __init__(self, status_code: int, code: str, message: str, **fields: Any) -> None:
        detail: dict[str, Any] = {"error": message, "code": code}
        detail.update({key: value for key, value in fields.items() if value not in (None, "")})
        super().__init__(status_code=status_code, detail=detail)


def _clean(value: object) -> str:
    return str(value or "").strip()


def _catalog_error(
    status_code: int,
    code: str,
    message: str,
    *,
    model: str = "",
    operation: str = "",
) -> CreativeCatalogError:
    return CreativeCatalogError(status_code, code, message, model=model, operation=operation)


class CreativeCatalogService:
    """Builds the per-operation model catalog and resolves invocation requests."""

    def __init__(
        self,
        billing_service: Any | None = None,
        channel_service: Any | None = None,
        profile_service: Any | None = None,
    ) -> None:
        # Optional injection keeps the service testable without global state;
        # production resolves the same module singletons used by the portal.
        self._billing_override = billing_service
        self._channel_override = channel_service
        self._profile_override = profile_service

    # -- dependencies -----------------------------------------------------
    def _billing(self) -> Any:
        return self._billing_override if self._billing_override is not None else billing_module.user_billing_service

    def _channels(self) -> Any:
        return self._channel_override if self._channel_override is not None else channel_module.model_channel_service

    def _profiles(self) -> Any:
        return self._profile_override if self._profile_override is not None else profile_module.model_profile_service

    # -- eligibility ------------------------------------------------------
    @staticmethod
    def _validate_operation(operation: object) -> str:
        normalized = _clean(operation)
        if normalized not in OPERATIONS:
            raise CreativeCatalogError(
                400,
                "operation_not_supported",
                "不支持的创作操作，可用操作：" + ", ".join(OPERATIONS),
                operation=normalized,
            )
        return normalized

    @staticmethod
    def _group_channels(channels: Iterable[dict[str, Any]], group_code: str) -> list[dict[str, Any]]:
        eligible: list[dict[str, Any]] = []
        for channel in channels:
            if not channel.get("enabled"):
                continue
            groups = [str(item) for item in (channel.get("groups") or ["default"])]
            if group_code in groups:
                eligible.append(channel)

        def rank(channel: dict[str, Any]) -> tuple[int, int, int]:
            # The official pool always goes first, even if an admin gives a
            # third-party channel a numerically better priority.  Within the
            # same class, keep the list_channels order: lower priority value
            # first, then newer channel id.
            protocol = _clean(channel.get("protocol")).lower()
            try:
                priority = int(channel.get("priority") or 0)
            except (TypeError, ValueError):
                priority = 0
            try:
                channel_id = int(channel.get("id") or 0)
            except (TypeError, ValueError):
                channel_id = 0
            return (0 if protocol == "official" else 1, priority, -channel_id)

        return sorted(eligible, key=rank)

    @staticmethod
    def _channel_lists_model(channel: dict[str, Any], model: str) -> bool:
        return model in [str(item) for item in (channel.get("models") or [])]

    @classmethod
    def _callable_operations(
        cls,
        *,
        model: str,
        price_item: dict[str, Any],
        detail: dict[str, Any],
        channels: list[dict[str, Any]],
    ) -> tuple[str, ...]:
        """Operations the given model really supports under its current routes."""
        unit = _clean(price_item.get("unit")).lower()
        kind = _clean(detail.get("kind")).lower()
        if not unit or not kind:
            return ()

        candidates: list[str] = []
        for operation in OPERATIONS:
            if unit != UNIT_FOR_OPERATION[operation]:
                continue
            if kind not in MODEL_KINDS_FOR_OPERATION[operation]:
                continue
            required_cap = REQUIRED_CHANNEL_CAP[operation]
            for channel in channels:
                if not cls._channel_lists_model(channel, model):
                    continue
                capabilities = {str(item) for item in (channel.get("capabilities") or [])}
                if required_cap not in capabilities:
                    continue
                if not adapter_is_ready(channel.get("protocol"), channel):
                    continue
                if operation not in adapter_operations(channel.get("protocol")):
                    continue
                candidates.append(operation)
                break
        return tuple(candidates)

    @staticmethod
    def _eligible_channel(
        channels: list[dict[str, Any]], model: str, operation: str
    ) -> dict[str, Any] | None:
        required_cap = REQUIRED_CHANNEL_CAP[operation]
        for channel in channels:
            if not CreativeCatalogService._channel_lists_model(channel, model):
                continue
            capabilities = {str(item) for item in (channel.get("capabilities") or [])}
            if required_cap not in capabilities:
                continue
            if not adapter_is_ready(channel.get("protocol"), channel):
                continue
            if operation in adapter_operations(channel.get("protocol")):
                return channel
        return None

    def _group_context(self, user_id: str) -> tuple[int | None, str]:
        summary = self._billing().summary(user_id) or {}
        group = summary.get("group") or {}
        group_id = group.get("id")
        group_code = _clean(group.get("code")) or "default"
        return (int(group_id) if group_id is not None else None), group_code

    def _capabilities_map(self, models: Iterable[str]) -> dict[str, dict[str, Any]]:
        """Effective capability metadata for *models* from targeted row reads.

        The profile service resolves the same canonical alias candidates as the
        mask gates (raw spelling, plan-prefixed codex base model,
        ``auto`` -> gpt-image-2, case-insensitive, any explicit false wins).
        Profile services injected by older callers that only implement
        ``get_detail`` keep the previous exact-name capability view; resolve
        reports that with ``capabilities_effective=False`` so gates do not
        trust it.
        """
        keys = [_clean(model) for model in models]
        if not any(keys):
            return {}
        resolver = getattr(self._profiles(), "get_capabilities_map", None)
        if not callable(resolver):
            return {}
        resolved = resolver(keys) or {}
        return resolved if isinstance(resolved, dict) else {}

    # -- public API -------------------------------------------------------
    def list_catalog(self, user_id: str, operation: object) -> dict[str, Any]:
        """Return callable models for *operation* in the user's current group."""
        operation = self._validate_operation(operation)
        uid = _clean(user_id)
        if not uid:
            raise HTTPException(status_code=401, detail={"error": "请先登录"})

        billing = self._billing()
        profiles = self._profiles()
        group_id, group_code = self._group_context(uid)
        pricing_items = list(billing.pricing_for_user(uid) or [])
        channels = self._group_channels(self._channels().list_channels() or [], group_code)
        # Targeted candidate lookup(s) resolve effective capabilities for every
        # listed model (chunked for very large catalogues; including
        # plan-prefixed/case aliases of a base model).
        capabilities_by_model = self._capabilities_map(
            _clean(item.get("model"))
            for item in pricing_items
            if item.get("enabled") is not False
        )

        items: list[dict[str, Any]] = []
        for price_item in pricing_items:
            model = _clean(price_item.get("model"))
            if not model or price_item.get("enabled") is False:
                continue
            if not billing.model_allowed(uid, model):
                continue
            model_channels = [ch for ch in channels if self._channel_lists_model(ch, model)]
            if not model_channels:
                continue
            detail = profiles.get_detail(model) or {}
            effective_capabilities = capabilities_by_model.get(model)
            if isinstance(effective_capabilities, dict):
                detail = {**detail, "capabilities": effective_capabilities}
            operations = self._callable_operations(
                model=model, price_item=price_item, detail=detail, channels=model_channels
            )
            if operation not in operations:
                continue

            item = dict(price_item)
            for key, value in detail.items():
                item.setdefault(key, value)
            if isinstance(effective_capabilities, dict):
                item["capabilities"] = effective_capabilities
            item["operations"] = list(operations)
            item["callable"] = True
            item["unavailable_reason"] = None
            item["channel_count"] = len(model_channels)
            items.append(item)

        items.sort(
            key=lambda row: (
                int(row.get("sort_order") or 0),
                str(row.get("display_name") or row.get("model") or "").lower(),
                str(row.get("model") or ""),
            )
        )
        revision = self._revision(operation, group_code, items)
        return {
            "operation": operation,
            "group_id": group_id,
            "group_code": group_code,
            "revision": revision,
            "items": items,
            "empty_reason": None if items else "no_models_for_operation",
        }

    def resolve_for_invoke(self, user_id: str, operation: object, model: object) -> dict[str, Any]:
        """Validate one invocation and return the selected channel route.

        Raises :class:`CreativeCatalogError` (an ``HTTPException``) with a
        user-readable message and a machine code.  Callers must use the
        returned ``protocol``/``operations`` rather than re-checking model
        names themselves.
        """
        operation = self._validate_operation(operation)
        uid = _clean(user_id)
        if not uid:
            raise HTTPException(status_code=401, detail={"error": "请先登录"})
        model = _clean(model)
        if not model:
            raise CreativeCatalogError(400, "model_required", "请选择模型", operation=operation)

        billing = self._billing()
        _group_id, group_code = self._group_context(uid)
        price_items = list(billing.pricing_for_user(uid) or [])
        price_item = next((item for item in price_items if _clean(item.get("model")) == model), None)

        channels = self._group_channels(self._channels().list_channels() or [], group_code)
        model_channels = [ch for ch in channels if self._channel_lists_model(ch, model)]

        if price_item is None:
            if model_channels:
                raise _catalog_error(
                    409, "model_not_priced", "该模型尚未定价，暂不可用", model=model, operation=operation
                )
            raise _catalog_error(
                404, "model_not_found", "模型不存在或已下架，请刷新后重试", model=model, operation=operation
            )
        if price_item.get("enabled") is False:
            raise _catalog_error(
                403, "model_disabled", "该模型已下架或暂不可用", model=model, operation=operation
            )
        if not billing.model_allowed(uid, model):
            raise _catalog_error(
                403, "model_not_in_group", "当前用户分组不可使用该模型", model=model, operation=operation
            )
        if not model_channels:
            raise _catalog_error(
                409, "model_not_available", "该模型暂无可用渠道，请稍后再试", model=model, operation=operation
            )

        profiles = self._profiles()
        detail = profiles.get_detail(model) or {}
        effective_capabilities = self._capabilities_map([model]).get(model)
        capabilities_effective = isinstance(effective_capabilities, dict)
        operations = self._callable_operations(
            model=model, price_item=price_item, detail=detail, channels=model_channels
        )
        if operation not in operations:
            required_cap = REQUIRED_CHANNEL_CAP[operation]
            adapter_candidates = [
                channel for channel in model_channels
                if operation in adapter_operations(channel.get("protocol"))
                and required_cap in {str(item) for item in (channel.get("capabilities") or [])}
            ]
            if adapter_candidates and not any(
                adapter_is_ready(channel.get("protocol"), channel) for channel in adapter_candidates
            ):
                raise _catalog_error(
                    409,
                    "model_not_available",
                    "该模型渠道尚未配置完成，请联系管理员",
                    model=model,
                    operation=operation,
                )
            raise _catalog_error(
                422,
                "operation_not_supported",
                "该模型不支持此操作，请换一个模型或换一种创作方式",
                model=model,
                operation=operation,
            )

        channel = self._eligible_channel(model_channels, model, operation)
        if channel is None:  # defensive: _callable_operations above already proved one exists
            raise _catalog_error(
                422, "operation_not_supported", "该模型不支持此操作", model=model, operation=operation
            )
        return {
            "model": model,
            "operation": operation,
            "operations": list(operations),
            "protocol": _clean(channel.get("protocol")) or "official",
            "channel_id": channel.get("id"),
            "channel_name": _clean(channel.get("name")),
            # Model-level input capabilities are non-secret metadata already
            # exposed by list_catalog.  The invoke response carries the same
            # view so callers can enforce optional-input guards (e.g. masks)
            # at the point where a model has been resolved.  It is the
            # effective view (base/auto/case aliases resolved) so a gate that
            # trusts the resolved decision blocks the same models as the
            # dedicated mask helper.  ``capabilities_effective`` tells callers
            # whether that effective resolution actually ran: an injected
            # legacy profile service without ``get_capabilities_map`` falls
            # back to the exact-name detail view, so gates must keep using
            # their own candidate-resolving helper instead of trusting it.
            "capabilities": (
                effective_capabilities
                if capabilities_effective
                else (detail.get("capabilities") or {})
            ),
            "capabilities_effective": capabilities_effective,
        }

    @staticmethod
    def _revision(operation: str, group_code: str, items: list[dict[str, Any]]) -> str:
        payload = {
            "operation": operation,
            "group_code": group_code,
            "items": [
                {
                    "model": item.get("model"),
                    "unit": item.get("unit"),
                    "price_cents": item.get("price_cents"),
                    "effective_price_cents": item.get("effective_price_cents"),
                    "free_active": item.get("free_active"),
                    "promotion_id": item.get("promotion_id"),
                    "operations": item.get("operations"),
                    "capabilities": item.get("capabilities"),
                }
                for item in items
            ],
        }
        digest = hashlib.sha256(
            json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        return "catalog:" + digest[:16]


creative_catalog_service = CreativeCatalogService()

__all__ = [
    "CHAT_COMPLETE",
    "IMAGE_EDIT",
    "IMAGE_GENERATE",
    "OPERATIONS",
    "CreativeCatalogError",
    "CreativeCatalogService",
    "creative_catalog_service",
]
