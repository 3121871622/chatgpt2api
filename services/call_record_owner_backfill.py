"""Idempotent owner-attribution backfill for existing call records.

Owner attribution lives in the additive ``call_record_owners`` index (see
``services/storage/call_record_repository.py``); the old ``call_records``
table is never altered.  This helper fills the index for historical records
from only two reliable relations:

* ``portal_user_billing_records.call_id`` -> ``user_id`` (a billing row is
  created only for a completed call charged to that portal user; free calls
  get a zero-amount row too);
* the explicit ``owner_user_id`` on the auth key referenced by the record's
  ``key_id`` (user-portal API keys).  Cookie-session creative calls have
  ``key_id == ""`` and therefore rely on the billing relation only.

A new record may also already carry its own ``owner_user_id`` in the payload
(written at call time from the authenticated identity).  Records that cannot
be attributed with certainty are left without an owner and reported;
``key_name`` and ``account_email`` are never used as evidence.

Run once after deploying the code (safe to re-run; already-owned rows are
skipped, unresolved/conflicting rows are only reported again):

    python scripts/backfill_call_record_owners.py --dry-run
    python scripts/backfill_call_record_owners.py
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy import or_, select

from services.storage.call_record_repository import (
    CallRecordModel,
    CallRecordOwnerModel,
    CallRecordRepository,
)


def _clean(value: object) -> str:
    return str(value or "").strip()


def _detail(payload: object) -> Mapping[str, Any]:
    if not isinstance(payload, Mapping):
        return {}
    detail = payload.get("detail")
    return detail if isinstance(detail, Mapping) else payload


def payload_owner(payload: object) -> str:
    """Owner written at call time (present only on newly written records)."""
    return _clean(_detail(payload).get("owner_user_id"))


def payload_call_key(payload: object) -> tuple[str, str]:
    """(call_id, key_id) used to resolve a historical record."""
    detail = _detail(payload)
    call_id = _clean(detail.get("call_id"))
    key_id = _clean(detail.get("key_id"))
    return call_id, key_id


def billing_owner_map(repository: CallRecordRepository) -> dict[str, str]:
    """call_id -> portal user_id from the billing records."""
    from services.storage.user_center_models import UserBillingRecordModel

    session = repository.Session()
    try:
        rows = session.execute(
            select(UserBillingRecordModel.call_id, UserBillingRecordModel.user_id)
        ).all()
    finally:
        session.close()
    return {
        _clean(call_id): _clean(user_id)
        for call_id, user_id in rows
        if _clean(call_id) and _clean(user_id)
    }


def auth_key_owner_map() -> dict[str, str]:
    """key id -> owner user id for user-portal API keys (admin keys excluded)."""
    from services.auth_service import auth_service

    owners: dict[str, str] = {}
    for item in auth_service.list_keys():
        if str(item.get("role") or "").strip().lower() != "user":
            continue
        key_id = _clean(item.get("id"))
        owner = _clean(item.get("owner_user_id"))
        if key_id and owner:
            owners[key_id] = owner
    return owners


def backfill_call_record_owners(
    repository: CallRecordRepository | None = None,
    *,
    billing_owners: Mapping[str, str] | None = None,
    auth_key_owners: Mapping[str, str] | None = None,
    dry_run: bool = False,
    limit: int = 0,
    batch_size: int = 500,
) -> dict[str, Any]:
    """Fill ``call_record_owners`` for records that have no owner yet.

    Returns a small report (counts).  ``dry_run`` previews the same counts
    without committing anything.  Re-running is a no-op once rows are filled;
    conflicting or unattributable records stay untouched and are re-reported.
    """
    repository = repository or CallRecordRepository()
    billing = dict(billing_owners) if billing_owners is not None else billing_owner_map(repository)
    key_owners = (
        dict(auth_key_owners) if auth_key_owners is not None else auth_key_owner_map()
    )
    stats: dict[str, Any] = {
        "dry_run": bool(dry_run),
        "scanned": 0,
        "filled": 0,
        "filled_by_payload": 0,
        "filled_by_billing": 0,
        "filled_by_key": 0,
        "conflicts": 0,
        "unresolved": 0,
        "skipped_owned": 0,
    }
    remaining = max(0, int(limit or 0))
    safe_batch = max(1, min(int(batch_size or 500), 2000))
    last_sequence = 0

    while True:
        take = safe_batch if remaining <= 0 else min(safe_batch, remaining)
        session = repository.Session()
        try:
            rows = session.execute(
                select(
                    CallRecordModel.sequence,
                    CallRecordModel.id,
                    CallRecordModel.payload,
                )
                .outerjoin(
                    CallRecordOwnerModel,
                    CallRecordOwnerModel.call_record_id == CallRecordModel.id,
                )
                .where(
                    CallRecordModel.sequence > last_sequence,
                    or_(
                        CallRecordOwnerModel.call_record_id.is_(None),
                        CallRecordOwnerModel.owner_user_id == "",
                    ),
                )
                .order_by(CallRecordModel.sequence.asc())
                .limit(take)
            ).all()
            if not rows:
                break
            last_sequence = int(rows[-1][0] or 0)
            for sequence, record_id, payload in rows:
                stats["scanned"] += 1
                if remaining > 0:
                    remaining -= 1

                call_id, key_id = payload_call_key(payload)
                candidates: dict[str, str] = {}
                own = payload_owner(payload)
                if own:
                    candidates["payload"] = own
                if call_id and billing.get(call_id):
                    candidates["billing"] = billing[call_id]
                if key_id and key_owners.get(key_id):
                    candidates["key"] = key_owners[key_id]

                owners = set(candidates.values())
                if len(owners) > 1:
                    stats["conflicts"] += 1
                    continue
                if not owners:
                    stats["unresolved"] += 1
                    continue
                source, owner = next(iter(candidates.items()))
                row = session.get(CallRecordOwnerModel, record_id)
                if row is None:
                    row = CallRecordOwnerModel(call_record_id=record_id)
                    session.add(row)
                row.sequence = int(sequence or 0)
                row.owner_user_id = owner
                row.caller_scope = "user"
                stats["filled"] += 1
                stats[f"filled_by_{source}"] += 1

            if dry_run:
                session.rollback()
            else:
                session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
        if remaining == 0 and limit:
            break

    return stats
