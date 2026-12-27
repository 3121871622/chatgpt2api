from __future__ import annotations

import copy
import json
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import JSON, Column, DateTime, Index, Integer, String, Text, case, delete, func, select, text
from sqlalchemy.orm import sessionmaker

from services.application_database import (
    DatabaseBase,
    initialize_application_database,
    resolve_database_url,
)


class CallRecordModel(DatabaseBase):
    __tablename__ = "call_records"

    sequence = Column(Integer, primary_key=True, autoincrement=True)
    id = Column(String(64), nullable=False, unique=True)
    event_time = Column(String(32), nullable=False)
    event_day = Column(String(10), nullable=False)
    type = Column(String(32), nullable=False)
    outcome = Column(String(32), nullable=False)
    endpoint = Column(String(255), nullable=False)
    model = Column(String(255), nullable=False)
    account_email = Column(String(320), nullable=False)
    conversation_id = Column(String(255), nullable=False)
    business_kind = Column(String(64), nullable=False)
    search_text = Column(Text, nullable=False)
    payload = Column(JSON, nullable=False)
    inserted_at = Column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        Index("ix_call_records_type_sequence", "type", "sequence"),
        Index("ix_call_records_day_sequence", "event_day", "sequence"),
        Index("ix_call_records_time_sequence", "event_time", "sequence"),
        Index("ix_call_records_outcome_sequence", "outcome", "sequence"),
        Index("ix_call_records_endpoint_sequence", "endpoint", "sequence"),
        Index("ix_call_records_model_sequence", "model", "sequence"),
        Index("ix_call_records_account_sequence", "account_email", "sequence"),
        Index("ix_call_records_conversation_sequence", "conversation_id", "sequence"),
        {"sqlite_autoincrement": True},
    )


class CallRecordStateModel(DatabaseBase):
    __tablename__ = "call_record_state"

    id = Column(Integer, primary_key=True)
    generation = Column(String(64), nullable=False)


class CallRecordOwnerModel(DatabaseBase):
    """Additive call-record attribution index (no ALTER on the old table).

    ``create_all`` cannot add columns to an existing ``call_records`` table,
    so owner attribution lives in this companion table keyed by the record id.
    Keep in sync with ``CallRecordRepository.append`` / ``delete`` /
    ``cleanup_before``; the backfill helper fills it for historical records.
    """

    __tablename__ = "call_record_owners"

    call_record_id = Column(String(64), primary_key=True)
    sequence = Column(Integer, nullable=False, default=0)
    owner_user_id = Column(String(64), nullable=False, default="")
    caller_scope = Column(String(16), nullable=False, default="system")

    __table_args__ = (
        Index("ix_call_record_owners_scope_sequence", "caller_scope", "sequence"),
        Index("ix_call_record_owners_owner_sequence", "owner_user_id", "sequence"),
    )


@dataclass(frozen=True)
class CallRecordWrite:
    payload: dict[str, Any]
    outcome: str
    endpoint: str = ""
    model: str = ""
    account_email: str = ""
    conversation_id: str = ""
    business_kind: str = ""
    search_text: str = ""


@dataclass(frozen=True)
class CallRecordQuery:
    type: str = ""
    start_date: str = ""
    end_date: str = ""
    outcomes: tuple[str, ...] = ()
    endpoint: str = ""
    model: str = ""
    account_email: str = ""
    conversation_id: str = ""
    search: str = ""
    # ``caller_scope`` (user/system) + owner filter come from the additive
    # call_record_owners index, never from payload JSON scans.
    caller_scope: str = ""
    owner_user_id: str = ""


@dataclass(frozen=True)
class CallRecordPage:
    items: list[dict[str, Any]]
    total: int
    facets: dict[str, dict[str, int]]
    outcomes: dict[str, int]
    image_count: int


class CallRecordCursorMismatch(RuntimeError):
    pass


