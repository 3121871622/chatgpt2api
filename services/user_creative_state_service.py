"""Owner-scoped server persistence for the creative tools' localStorage state.

The user portal keeps GenBox media library entries, Klong conversations and the
infinite-canvas documents in browser ``localStorage`` (G03/G05).  This service
gives those documents a cross-device home without touching the existing
creative generation/billing code:

* One row per ``(user_id, namespace)`` in ``portal_creative_state``; the value
  is a **whitelisted** namespace only and is stored as canonical JSON text.
* ``save`` is an optimistic-concurrency write.  When the caller passes
  ``base_revision`` it must equal the current revision, otherwise
  ``CreativeStateConflictError`` carries the current ``{revision, state,
  updated_at}`` so the frontend can merge and retry.  ``base_revision=None``
  (or omitted) is an explicit last-write-wins save.
* Saving content identical to the stored JSON (canonical key order) is a
  no-op: the revision and ``updated_at`` do not change.
* A first save (or a save after delete) starts again at revision 1; a missing
  state is reported as ``revision=0, state=null, exists=false``.
* Size (default 2 MiB per namespace, env configurable), JSON depth and JSON
  value types are validated before any row is written.  NaN / Infinity and
  non-JSON Python values are rejected explicitly.

The state is private to its owner: all queries include the session user id,
and another user's row is indistinguishable from a missing one.
"""
from __future__ import annotations

import json
import math
import os
import threading
from typing import Any, Iterable

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from services.application_database import initialize_application_database, resolve_database_url
from services.storage.user_creative_state_model import CreativeStateModel
from utils.timezone import beijing_now_str

# One state document per namespace; default 2 MiB serialized UTF-8 JSON.
DEFAULT_MAX_STATE_BYTES = 2 * 1024 * 1024
DEFAULT_MAX_JSON_DEPTH = 32
MAX_NAMESPACE_LENGTH = 64

# Exact whitelist (the keys mirror web-vue/src/user/creativeStorage.ts, without
# the qm_ prefix / _v1 suffix).  Unknown namespaces are rejected with 400; the
# path parameter is never used to build a filesystem or SQL-fragment path.
ALLOWED_NAMESPACES: tuple[str, ...] = (
    "genbox_library",
    "genbox_compare_runs",
    "genbox_edit_versions",
    "genbox_edit_versions_active",
    "genbox_edit_active",
    "klong_chat",
    "klong_sessions",
    "canvas_projects",
    "canvas_active_project",
    "canvas_rounds",
    "canvas_chat",
    "canvas_notes",
    "canvas_bg",
    "canvas_documents",
)
_ALLOWED_NAMESPACE_SET = frozenset(ALLOWED_NAMESPACES)

_MAX_STATE_BYTES_ENV_NAMES = (
    "QINGMENG_CREATIVE_STATE_MAX_BYTES",
    "CHATGPT2API_CREATIVE_STATE_MAX_BYTES",
)


class CreativeStateError(ValueError):
    """Base error; the API maps ``status_code`` + ``code`` + ``details``."""

    code = "creative_state_error"
    status_code = 400

    def __init__(self, message: str, **details: Any) -> None:
        super().__init__(message)
        self.details = details


class CreativeStateNamespaceError(CreativeStateError):
    code = "invalid_namespace"
    status_code = 400


class CreativeStateValidationError(CreativeStateError):
    code = "invalid_state"
    status_code = 400


class CreativeStateTooLargeError(CreativeStateError):
    code = "state_too_large"
    status_code = 413


class CreativeStateConflictError(CreativeStateError):
    """Optimistic-concurrency conflict; ``details["current"]`` is the state."""

    code = "state_conflict"
    status_code = 409


def _env_positive_int(names: Iterable[str], default: int) -> int:
    for name in names:
        raw = str(os.getenv(name, "") or "").strip()
        if not raw:
            continue
        try:
            value = int(raw)
        except ValueError:
            continue
        if value > 0:
            return value
    return default


def _clean_user_id(user_id: object) -> str:
    uid = str(user_id or "").strip()
    if not uid or len(uid) > 32 or any(ord(c) < 32 for c in uid):
        raise CreativeStateValidationError("用户标识无效")
    return uid


def validate_namespace(namespace: object) -> str:
    value = str(namespace if namespace is not None else "")
    if value not in _ALLOWED_NAMESPACE_SET:
        raise CreativeStateNamespaceError(
            "不支持的创意状态命名空间",
            namespace=value[:MAX_NAMESPACE_LENGTH],
        )
    return value


