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


def create_router() -> APIRouter:
    from api.support import require_admin
    from services.model_channel_service import ChannelError, model_channel_service
    from services.model_profile_service import ModelProfileError, model_profile_service
    from services.model_promotion_service import (
        ModelPromotionError,
        model_promotion_service,
    )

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
