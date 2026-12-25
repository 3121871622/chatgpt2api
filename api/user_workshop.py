"""Creative workshop API: curated showcase + simple create flow (2.0.1)."""
from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from api.image_inputs import parse_image_edit_request, read_image_sources
from api.support import require_admin, resolve_image_base_url
from services.application_database import DEFAULT_DATA_DIR
from services.content_filter import check_request
from services.log_service import LoggedCall
from services.protocol import openai_v1_image_edit, openai_v1_image_generations
from services.protocol.model_routing import ensure_image_model
from services.user_portal_service import require_portal_user
from services.user_workshop_service import (
    WorkshopError,
    user_workshop_service,
)


class WorkshopItemPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    title: str | None = None
    type: str | None = None
    prompt: str | None = None
    description: str | None = None
    cover_url: str | None = None
    reference_image_urls: list[str] | str | None = None
    author: str | None = None
    tags: list[str] | str | None = None
    category: str | None = None
    model: str | None = None
    size: str | None = None
    params: dict[str, Any] | None = None
    credit_url: str | None = None
    status: str | None = None
    sort_weight: int | None = None
    image_mode: str | None = None


class WorkshopImportPayload(BaseModel):
    limit: int = Field(default=12, ge=1, le=100)


class WorkshopGeneratePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    prompt: str = Field(min_length=1, max_length=50000)
    model: str = Field(default="gpt-image-2", max_length=200)
    n: int = Field(default=1, ge=1, le=4)
    size: str | None = Field(default=None, max_length=64)
    quality: str = Field(default="auto", max_length=16)


_COVER_NAME = re.compile(r"^[a-f0-9]{32}\.(?:jpg|jpeg|png|webp|gif)$")
_COVER_MEDIA_TYPES = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "gif": "image/gif",
}