def _normalize_base_revision(value: object) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise CreativeStateValidationError("base_revision 必须为非负整数或 null")
    if value < 0:
        raise CreativeStateValidationError("base_revision 必须为非负整数或 null")
    return value


def _validate_json_value(value: object, *, max_depth: int, depth: int = 1) -> None:
    """Only JSON values, finite numbers, string object keys, bounded nesting.

    A self-referencing Python container is stopped by the depth bound (the
    same error path as an over-deep document); parsed JSON cannot contain
    cycles.
    """
    if value is None or isinstance(value, (bool, int, str)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise CreativeStateValidationError("状态包含非法数值（NaN/Infinity）")
        return
    if isinstance(value, (list, tuple)):
        if depth > max_depth:
            raise CreativeStateValidationError(
                "状态 JSON 嵌套过深",
                max_depth=max_depth,
            )
        for item in value:
            _validate_json_value(item, max_depth=max_depth, depth=depth + 1)
        return
    if isinstance(value, dict):
        if depth > max_depth:
            raise CreativeStateValidationError(
                "状态 JSON 嵌套过深",
                max_depth=max_depth,
            )
        for key, item in value.items():
            if not isinstance(key, str):
                raise CreativeStateValidationError("状态 JSON 的对象键必须为字符串")
            _validate_json_value(item, max_depth=max_depth, depth=depth + 1)
        return
    raise CreativeStateValidationError("状态只能包含 JSON 数据类型")


def canonical_state_json(state: object, *, max_depth: int = DEFAULT_MAX_JSON_DEPTH) -> str:
    """Validate and serialize ``state`` deterministically (sorted object keys)."""
    _validate_json_value(state, max_depth=max_depth)
    try:
        return json.dumps(
            state,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError, RecursionError) as exc:
        raise CreativeStateValidationError("状态必须是合法 JSON") from exc


def _parse_state(payload: str | None) -> Any:
    if not payload:
        return None
    try:
        return json.loads(payload)
    except (TypeError, ValueError):
        # Only reachable if a row was written by an older/broken build; treat
        # it as a missing value instead of breaking reads for the user.
        return None


class UserCreativeStateService:
    def __init__(
        self,
        database_url: str | None = None,
        *,
        max_state_bytes: int | None = None,
        max_depth: int | None = None,
    ) -> None:
        self.database_url = database_url or resolve_database_url()
        self.engine = initialize_application_database(self.database_url)
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.max_state_bytes = (
            int(max_state_bytes)
            if max_state_bytes is not None
            else _env_positive_int(_MAX_STATE_BYTES_ENV_NAMES, DEFAULT_MAX_STATE_BYTES)
        )
        self.max_depth = (
            int(max_depth) if max_depth is not None else DEFAULT_MAX_JSON_DEPTH
        )
        self._lock = threading.RLock()
        self._is_sqlite = self.engine.dialect.name == "sqlite"

    # ------------------------------------------------------------------ read
    def load(self, user_id: object, namespace: object) -> dict[str, Any]:
        uid = _clean_user_id(user_id)
        ns = validate_namespace(namespace)
        with self.Session() as session:
            row = session.get(CreativeStateModel, (uid, ns))
            if row is None:
                return {
                    "namespace": ns,
                    "state": None,
                    "revision": 0,
                    "updated_at": "",
                    "exists": False,
                }
            return {
                "namespace": ns,
                "state": _parse_state(row.state_json),
                "revision": int(row.revision or 0),
                "updated_at": str(row.updated_at or ""),
                "exists": True,
            }

    def namespaces(self, user_id: object) -> list[dict[str, Any]]:
        """Metadata for the namespaces this user has saved (no state body)."""
        uid = _clean_user_id(user_id)
        with self.Session() as session:
            rows = (
                session.query(CreativeStateModel)
                .filter(CreativeStateModel.user_id == uid)
                .order_by(CreativeStateModel.namespace.asc())
                .all()
            )
            return [
                {
                    "namespace": str(row.namespace),
                    "revision": int(row.revision or 0),
                    "updated_at": str(row.updated_at or ""),
                    "bytes": len((row.state_json or "").encode("utf-8")),
                }
                for row in rows
            ]

    # ----------------------------------------------------------------- write
    def save(
        self,
        user_id: object,
        namespace: object,
        state: object,
        base_revision: object = None,
    ) -> dict[str, Any]:
        """Save one namespace.

        ``base_revision=None`` is last-write-wins.  Otherwise the value must
        match the current revision (0 for a namespace with no row), else a
        ``CreativeStateConflictError`` carries the current state for merging.
        Identical canonical content is a no-op and keeps the revision.
        """
        uid = _clean_user_id(user_id)
        ns = validate_namespace(namespace)
        base = _normalize_base_revision(base_revision)
        payload = canonical_state_json(state, max_depth=self.max_depth)
        size = len(payload.encode("utf-8"))
        if size > self.max_state_bytes:
            raise CreativeStateTooLargeError(
                "创意状态超过大小上限",
                bytes=size,
                limit_bytes=int(self.max_state_bytes),
                namespace=ns,
            )
        with self._lock:
            # A second pass is only needed for the rare last-write-wins insert
            # race against another process (the row now exists -> update it).
            for attempt in range(2):
                with self.Session() as session:
                    try:
                        if self._is_sqlite:
                            # SQLite ignores SELECT ... FOR UPDATE; IMMEDIATE
                            # takes the write lock before the revision read.
                            session.execute(text("BEGIN IMMEDIATE"))
                        query = session.query(CreativeStateModel).filter(
                            CreativeStateModel.user_id == uid,
                            CreativeStateModel.namespace == ns,
                        )
                        if not self._is_sqlite:
                            query = query.with_for_update()
                        row = query.one_or_none()
                        current_revision = int(row.revision or 0) if row is not None else 0
                        current_updated_at = str(row.updated_at or "") if row is not None else ""
                        if base is not None and base != current_revision:
                            raise CreativeStateConflictError(
                                "状态已被其他设备更新，请合并后重试",
                                current=self._current_payload(row),
                            )
                        if row is not None and row.state_json == payload:
                            session.rollback()
                            return {
                                "namespace": ns,
                                "state": state,
                                "revision": current_revision,
                                "updated_at": current_updated_at,
                                "exists": True,
                                "unchanged": True,
                            }
                        now = beijing_now_str()
                        if row is None:
                            row = CreativeStateModel(
                                user_id=uid,
                                namespace=ns,
                                state_json=payload,
                                revision=1,
                                updated_at=now,
                                created_at=now,
                            )
                            session.add(row)
                            new_revision = 1
                        else:
                            row.state_json = payload
                            row.revision = current_revision + 1
                            row.updated_at = now
                            new_revision = current_revision + 1
                        session.commit()
                        return {
                            "namespace": ns,
                            "state": state,
                            "revision": new_revision,
                            "updated_at": now,
                            "exists": True,
                            "unchanged": False,
                        }
                    except IntegrityError:
                        # Concurrent first insert: the PK let exactly one win.
                        session.rollback()
                        if base is None and attempt == 0:
                            continue  # last-write-wins -> retry against the row
                        raise CreativeStateConflictError(
                            "状态已被其他设备更新，请合并后重试",
                            current=self._read_current(uid, ns),
                        ) from None
                    except CreativeStateConflictError:
                        session.rollback()
                        raise
        raise CreativeStateError("状态保存冲突，请重试")  # pragma: no cover

    def delete(self, user_id: object, namespace: object) -> bool:
        """Delete the caller's own row; returns whether a row existed.

        Idempotent: deleting a missing state is not an error.  The revision
        restarts at 1 after the next save.
        """
        uid = _clean_user_id(user_id)
        ns = validate_namespace(namespace)
        with self._lock, self.Session() as session:
            try:
                if self._is_sqlite:
                    session.execute(text("BEGIN IMMEDIATE"))
                row = session.get(CreativeStateModel, (uid, ns))
                if row is None:
                    session.rollback()
                    return False
                session.delete(row)
                session.commit()
                return True
            except IntegrityError:
                session.rollback()
                raise

    # -------------------------------------------------------------- internals
    @staticmethod
    def _current_payload(row: CreativeStateModel | None) -> dict[str, Any]:
        if row is None:
            return {"revision": 0, "state": None, "updated_at": ""}
        return {
            "revision": int(row.revision or 0),
            "state": _parse_state(row.state_json),
            "updated_at": str(row.updated_at or ""),
        }

    def _read_current(self, user_id: str, namespace: str) -> dict[str, Any]:
        with self.Session() as session:
            row = session.get(CreativeStateModel, (user_id, namespace))
            return self._current_payload(row)


user_creative_state_service = UserCreativeStateService()


__all__ = [
    "ALLOWED_NAMESPACES",
    "CreativeStateConflictError",
    "CreativeStateError",
    "CreativeStateNamespaceError",
    "CreativeStateTooLargeError",
    "CreativeStateValidationError",
    "DEFAULT_MAX_JSON_DEPTH",
    "DEFAULT_MAX_STATE_BYTES",
    "UserCreativeStateService",
    "canonical_state_json",
    "user_creative_state_service",
    "validate_namespace",
]
