#!/usr/bin/env python3
"""Idempotent backfill of the call-record owner index (portal user logs).

Run inside the app runtime (the same environment as the server, so the
Application Database env/DATABASE_URL is visible):

    python scripts/backfill_call_record_owners.py --dry-run   # preview only
    python scripts/backfill_call_record_owners.py             # apply

Only reliable relations are used: ``portal_user_billing_records.call_id`` and
the explicit owner on the auth key referenced by ``key_id``.  Records that
cannot be attributed with certainty are left unowned (still visible in the
total /api/logs) and only counted in the report.  Re-running is safe.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.call_record_owner_backfill import backfill_call_record_owners
from services.storage.call_record_repository import CallRecordRepository


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Backfill call_record_owners from billing/auth-key relations"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="count what would be filled without writing",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="only scan this many candidate records (0 = all)",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=500,
        help="records per transaction (default 500)",
    )
    args = parser.parse_args(argv)

    report = backfill_call_record_owners(
        CallRecordRepository(),
        dry_run=args.dry_run,
        limit=max(0, int(args.limit or 0)),
        batch_size=args.batch_size,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