def create_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/user/workshop/covers/{name}")
    def user_workshop_cover(name: str, user: dict[str, Any] = Depends(require_portal_user)):
        """Serve a localized workshop cover from the persistent data dir.

        Covers live outside the image index/gallery: importing 2000+ showcase
        images must not flood the user's generation gallery or rewrite
        image_index.json for every preview.
        """
        if not _COVER_NAME.fullmatch(name):
            raise HTTPException(status_code=404, detail={"error": "封面不存在"})
        path = DEFAULT_DATA_DIR / "workshop_covers" / name
        if not path.is_file():
            raise HTTPException(status_code=404, detail={"error": "封面不存在"})
        ext = name.rsplit(".", 1)[-1].lower()
        return FileResponse(
            path,
            media_type=_COVER_MEDIA_TYPES.get(ext, "application/octet-stream"),
            headers={"Cache-Control": "private, max-age=86400"},
        )

    @router.get("/api/user/workshop/items")
    def user_workshop_items(user: dict[str, Any] = Depends(require_portal_user)):
        return {"items": user_workshop_service.list_items(published_only=True)}

    @router.get("/api/user/workshop/items/{item_id}")
    def user_workshop_item(item_id: int, user: dict[str, Any] = Depends(require_portal_user)):
        item = user_workshop_service.get_item(item_id, published_only=True)
        if item is None:
            raise HTTPException(status_code=404, detail={"error": "作品不存在或已下架"})
        return {"item": item}

    @router.post("/api/user/workshop/generate")
    async def user_workshop_generate(
        body: WorkshopGeneratePayload,
        request: Request,
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        """Run a simple text-to-image request under the portal user's own wallet.

        This is the minimal P1 create loop: cookie-authenticated user portal
        calls use an owner-bound, non-key identity; ``LoggedCall`` still runs
        the normal preflight, content filter, upstream call and wallet
        charge.  It never touches the admin or any user API key.
        """
        uid = str(user.get("id") or "").strip()
        if not uid:
            raise HTTPException(status_code=401, detail={"error": "请先登录"})
        model = str(body.model or "gpt-image-2").strip()
        if not model or model == "auto":
            model = "gpt-image-2"
        ensure_image_model(model)
        prompt = str(body.prompt or "").strip()
        if not prompt:
            raise HTTPException(status_code=400, detail={"error": "请输入提示词"})

        # Synthetic owner-bound identity for the cookie session.  Blank id
        # keeps this out of per-API-key quota accounting; the wallet is owner
        # scoped and preflight/charge rules still apply.
        identity: dict[str, Any] = {
            "id": "",
            "name": "创意工坊",
            "role": "user",
            "owner_user_id": uid,
            "model_limits": [],
            "quota_cents": 0,
        }
        call = LoggedCall(
            identity, "/v1/images/generations", model, "创意工坊文生图", request_text=prompt,
        )
        try:
            await run_in_threadpool(check_request, prompt)
        except HTTPException as exc:
            call.log("调用失败", status="failed", error=str(exc.detail))
            raise
        payload = {
            "prompt": prompt,
            "model": model,
            "n": int(body.n or 1),
            "size": body.size or None,
            "quality": str(body.quality or "auto"),
            "response_format": "url",
            "stream": False,
            "base_url": resolve_image_base_url(request),
        }
        result = await call.run(openai_v1_image_generations.handle, payload)
        if isinstance(result, dict):
            result = {key: value for key, value in result.items() if not str(key).startswith("_")}
        return result

    @router.post("/api/user/workshop/edit")
    async def user_workshop_edit(
        request: Request,
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        """Simple image edit: multipart upload (or image_url) with a prompt.

        Reuses the same multipart parser and image-edit handler as
        ``/v1/images/edits``.  The portal request is owner-bound and charged
        through LoggedCall; no API key is exposed to the browser.
        """
        uid = str(user.get("id") or "").strip()
        if not uid:
            raise HTTPException(status_code=401, detail={"error": "请先登录"})
        payload, image_sources, mask_sources = await parse_image_edit_request(request)
        if not image_sources:
            raise HTTPException(status_code=400, detail={"error": "请上传参考图片"})
        prompt = str(payload.get("prompt") or "").strip()
        if not prompt:
            raise HTTPException(status_code=400, detail={"error": "请输入提示词"})
        model = str(payload.get("model") or "gpt-image-2").strip()
        if not model or model == "auto":
            model = "gpt-image-2"
        ensure_image_model(model)
        payload["model"] = model
        payload["response_format"] = "url"
        payload["stream"] = False
        identity: dict[str, Any] = {
            "id": "",
            "name": "创意工坊",
            "role": "user",
            "owner_user_id": uid,
            "model_limits": [],
            "quota_cents": 0,
        }
        call = LoggedCall(
            identity, "/v1/images/edits", model, "创意工坊图片编辑", request_text=prompt,
        )
        try:
            await run_in_threadpool(check_request, prompt)
        except HTTPException as exc:
            call.log("调用失败", status="failed", error=str(exc.detail))
            raise
        payload["images"] = await read_image_sources(image_sources)
        if mask_sources:
            payload["mask"] = await read_image_sources(mask_sources)
        payload["base_url"] = resolve_image_base_url(request)
        result = await call.run(openai_v1_image_edit.handle, payload)
        if isinstance(result, dict):
            result = {key: value for key, value in result.items() if not str(key).startswith("_")}
        return result

    @router.get("/api/admin/workshop/items")
    def admin_workshop_items(authorization: str | None = Header(default=None)):
        require_admin(authorization)
        return {"items": user_workshop_service.list_items(published_only=False)}

    @router.post("/api/admin/workshop/items")
    def admin_workshop_create(body: WorkshopItemPayload, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        try:
            return {"item": user_workshop_service.create_item(body.model_dump(exclude_unset=True, exclude_none=True))}
        except WorkshopError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    @router.put("/api/admin/workshop/items/{item_id}")
    def admin_workshop_update(
        item_id: int, body: WorkshopItemPayload, authorization: str | None = Header(default=None),
    ):
        require_admin(authorization)
        try:
            item = user_workshop_service.update_item(item_id, body.model_dump(exclude_unset=True, exclude_none=True))
        except WorkshopError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        if item is None:
            raise HTTPException(status_code=404, detail={"error": "作品不存在"})
        return {"item": item}

    @router.delete("/api/admin/workshop/items/{item_id}")
    def admin_workshop_delete(item_id: int, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        if not user_workshop_service.delete_item(item_id):
            raise HTTPException(status_code=404, detail={"error": "作品不存在"})
        return {"deleted": True, "id": item_id}

    @router.post("/api/admin/workshop/import-prompts")
    def admin_workshop_import(body: WorkshopImportPayload, authorization: str | None = Header(default=None)):
        require_admin(authorization)
        try:
            return user_workshop_service.import_from_prompt_library(limit=body.limit)
        except WorkshopError as exc:
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

    return router
