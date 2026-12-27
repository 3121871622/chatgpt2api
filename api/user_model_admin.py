"""Admin APIs for model profiles, free promotions and channels (1.9.93)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, ConfigDict


class ModelProfilePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    display_name: str | None = None
    vendor: str | None = None
    description: str | None = None
    tags: Any = None
    endpoint_types: Any = None
    context_length: str | None = None
    kind: str | None = None
    request_example: str | None = None
    request_example_endpoint: str | None = None
    request_parameters: str | None = None
    sort_order: int | None = None
    capabilities: Any = None


class ModelPromotionPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str | None = None
    description: str | None = None
    scope_type: str | None = None
    model: str | None = None
    group_id: int | None = None
    enabled: bool | None = None
    starts_at: str | None = None
    ends_at: str | None = None


class ModelChannelPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str | None = None
    protocol: str | None = None
    capabilities: Any = None
    groups: Any = None
    base_url: str | None = None
    api_key: str | None = None
    models: Any = None
    priority: int | None = None
    weight: int | None = None
    concurrency_limit: int | None = None
    timeout_seconds: int | None = None
    enabled: bool | None = None
    remark: str | None = None


class ChannelFetchModelsPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    protocol: str | None = None
    mode: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    channel_id: int | None = None


class ModelPriceSyncPreviewPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str = "litellm"
    refresh: bool = False
    fx_rate: float | None = None
    markup_bp: int | None = None


class ModelPriceSyncApplyPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    models: list[str] | None = None
    confirm: bool = False
    override_manual: bool = False


def create_router() -> APIRouter:
    from api.support import require_admin
    from services.model_channel_service import ChannelError, model_channel_service
    from services.model_profile_service import ModelProfileError, model_profile_service
    from services.model_promotion_service import (
        ModelPromotionError,
        model_promotion_service,
    )
    from services import model_price_sync_service

    router = APIRouter()

    def _fail(exc: Exception) -> None:
        if isinstance(exc, (ModelProfileError, ModelPromotionError, ChannelError)):
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        raise exc

    # ------------------------------------------------------- model profiles
    @router.get("/api/admin/model-profiles")
    def admin_model_profile_overrides(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return {"items": model_profile_service.list_overrides()}

    @router.get("/api/admin/model-profiles/{model:path}")
    def admin_model_profile(model: str, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return model_profile_service.get_detail(model)

    @router.put("/api/admin/model-profiles/{model:path}")
    def admin_save_model_profile(
        model: str,
        body: ModelProfilePayload,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        try:
            return model_profile_service.save_profile(model, body.model_dump(exclude_unset=True))
        except Exception as exc:
            _fail(exc)

    @router.delete("/api/admin/model-profiles/{model:path}")
    def admin_reset_model_profile(model: str, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        try:
            return model_profile_service.delete_profile(model)
        except Exception as exc:
            _fail(exc)

    # --------------------------------------------------- model price sync MVP
    @router.get("/api/admin/model-price-sync/settings")
    def admin_model_price_sync_settings(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return model_price_sync_service.get_settings()

    @router.post("/api/admin/model-price-sync/preview")
    def admin_model_price_sync_preview(
        body: ModelPriceSyncPreviewPayload | None = None,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        payload = body or ModelPriceSyncPreviewPayload()
        try:
            return model_price_sync_service.preview(
                payload.source,
                refresh=payload.refresh,
                fx_rate=payload.fx_rate,
                markup_bp=payload.markup_bp,
            )
        except model_price_sync_service.ModelPriceSyncError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    @router.get("/api/admin/model-price-sync/preview")
    def admin_model_price_sync_preview_get(
        source: str = "litellm",
        refresh: bool = False,
        fx_rate: float | None = None,
        markup_bp: int | None = None,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        try:
            return model_price_sync_service.preview(
                source, refresh=refresh, fx_rate=fx_rate, markup_bp=markup_bp
            )
        except model_price_sync_service.ModelPriceSyncError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    @router.post("/api/admin/model-price-sync/apply")
    def admin_model_price_sync_apply(
        body: ModelPriceSyncApplyPayload,
        authorization: str | None = Header(default=None),
    ):
        identity = require_admin(authorization)
        try:
            return model_price_sync_service.apply(
                body.run_id,
                body.models,
                confirm=body.confirm,
                override_manual=body.override_manual,
                actor=str(identity.get("id") or ""),
            )
        except model_price_sync_service.ModelPriceSyncError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    # ------------------------------------------------------------ promotions
    @router.get("/api/admin/promotions")
    def admin_promotions(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return {"items": model_promotion_service.list_all()}

    @router.post("/api/admin/promotions")
    def admin_create_promotion(
        body: ModelPromotionPayload,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        try:
            return model_promotion_service.create(body.model_dump(exclude_unset=True))
        except Exception as exc:
            _fail(exc)

    @router.put("/api/admin/promotions/{promotion_id}")
    def admin_update_promotion(
        promotion_id: int,
        body: ModelPromotionPayload,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        try:
            return model_promotion_service.update(promotion_id, body.model_dump(exclude_unset=True))
        except Exception as exc:
            _fail(exc)

    @router.delete("/api/admin/promotions/{promotion_id}")
    def admin_delete_promotion(
        promotion_id: int, authorization: str | None = Header(default=None)
    ):
        require_admin(authorization)
        try:
            return model_promotion_service.delete(promotion_id)
        except Exception as exc:
            _fail(exc)

    # --------------------------------------------------------------- channels
    @router.get("/api/admin/channels")
    def admin_channels(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return {"items": model_channel_service.list_channels()}

    @router.post("/api/admin/channels")
    def admin_create_channel(
        body: ModelChannelPayload,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        try:
            return model_channel_service.create(body.model_dump(exclude_unset=True))
        except Exception as exc:
            _fail(exc)

    @router.post("/api/admin/channels/fetch-models")
    def admin_fetch_channel_models(
        body: ChannelFetchModelsPayload,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        try:
            return model_channel_service.fetch_models(body.model_dump(exclude_unset=True))
        except Exception as exc:
            _fail(exc)

    @router.put("/api/admin/channels/{channel_id}")
    def admin_update_channel(
        channel_id: int,
        body: ModelChannelPayload,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        try:
            return model_channel_service.update(channel_id, body.model_dump(exclude_unset=True))
        except Exception as exc:
            _fail(exc)

    @router.delete("/api/admin/channels/{channel_id}")
    def admin_delete_channel(
        channel_id: int, authorization: str | None = Header(default=None)
    ):
        require_admin(authorization)
        try:
            return model_channel_service.delete(channel_id)
        except Exception as exc:
            _fail(exc)

    return router
