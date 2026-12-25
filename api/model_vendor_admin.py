"""Admin APIs for model vendor metadata and local icon assignment (1.9.100)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, ConfigDict

from api.support import require_admin
from services.model_vendor_service import ModelVendorError, model_vendor_service


class ModelVendorPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str | None = None
    slug: str | None = None
    icon: str | None = None
    color: str | None = None
    description: str | None = None
    sort_order: int | None = None
    enabled: bool | None = None


def create_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/admin/model-vendors")
    def admin_model_vendors(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        items = model_vendor_service.list_vendors(include_counts=True)
        return {"items": items}

    @router.post("/api/admin/model-vendors")
    def admin_create_model_vendor(
        body: ModelVendorPayload,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        try:
            return {"item": model_vendor_service.create_vendor(body.model_dump(exclude_unset=True))}
        except ModelVendorError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    @router.put("/api/admin/model-vendors/{vendor_id}")
    def admin_update_model_vendor(
        vendor_id: int,
        body: ModelVendorPayload,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        try:
            return {"item": model_vendor_service.update_vendor(vendor_id, body.model_dump(exclude_unset=True))}
        except ModelVendorError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    @router.delete("/api/admin/model-vendors/{vendor_id}")
    def admin_delete_model_vendor(
        vendor_id: int,
        authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        try:
            return model_vendor_service.delete_vendor(vendor_id)
        except ModelVendorError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    return router