class CallRecordRepository:
    def __init__(self, database_url: str | None = None) -> None:
        self.database_url = database_url or resolve_database_url()
        self.engine = initialize_application_database(self.database_url)
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO call_record_state (id, generation) "
                    "VALUES (1, :generation) ON CONFLICT (id) DO NOTHING"
                ),
                {"generation": uuid4().hex},
            )

    @staticmethod
    def _copy(payload: dict[str, Any]) -> dict[str, Any]:
        return copy.deepcopy(payload)

    @staticmethod
    def _clean(value: object) -> str:
        return str(value or "").strip()

    @classmethod
    def _row_payload(cls, row: CallRecordModel) -> dict[str, Any]:
        value = row.payload
        return cls._copy(value) if isinstance(value, dict) else {}

    @classmethod
    def _owner_fields(cls, payload: object) -> tuple[str, str]:
        """(owner_user_id, caller_scope) from the record detail."""
        if not isinstance(payload, dict):
            return "", "system"
        detail = payload.get("detail")
        source = detail if isinstance(detail, dict) else payload
        owner = cls._clean(source.get("owner_user_id"))
        return (owner, "user") if owner else ("", "system")

    @classmethod
    def _owner_row(cls, row: CallRecordModel) -> CallRecordOwnerModel:
        owner, scope = cls._owner_fields(row.payload)
        return CallRecordOwnerModel(
            call_record_id=row.id,
            sequence=int(row.sequence or 0),
            owner_user_id=owner,
            caller_scope=scope,
        )

    def _row(self, record: CallRecordWrite) -> CallRecordModel:
        payload = self._copy(record.payload)
        record_id = self._clean(payload.get("id")) or uuid4().hex
        event_time = self._clean(payload.get("time"))
        if not event_time:
            raise ValueError("call record time is required")
        payload["id"] = record_id
        return CallRecordModel(
            id=record_id,
            event_time=event_time,
            event_day=event_time[:10],
            type=self._clean(payload.get("type")),
            outcome=self._clean(record.outcome),
            endpoint=self._clean(record.endpoint),
            model=self._clean(record.model),
            account_email=self._clean(record.account_email),
            conversation_id=self._clean(record.conversation_id),
            business_kind=self._clean(record.business_kind),
            search_text=self._clean(record.search_text).lower(),
            payload=payload,
            inserted_at=datetime.now(timezone.utc),
        )

    def append(self, record: CallRecordWrite) -> dict[str, Any]:
        row = self._row(record)
        session = self.Session()
        try:
            session.add(row)
            session.flush()
            session.add(self._owner_row(row))
            session.commit()
            return self._copy(row.payload)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def append_many(self, records: Sequence[CallRecordWrite]) -> int:
        """Insert a batch in one transaction; skip duplicate ids on fallback."""
        if not records:
            return 0
        rows = [self._row(record) for record in records]
        session = self.Session()
        try:
            session.add_all(rows)
            session.flush()
            session.add_all([self._owner_row(row) for row in rows])
            session.commit()
            return len(rows)
        except Exception:
            session.rollback()
        finally:
            session.close()

        imported = 0
        session = self.Session()
        try:
            for row in rows:
                try:
                    session.add(row)
                    session.flush()
                    session.add(self._owner_row(row))
                    session.commit()
                    imported += 1
                except Exception:
                    session.rollback()
                    continue
        finally:
            session.close()
        return imported

    @staticmethod
    def _filters(query: CallRecordQuery) -> list[Any]:
        filters: list[Any] = []
        if query.type:
            filters.append(CallRecordModel.type == query.type)
        if query.start_date:
            filters.append(CallRecordModel.event_day >= query.start_date)
        if query.end_date:
            filters.append(CallRecordModel.event_day <= query.end_date)
        if query.outcomes:
            filters.append(CallRecordModel.outcome.in_(query.outcomes))
        if query.endpoint:
            filters.append(CallRecordModel.endpoint == query.endpoint)
        if query.model:
            filters.append(CallRecordModel.model == query.model)
        if query.account_email:
            filters.append(CallRecordModel.account_email == query.account_email)
        if query.conversation_id:
            filters.append(CallRecordModel.conversation_id == query.conversation_id)
        if query.search:
            filters.append(CallRecordModel.search_text.contains(query.search.lower()))
        return filters

    @staticmethod
    def _counts(
        session,
        column,
        filters: Sequence[Any],
        *,
        limit: int | None = None,
        join_owner: bool = False,
    ) -> dict[str, int]:
        """Group one facet column.

        ``limit`` (``None``/``0`` = unlimited) keeps only the most common
        values.  A facet such as ``accounts`` can hold thousands of one-off
        entries; shipping all of them made the console payload ~160KB larger
        on every poll.  Ties are ordered by value so the result is stable.
        """
        count = func.count(CallRecordModel.sequence)
        statement = select(column, count)
        if join_owner:
            statement = statement.join(
                CallRecordOwnerModel,
                CallRecordOwnerModel.call_record_id == CallRecordModel.id,
            )
        statement = (
            statement.where(*filters, func.trim(column) != "")
            .group_by(column)
            .order_by(count.desc(), column.asc())
        )
        if limit is not None and limit > 0:
            statement = statement.limit(int(limit))
        rows = session.execute(statement).all()
        return {str(key): int(value) for key, value in rows}

    @staticmethod
    def _limit_facet_counts(counts: dict[str, int], limit: int | None) -> dict[str, int]:
        if limit is None or limit <= 0:
            return counts
        ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        return dict(ordered[:limit])

    def list_page(
        self,
        query: CallRecordQuery,
        *,
        limit: int,
        offset: int,
        include_facets: bool = True,
        facet_limit: int | None = None,
    ) -> CallRecordPage:
        filters = self._filters(query)
        # User-scope queries join the additive attribution index.  Keeping
        # the join out of the default /api/logs path leaves its result set
        # and statistics unchanged.
        user_scope = bool(query.caller_scope or query.owner_user_id)
        if query.caller_scope:
            filters.append(CallRecordOwnerModel.caller_scope == query.caller_scope)
        if query.owner_user_id:
            filters.append(CallRecordOwnerModel.owner_user_id == query.owner_user_id)

        def scoped(statement):
            if user_scope:
                statement = statement.join(
                    CallRecordOwnerModel,
                    CallRecordOwnerModel.call_record_id == CallRecordModel.id,
                )
            return statement.where(*filters)

        session = self.Session()
        try:
            # One grouped scan feeds total, image_count and the outcome stats.
            # Previously this ran three count(*) queries and two identical
            # outcome GROUP BYs for every page request.
            outcome_count = func.count(CallRecordModel.sequence)
            image_total = func.coalesce(
                func.sum(case(
                    (
                        CallRecordModel.business_kind.in_((
                            "image_generation",
                            "image_edit",
                            "image_chat",
                        )),
                        1,
                    ),
                    else_=0,
                )),
                0,
            )
            outcome_rows = session.execute(
                scoped(select(CallRecordModel.outcome, outcome_count, image_total))
                .group_by(CallRecordModel.outcome)
                .order_by(outcome_count.desc(), CallRecordModel.outcome.asc())
            ).all()
            total = 0
            image_count = 0
            outcomes: dict[str, int] = {}
            for outcome, outcome_total, outcome_images in outcome_rows:
                count_value = int(outcome_total or 0)
                total += count_value
                image_count += int(outcome_images or 0)
                key = str(outcome or "")
                if key.strip():
                    outcomes[key] = count_value

            # Only the JSON payload is needed for the page.  Selecting the
            # column directly avoids hydrating 200 ORM rows and deep-copying
            # ~3MB of payload; the decoded dict is owned by this page and
            # build_call_summary never mutates it.
            if user_scope:
                payload_rows = session.execute(
                    scoped(select(CallRecordModel.payload, CallRecordOwnerModel.owner_user_id))
                    .order_by(CallRecordOwnerModel.sequence.desc())
                    .offset(max(0, int(offset)))
                    .limit(max(1, int(limit)))
                ).all()
                items = []
                for payload, owner in payload_rows:
                    item = payload if isinstance(payload, dict) else {}
                    item["_owner_user_id"] = str(owner or "")
                    items.append(item)
            else:
                payloads = session.scalars(
                    select(CallRecordModel.payload)
                    .where(*filters)
                    .order_by(CallRecordModel.sequence.desc())
                    .offset(max(0, int(offset)))
                    .limit(max(1, int(limit)))
                ).all()
                items = [value if isinstance(value, dict) else {} for value in payloads]

            if include_facets:
                facets = {
                    "statuses": self._limit_facet_counts(outcomes, facet_limit),
                    "endpoints": self._counts(
                        session, CallRecordModel.endpoint, filters,
                        limit=facet_limit, join_owner=user_scope,
                    ),
                    "models": self._counts(
                        session, CallRecordModel.model, filters,
                        limit=facet_limit, join_owner=user_scope,
                    ),
                    "accounts": self._counts(
                        session, CallRecordModel.account_email, filters,
                        limit=facet_limit, join_owner=user_scope,
                    ),
                }
            else:
                facets = {"statuses": {}, "endpoints": {}, "models": {}, "accounts": {}}
            return CallRecordPage(
                items=items,
                total=total,
                facets=facets,
                outcomes=outcomes,
                image_count=image_count,
            )
        finally:
            session.close()

    def get(self, record_id: str) -> dict[str, Any] | None:
        session = self.Session()
        try:
            row = session.scalar(
                select(CallRecordModel).where(CallRecordModel.id == self._clean(record_id))
            )
            return self._row_payload(row) if row is not None else None
        finally:
            session.close()

    def aggregate_public_status_outcomes(
        self,
        *,
        since: str,
        hourly: bool = False,
    ) -> list[dict[str, Any]]:
        """Aggregate call outcomes only by model (and optionally UTC+8 hour).

        The public status endpoint has no caller-controlled filter or sort
        expression: the service passes server-generated timestamps and this
        method keeps the projection to non-sensitive aggregate columns.
        """
        filters = [
            CallRecordModel.type == "call",
            CallRecordModel.event_time >= self._clean(since),
        ]
        count = func.count(CallRecordModel.sequence)
        hour = func.substr(CallRecordModel.event_time, 1, 13)
        if hourly:
            statement = (
                select(
                    CallRecordModel.model,
                    hour.label("hour"),
                    CallRecordModel.outcome,
                    count.label("count"),
                )
                .where(*filters)
                .group_by(CallRecordModel.model, hour, CallRecordModel.outcome)
            )
        else:
            statement = (
                select(
                    CallRecordModel.model,
                    CallRecordModel.outcome,
                    count.label("count"),
                )
                .where(*filters)
                .group_by(CallRecordModel.model, CallRecordModel.outcome)
            )
        session = self.Session()
        try:
            rows = session.execute(statement).all()
        finally:
            session.close()
        values: list[dict[str, Any]] = []
        for row in rows:
            if hourly:
                model, hour_key, outcome, amount = row
                values.append({
                    "model": str(model or ""),
                    "hour": str(hour_key or ""),
                    "outcome": str(outcome or ""),
                    "count": int(amount or 0),
                })
            else:
                model, outcome, amount = row
                values.append({
                    "model": str(model or ""),
                    "hour": "",
                    "outcome": str(outcome or ""),
                    "count": int(amount or 0),
                })
        return values

    def recent_call_payloads(
        self,
        *,
        since: str,
        limit: int = 20,
        outcomes: Sequence[str] = (),
    ) -> list[dict[str, Any]]:
        """Read a small newest-first batch for the anonymous status projection.

        Only the caller-projected fields are returned to the browser (see
        ``services.public_status_service``); raw payloads never leave this
        module. ``outcomes`` is an internal allowlist, not request input.
        """
        safe_limit = max(1, min(int(limit or 20), 200))
        filters = [
            CallRecordModel.type == "call",
            CallRecordModel.event_time >= self._clean(since),
        ]
        if outcomes:
            filters.append(CallRecordModel.outcome.in_(tuple(outcomes)))
        session = self.Session()
        try:
            payloads = session.scalars(
                select(CallRecordModel.payload)
                .where(*filters)
                .order_by(CallRecordModel.sequence.desc())
                .limit(safe_limit)
            ).all()
        finally:
            session.close()
        return [value if isinstance(value, dict) else {} for value in payloads]

    def state_fingerprint(self) -> tuple[int, int, str, int]:
        """Cheap (count, max sequence, cursor generation) token for read caches.

        Appends increase ``max(sequence)``; deletes and retention cleanup
        change the row count.  Both are cheap to read, so a cached page can be
        reused without a TTL while new/deleted logs stay visible immediately.

        The final element counts user-scope owner rows: the attribution index
        is additive and a backfill can change it without touching
        ``call_records``.
        """
        session = self.Session()
        try:
            row = session.execute(
                select(
                    func.count(CallRecordModel.sequence),
                    func.max(CallRecordModel.sequence),
                    select(CallRecordStateModel.generation)
                    .where(CallRecordStateModel.id == 1)
                    .scalar_subquery(),
                    select(func.count(CallRecordOwnerModel.call_record_id))
                    .where(CallRecordOwnerModel.caller_scope == "user")
                    .scalar_subquery(),
                )
            ).one()
            return (
                int(row[0] or 0),
                int(row[1] or 0),
                str(row[2] or ""),
                int(row[3] or 0),
            )
        finally:
            session.close()

    def user_emails(self, user_ids: Sequence[str]) -> dict[str, str]:
        """Resolve portal user ids to emails for one page of user logs."""
        ids = tuple(dict.fromkeys(
            self._clean(value) for value in user_ids if self._clean(value)
        ))
        if not ids:
            return {}
        from services.storage.user_center_models import UserAccountModel

        session = self.Session()
        try:
            rows = session.execute(
                select(UserAccountModel.id, UserAccountModel.email)
                .where(UserAccountModel.id.in_(ids))
            ).all()
            return {str(user_id): str(email or "") for user_id, email in rows}
        finally:
            session.close()

    def iter_records(self, *, type: str = "", newest_first: bool = False) -> Iterator[dict[str, Any]]:
        session = self.Session()
        try:
            statement = select(CallRecordModel)
            if type:
                statement = statement.where(CallRecordModel.type == type)
            order = CallRecordModel.sequence.desc() if newest_first else CallRecordModel.sequence.asc()
            for row in session.scalars(statement.order_by(order)).yield_per(500):
                yield self._row_payload(row)
        finally:
            session.close()

    def _generation(self, session) -> str:
        generation = session.scalar(
            select(CallRecordStateModel.generation).where(CallRecordStateModel.id == 1)
        )
        if not generation:
            raise RuntimeError("call record state is missing")
        return str(generation)

    def _rotate_generation(self, session) -> str:
        state = session.get(CallRecordStateModel, 1, with_for_update=True)
        if state is None:
            raise RuntimeError("call record state is missing")
        state.generation = uuid4().hex
        return str(state.generation)

    def current_cursor(self) -> dict[str, Any]:
        """Return the current append cursor without loading Call Record payloads."""
        session = self.Session()
        try:
            return {
                "generation": self._generation(session),
                "sequence": int(session.scalar(select(func.max(CallRecordModel.sequence))) or 0),
            }
        finally:
            session.close()

    @contextmanager
    def open_window(self, cursor: dict[str, Any] | None = None):
        session = self.Session()
        try:
            generation = self._generation(session)
            try:
                start_sequence = max(0, int((cursor or {}).get("sequence", 0)))
            except (TypeError, ValueError):
                raise CallRecordCursorMismatch("call record cursor sequence is invalid") from None
            if cursor is not None and self._clean(cursor.get("generation")) != generation:
                raise CallRecordCursorMismatch("call record generation changed")
            end_sequence = max(
                start_sequence,
                int(session.scalar(select(func.max(CallRecordModel.sequence))) or 0),
            )
            rows = session.scalars(
                select(CallRecordModel)
                .where(
                    CallRecordModel.type == "call",
                    CallRecordModel.sequence > start_sequence,
                    CallRecordModel.sequence <= end_sequence,
                )
                .order_by(CallRecordModel.sequence.asc())
            ).all()
            yield (
                (self._row_payload(row) for row in rows),
                {"generation": generation, "sequence": end_sequence},
            )
        finally:
            session.close()

    @contextmanager
    def hold_cursor(self, cursor: dict[str, Any]):
        session = self.Session()
        try:
            state = session.get(CallRecordStateModel, 1, with_for_update=True)
            if state is None or self._clean(state.generation) != self._clean(cursor.get("generation")):
                raise CallRecordCursorMismatch("call record generation changed")
            yield
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def delete(self, ids: Sequence[str], *, preserve_cursor: bool = False) -> int:
        target_ids = tuple(dict.fromkeys(self._clean(item) for item in ids if self._clean(item)))
        if not target_ids:
            return 0
        session = self.Session()
        try:
            session.execute(
                delete(CallRecordOwnerModel)
                .where(CallRecordOwnerModel.call_record_id.in_(target_ids))
            )
            result = session.execute(delete(CallRecordModel).where(CallRecordModel.id.in_(target_ids)))
            removed = max(0, int(result.rowcount or 0))
            if removed and not preserve_cursor:
                self._rotate_generation(session)
            session.commit()
            return removed
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def cleanup_before(
        self,
        cutoff_time: str,
        *,
        dry_run: bool,
        preserve_cursor: bool = False,
        record_type: str = "",
    ) -> dict[str, int]:
        """Delete records older than ``cutoff_time``.

        ``record_type`` restricts the pass to one log type (e.g. ``account``),
        which lets account diagnostics expire faster than business call logs
        without touching the shared retention setting.
        """
        session = self.Session()
        try:
            filters = [CallRecordModel.event_time < cutoff_time]
            if record_type:
                filters.append(CallRecordModel.type == record_type)
            filters = tuple(filters)
            rows = session.scalars(select(CallRecordModel).where(*filters)).all()
            removed = len(rows)
            removed_size_bytes = sum(
                len(json.dumps(self._row_payload(row), ensure_ascii=False).encode("utf-8"))
                for row in rows
            )
            kept = int(session.scalar(
                select(func.count(CallRecordModel.sequence)).where(*filters)
            ) or 0)
            if removed and not dry_run:
                session.execute(
                    delete(CallRecordOwnerModel).where(
                        CallRecordOwnerModel.sequence.in_(
                            select(CallRecordModel.sequence).where(*filters)
                        )
                    )
                )
                session.execute(delete(CallRecordModel).where(*filters))
                if not preserve_cursor:
                    self._rotate_generation(session)
            session.commit()
            return {
                "removed": removed,
                "kept": kept,
                "removed_size_bytes": removed_size_bytes,
            }
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
