"""Periodic cleanup of dead (AT+RT invalid) accounts.

``POST /api/accounts/credential-cleanup`` removes accounts whose access token and
refresh token are both confirmed invalid, but it needs an operator click.  Batch
revocation waves outpace the lifecycle watcher (measured 2026-11-28: 71, then 90,
then 70 dead accounts within a few hours, each batch needing a manual run), so this
scheduler replays the same strict-class deletion every 10 minutes and leaves the
admin endpoint untouched for manual or "all" scope runs.
"""
from __future__ import annotations

import threading
from typing import Any

from services.account_service import account_service
from utils.log import logger

ACCOUNT_CLEANUP_INTERVAL_SECS = 600.0
ACCOUNT_CLEANUP_MIN_CANDIDATES = 20
ACCOUNT_CLEANUP_STARTUP_DELAY_SECS = 90.0
ACCOUNT_CLEANUP_STOP_TICK_SECS = 5.0


def run_strict_cleanup_once(
    service: Any = None,
    *,
    min_candidates: int = ACCOUNT_CLEANUP_MIN_CANDIDATES,
) -> dict[str, Any]:
    """Run one strict cleanup pass; never raises so the scheduler keeps ticking."""
    target = service if service is not None else account_service
    try:
        result = target.auto_cleanup_strict_credentials(
            min_candidates=min_candidates,
        )
    except Exception as exc:  # noqa: BLE001 - scheduled job must survive
        logger.error({"event": "account_strict_cleanup_failed", "error": str(exc)})
        return {"removed": 0, "candidates": 0, "error": str(exc)}
    if int(result.get("removed") or 0):
        logger.info(
            {
                "event": "account_strict_cleanup_batch",
                "removed": int(result.get("removed") or 0),
                "candidates": int(result.get("candidates") or 0),
            }
        )
    return result


def start_account_cleanup_scheduler(
    stop_event: threading.Event,
    *,
    interval_secs: float = ACCOUNT_CLEANUP_INTERVAL_SECS,
    startup_delay_secs: float = ACCOUNT_CLEANUP_STARTUP_DELAY_SECS,
    min_candidates: int = ACCOUNT_CLEANUP_MIN_CANDIDATES,
    service: Any = None,
) -> threading.Thread:
    def worker() -> None:
        if stop_event.wait(max(0.0, float(startup_delay_secs))):
            return
        while not stop_event.is_set():
            run_strict_cleanup_once(service, min_candidates=min_candidates)
            remaining = max(1.0, float(interval_secs))
            while remaining > 0 and not stop_event.is_set():
                tick = min(ACCOUNT_CLEANUP_STOP_TICK_SECS, remaining)
                if stop_event.wait(tick):
                    return
                remaining -= tick

    thread = threading.Thread(
        target=worker,
        name="account-cleanup-scheduler",
        daemon=True,
    )
    thread.start()
    return thread
