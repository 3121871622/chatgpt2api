"""Owner-scoped server persistence for the user creative tools (G08).

Cookie-only portal API (``require_portal_user``; mutations additionally require
the session CSRF token, enforced by that dependency).  The user id always comes
from the session; the request body cannot override it.

Routes
------
``GET    /api/user/creative/state``                -> metadata of saved namespaces
``GET    /api/user/creative/state/{namespace}``    -> {namespace, state, revision, updated_at, exists}
``PUT    /api/user/creative/state/{namespace}``    body {state, base_revision?} -> saved state
``DELETE /api/user/creative/state/{namespace}``    -> {ok, namespace, deleted}

A namespace missing for this user reads as ``state=null, revision=0,
exists=false`` (another user's row is indistinguishable from missing).  A PUT
with a stale ``base_revision`` returns 409 ``state_conflict`` with the current
``{revision, state, updated_at}`` so the client can merge; omitting
``base_revision`` or sending ``null`` is an explicit last-write-wins save.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from services.user_creative_state_service import (
    CreativeStateError,
    user_creative_state_service,
)
from services.user_portal_service import require_portal_user


class CreativeStateSaveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Required.  Any JSON value (object/array/scalar) is allowed; the service
    # rejects NaN/Infinity and non-JSON types.
    state: Any
    base_revision: int | None = Field(default=None, ge=0, strict=True)


def _http_error(exc: CreativeStateError) -> HTTPException:
    detail: dict[str, Any] = {"error": str(exc), "code": exc.code}
    detail.update(getattr(exc, "details", None) or {})
    return HTTPException(status_code=exc.status_code, detail=detail)


def _session_user_id(user: dict[str, Any]) -> str:
    return str(user.get("id") or "")


def create_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/user/creative/state")
    def list_creative_states(
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        uid = _session_user_id(user)
        try:
            namespaces = user_creative_state_service.namespaces(uid)
        except CreativeStateError as exc:
            raise _http_error(exc) from exc
        return {"namespaces": namespaces}

    @router.get("/api/user/creative/state/{namespace}")
    def get_creative_state(
        namespace: str,
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        uid = _session_user_id(user)
        try:
            return user_creative_state_service.load(uid, namespace)
        except CreativeStateError as exc:
            raise _http_error(exc) from exc

    @router.put("/api/user/creative/state/{namespace}")
    def put_creative_state(
        namespace: str,
        body: CreativeStateSaveRequest,
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        uid = _session_user_id(user)
        try:
            return user_creative_state_service.save(
                uid,
                namespace,
                body.state,
                base_revision=body.base_revision,
            )
        except CreativeStateError as exc:
            raise _http_error(exc) from exc

    @router.delete("/api/user/creative/state/{namespace}")
    def delete_creative_state(
        namespace: str,
        user: dict[str, Any] = Depends(require_portal_user),
    ):
        uid = _session_user_id(user)
        try:
            existed = user_creative_state_service.delete(uid, namespace)
        except CreativeStateError as exc:
            raise _http_error(exc) from exc
        return {"ok": True, "namespace": namespace, "deleted": bool(existed)}

    return router


__all__ = ["CreativeStateSaveRequest", "create_router"]
