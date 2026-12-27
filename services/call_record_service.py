from __future__ import annotations

from collections import OrderedDict
from collections.abc import Iterator
from datetime import timedelta
from threading import Lock
from typing import Any
from uuid import uuid4

from services.call_view import (
    build_call_detail,
    build_call_summary,
    call_business_kind,
    call_outcome,
)
from services.storage.call_record_repository import (
    CallRecordQuery,
    CallRecordRepository,
    CallRecordWrite,
)
from utils.diagnostics import scrub_diagnostic_value
from utils.timezone import beijing_now, beijing_now_str


LOG_TYPE_CALL = "call"
LOG_TYPE_ACCOUNT = "account"
# Call records are append-only, so a summary keyed by record id never goes
# stale.  Console polls re-fetch page 1; caching the projected summary avoids
# ~35ms of identical build_call_summary() work on every 200-row request.
_SUMMARY_CACHE_LIMIT = 2048
# Identical console polls (default: every 15s) can reuse the whole page while
# the database fingerprint is unchanged.  Any append/delete/cleanup changes
# the fingerprint, so this is not a TTL and never hides fresh logs.
_PAGE_CACHE_LIMIT = 8


class CallRecordService:
    def __init__(
        self,
        repository: CallRecordRepository | None = None,
        *,
        database_url: str | None = None,
    ) -> None:
        if repository is not None and database_url is not None:
            raise ValueError("provide repository or database_url, not both")
        self.repository = repository or CallRecordRepository(database_url)
        self._summary_cache: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._summary_cache_lock = Lock()
        self._page_cache: OrderedDict[tuple[Any, ...], tuple[tuple[int, int, str], dict[str, Any]]] = OrderedDict()
        self._page_cache_lock = Lock()

    def _summaries(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Project page rows to console summaries, reusing immutable results."""
        summaries: list[dict[str, Any]] = []
        for item in items:
            key = self._clean(item.get("id"))
            summary: dict[str, Any] | None = None
            if key:
                with self._summary_cache_lock:
                    summary = self._summary_cache.get(key)
                    if summary is not None:
                        self._summary_cache.move_to_end(key)
            if summary is None:
                summary = build_call_summary(item)
                if key:
                    with self._summary_cache_lock:
                        self._summary_cache[key] = summary
                        self._summary_cache.move_to_end(key)
                        while len(self._summary_cache) > _SUMMARY_CACHE_LIMIT:
                            self._summary_cache.popitem(last=False)
            summaries.append(summary)
        return summaries

    @staticmethod
    def _clean(value: object) -> str:
        return str(value or "").strip()

    @staticmethod
    def _detail_value(item: dict[str, Any], key: str, default: object = "") -> object:
        detail = item.get("detail")
        if isinstance(detail, dict):
            value = detail.get(key)
            if value not in (None, ""):
                return value
        value = item.get(key)
        return default if value in (None, "") else value

    @classmethod
    def _search_text(cls, item: dict[str, Any]) -> str:
        return " ".join(
            cls._clean(value)
            for value in (
                item.get("id"),
                item.get("time"),
                item.get("type"),
                item.get("summary"),
                cls._detail_value(item, "endpoint"),
                cls._detail_value(item, "model"),
                cls._detail_value(item, "status"),
                cls._detail_value(item, "key_id"),
                cls._detail_value(item, "key_name"),
                cls._detail_value(item, "owner_user_id"),
                cls._detail_value(item, "account_email"),
                cls._detail_value(item, "conversation_id"),
                cls._detail_value(item, "request_text"),
                cls._detail_value(item, "request_text_full"),
                cls._detail_value(item, "error"),
                cls._detail_value(item, "error_code"),
                cls._detail_value(item, "reason"),
                cls._detail_value(item, "stage"),
            )
        )

    def append_item(self, item: dict[str, Any]) -> dict[str, Any]:
        return self.repository.append(self._write_for(item))

    def append_items(self, items: list[dict[str, Any]]) -> int:
        """Bulk insert (used by legacy log import); one commit per batch."""
        writes = [self._write_for(item) for item in items]
        return self.repository.append_many(writes)

    def _write_for(self, item: dict[str, Any]) -> CallRecordWrite:
        persisted = dict(item)
        persisted.setdefault("id", uuid4().hex)
        persisted.setdefault("time", beijing_now_str())
        if persisted.get("type") == LOG_TYPE_ACCOUNT:
            sanitized = scrub_diagnostic_value(persisted)
            persisted = sanitized if isinstance(sanitized, dict) else persisted
        return CallRecordWrite(
            payload=persisted,
            outcome=call_outcome(persisted),
            endpoint=self._clean(self._detail_value(persisted, "endpoint")),
            model=self._clean(self._detail_value(persisted, "model")),
            account_email=self._clean(self._detail_value(persisted, "account_email")),
            conversation_id=self._clean(self._detail_value(persisted, "conversation_id")),
            business_kind=call_business_kind(persisted),
            search_text=self._search_text(persisted),
        )

    def add(
        self,
        type: str,
        summary: str = "",
        detail: dict[str, Any] | None = None,
        **data: Any,
    ) -> None:
        self.append_item({
            "id": uuid4().hex,
            "time": beijing_now_str(),
            "type": type,
            "summary": summary,
            "detail": detail or data,
        })

    @staticmethod
    def _outcomes(status: str) -> tuple[str, ...]:
        normalized = str(status or "").strip().lower()
        if normalized == "success":
            return ("success", "partial_success")
        if normalized == "failed":
            return ("failed",)
        if normalized == "limited":
            return ("rate_limited",)
        return ()

    def _query(
        self,
        *,
        type: str = "",
        start_date: str = "",
        end_date: str = "",
        status: str = "",
        endpoint: str = "",
        model: str = "",
        account: str = "",
        conversation_id: str = "",
        search: str = "",
        caller_scope: str = "",
        owner_user_id: str = "",
    ) -> CallRecordQuery:
        return CallRecordQuery(
            type=self._clean(type),
            start_date=self._clean(start_date),
            end_date=self._clean(end_date),
            outcomes=self._outcomes(status),
            endpoint=self._clean(endpoint),
            model=self._clean(model),
            account_email=self._clean(account),
            conversation_id=self._clean(conversation_id),
            search=self._clean(search),
            caller_scope=self._clean(caller_scope).lower(),
            owner_user_id=self._clean(owner_user_id),
        )

    def list(
        self,
        type: str = "",
        start_date: str = "",
        end_date: str = "",
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        page = self.repository.list_page(
            self._query(type=type, start_date=start_date, end_date=end_date),
            limit=max(1, int(limit)),
            offset=0,
            include_facets=False,
        )
        return page.items

    def list_page(
        self,
        *,
        type: str = "",
        start_date: str = "",
        end_date: str = "",
        status: str = "",
        endpoint: str = "",
        model: str = "",
        account: str = "",
        conversation_id: str = "",
        search: str = "",
        limit: int = 200,
        offset: int = 0,
        include_facets: bool = True,
        facet_limit: int = 200,
        caller_scope: str = "",
        owner_user_id: str = "",
        with_user_identity: bool = False,
    ) -> dict[str, Any]:
        safe_limit = max(1, min(int(limit or 200), 20000))
        safe_offset = max(0, int(offset or 0))
        safe_facet_limit = max(0, min(int(facet_limit or 0), 20000))
        owner_filter = self._clean(owner_user_id)
        precise = any(self._clean(value) for value in (
            start_date,
            end_date,
            status,
            endpoint,
            model,
            account,
            conversation_id,
            search,
            owner_filter,
        ))
        query = self._query(
            type=type,
            start_date=start_date,
            end_date=end_date,
            status=status,
            endpoint=endpoint,
            model=model,
            account=account,
            conversation_id=conversation_id,
            search=search,
            caller_scope=caller_scope,
            owner_user_id=owner_filter,
        )
        cache_key = (
            query,
            safe_limit,
            safe_offset,
            bool(include_facets),
            safe_facet_limit,
            bool(with_user_identity),
        )
        fingerprint = self.repository.state_fingerprint()
        with self._page_cache_lock:
            cached = self._page_cache.get(cache_key)
            if cached is not None and cached[0] == fingerprint:
                self._page_cache.move_to_end(cache_key)
                return cached[1]
        page = self.repository.list_page(
            query,
            limit=safe_limit,
            offset=safe_offset,
            include_facets=bool(include_facets),
            facet_limit=safe_facet_limit,
        )
        outcomes = page.outcomes
        total_scope = "filtered" if precise else ("type" if type else "all")
        summaries = self._summaries(page.items)
        if with_user_identity:
            owners = [self._clean(item.get("_owner_user_id")) for item in page.items]
            emails = self.repository.user_emails(owners)
            summaries = [
                {
                    **summary,
                    "user_id": owner,
                    "user_email": emails.get(owner, ""),
                }
                for summary, owner in zip(summaries, owners)
            ]
        result = {
            "items": summaries,
            "total": page.total,
            "limit": safe_limit,
            "offset": safe_offset,
            "has_more": safe_offset + len(page.items) < page.total,
            "facets": page.facets,
            "stats": {
                "total": page.total,
                "success": int(outcomes.get("success", 0)) + int(outcomes.get("partial_success", 0)),
                "text_review": int(outcomes.get("text_review", 0)),
                "failed": int(outcomes.get("failed", 0)),
                "limited": int(outcomes.get("rate_limited", 0)),
                "image": page.image_count,
            },
            "facets_scope": "filtered",
            "stats_scope": "filtered",
            "total_scope": total_scope,
        }
        with self._page_cache_lock:
            self._page_cache[cache_key] = (fingerprint, result)
            self._page_cache.move_to_end(cache_key)
            while len(self._page_cache) > _PAGE_CACHE_LIMIT:
                self._page_cache.popitem(last=False)
        return result

    def get_detail(self, log_id: str) -> dict[str, Any] | None:
        item = self.repository.get(self._clean(log_id))
        return build_call_detail(item) if item is not None else None

    def delete(self, ids: list[str]) -> dict[str, int]:
        return {"removed": self.repository.delete(ids, preserve_cursor=True)}

    def iter_items(self, *, type: str = "") -> Iterator[dict[str, Any]]:
        return self.repository.iter_records(type=self._clean(type))

    def iter_call_items_reverse(self) -> Iterator[dict[str, Any]]:
        return self.repository.iter_records(type=LOG_TYPE_CALL, newest_first=True)

    def open_call_window(self, cursor: dict[str, Any] | None = None):
        return self.repository.open_window(cursor)

    def current_call_cursor(self) -> dict[str, Any]:
        return self.repository.current_cursor()

    def hold_call_cursor(self, cursor: dict[str, Any]):
        return self.repository.hold_cursor(cursor)

    def _cleanup_old(
        self,
        retention_hours: int,
        *,
        dry_run: bool,
        preserve_cursor: bool = False,
        record_type: str = "",
    ) -> dict[str, int | bool]:
        try:
            hours = max(1, int(retention_hours))
        except (TypeError, ValueError):
            hours = 24
        cutoff_time = (beijing_now() - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
        result = self.repository.cleanup_before(
            cutoff_time,
            dry_run=dry_run,
            preserve_cursor=preserve_cursor,
            record_type=record_type,
        )
        return {**result, "dry_run": dry_run, "record_type": record_type or "all"}

    def preview_cleanup_old(
        self,
        retention_hours: int,
        *,
        record_type: str = "",
    ) -> dict[str, int | bool]:
        return self._cleanup_old(
            retention_hours,
            dry_run=True,
            record_type=record_type,
        )

    def cleanup_old(
        self,
        retention_hours: int,
        *,
        preserve_cursor: bool = False,
        record_type: str = "",
    ) -> dict[str, int | bool]:
        return self._cleanup_old(
            retention_hours,
            dry_run=False,
            preserve_cursor=preserve_cursor,
            record_type=record_type,
        )
