"""Cookie-authenticated personal image asset library API.

Only the portal cookie session is accepted (``require_portal_user``); every
mutation is CSRF-checked by that dependency.  All queries are scoped to the
session user id, so another user's asset is indistinguishable from a missing
one (404).  Image bytes stay in the shared image storage: this API stores
metadata only and never deletes a master image file.
"""
from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from services.config import config
from services.user_asset_service import UserAssetError, user_asset_service
from services.user_portal_service import require_portal_user

_STREAM_CHUNK_BYTES = 1024 * 1024
_ALLOWED_ORIGIN_ENV_NAMES = (
    "QINGMENG_USER_ASSET_ALLOWED_ORIGINS",
    "CHATGPT2API_USER_ASSET_ALLOWED_ORIGINS",
)


class AssetCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=1, max_length=2048)
    thumb_url: str | None = Field(default=None, max_length=2048)
    call_id: str = Field(default="", max_length=128)
    kind: str = Field(default="image", max_length=16)
    model: str = Field(default="", max_length=200)
    prompt: str = Field(default="", max_length=20000)
    source: str = Field(default="manual", max_length=32)
    # Accepted for caller convenience; stored values are server-measured.
    width: int | None = Field(default=None, ge=0, le=20000)
    height: int | None = Field(default=None, ge=0, le=20000)


class AssetExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ids: list[int] = Field(min_length=1, max_length=100)


def _allowed_origins(request: Request) -> tuple[str, ...]:
    """Origins an absolute image URL may use (same host as this request + config).

    Relative ``/images/...`` URLs bypass this list and are always canonical.
    The request Host / X-Forwarded-Host is trusted for same-origin comparison
    only: a browser cannot forge Host for the victim's site, and mutations
    additionally require the session CSRF token.
    """
    origins: set[str] = set()
    for env_name in _ALLOWED_ORIGIN_ENV_NAMES:
        raw = os.getenv(env_name, "") or ""
        for item in raw.split(","):
            value = item.strip().rstrip("/")
            if value:
                origins.add(value)
    for value in (
        getattr(config, "base_url", ""),
        str((dict(getattr(config, "data", {}) or {})).get("public_base_url") or ""),
    ):
        cleaned = str(value or "").strip().rstrip("/")
        if cleaned:
            origins.add(cleaned)
    host_values = {
        (request.headers.get("host") or request.url.netloc or "").strip(),
        request.headers.get("x-forwarded-host", "").split(",", 1)[0].strip(),
    }
    for host in host_values:
        if host:
            # Reverse proxies often terminate TLS, so both schemes map to the
            # same host; host equality is what makes this "same origin" here.
            origins.add(f"http://{host}")
            origins.add(f"https://{host}")
    return tuple(sorted(origins))


def _http_error(exc: UserAssetError) -> HTTPException:
    detail: dict[str, Any] = {"error": str(exc), "code": exc.code}
    detail.update(getattr(exc, "details", None) or {})
    return HTTPException(status_code=exc.status_code, detail=detail)


def _session_user_id(user: dict[str, Any]) -> str:
    return str(user.get("id") or "")


def create_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/user/assets")
    def list_user_assets(
        limit: int = Query(default=24, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        source: str = Query(default="", max_length=32),
        search: str = Query(default="", max_length=200),
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        uid = _session_user_id(user)
        try:
            page = user_asset_service.list(
                uid,
                limit=limit,
                offset=offset,
                source=source,
                search=search,
            )
            quota = user_asset_service.quota(uid)
        except UserAssetError as exc:
            raise _http_error(exc) from exc
        return {**page, "quota": quota}

    @router.post("/api/user/assets")
    def create_user_asset(
        body: AssetCreateRequest,
        request: Request,
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        uid = _session_user_id(user)
        try:
            asset, created = user_asset_service.add(
                uid,
                body.url,
                thumb_url=body.thumb_url,
                call_id=body.call_id,
                kind=body.kind,
                model=body.model,
                prompt=body.prompt,
                source=body.source,
                allowed_origins=_allowed_origins(request),
            )
            quota = user_asset_service.quota(uid)
        except UserAssetError as exc:
            raise _http_error(exc) from exc
        return {**asset, "duplicate": not created, "quota": quota}

    @router.delete("/api/user/assets/{asset_id}")
    def delete_user_asset(
        asset_id: int,
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        uid = _session_user_id(user)
        try:
            deleted = user_asset_service.delete(uid, asset_id)
            if not deleted:
                raise HTTPException(
                    status_code=404,
                    detail={"error": "资产不存在或无权访问", "code": "asset_not_found"},
                )
            quota = user_asset_service.quota(uid)
        except UserAssetError as exc:
            raise _http_error(exc) from exc
        return {"ok": True, "id": asset_id, "quota": quota}

    @router.post("/api/user/assets/export")
    def export_user_assets(
        body: AssetExportRequest,
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        uid = _session_user_id(user)
        try:
            export = user_asset_service.prepare_export(uid, body.ids)
        except UserAssetError as exc:
            raise _http_error(exc) from exc

        def _stream():
            try:
                while True:
                    chunk = export.fileobj.read(_STREAM_CHUNK_BYTES)
                    if not chunk:
                        break
                    yield chunk
            finally:
                export.close()

        headers = {
            "Content-Disposition": f'attachment; filename="{export.filename}"',
            "Content-Length": str(export.size_bytes),
            "Cache-Control": "no-store",
            "X-Asset-Count": str(export.asset_count),
        }
        return StreamingResponse(
            _stream(),
            media_type="application/zip",
            headers=headers,
        )

    return router


__all__ = ["AssetCreateRequest", "AssetExportRequest", "create_router"]
