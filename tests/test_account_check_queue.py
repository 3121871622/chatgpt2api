from __future__ import annotations

import threading
import time

import pytest

from services.account_check_queue import (
    KIND_CHECK,
    KIND_REFRESH,
    STATE_CANCELLED,
    STATE_DONE,
    AccountJobQueue,
)


def _wait_until(predicate, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def _queue(workers: int = 4) -> AccountJobQueue:
    queue = AccountJobQueue(worker_target=lambda: workers, name="test-queue")
    queue.start()
    return queue


def test_job_processes_every_token() -> None:
    queue = _queue()
    seen: list[str] = []
    lock = threading.Lock()

    def worker(token: str) -> None:
        with lock:
            seen.append(token)
        time.sleep(0.001)

    job = queue.submit(kind=KIND_CHECK, tokens=[f"t{index}" for index in range(200)], worker=worker)
    assert _wait_until(lambda: (queue.job(job["job_id"]) or {}).get("state") == STATE_DONE)
    status = queue.job(job["job_id"])
    assert status is not None
    assert status["processed"] == 200
    assert status["failed"] == 0
    assert sorted(seen) == sorted(f"t{index}" for index in range(200))
    queue.stop()


def test_worker_exception_is_recorded_not_fatal() -> None:
    queue = _queue(workers=2)

    def worker(token: str) -> None:
        if token == "bad":
            raise RuntimeError("upstream exploded")

    job = queue.submit(kind=KIND_CHECK, tokens=["ok", "bad", "ok2"], worker=worker)
    assert _wait_until(lambda: (queue.job(job["job_id"]) or {}).get("state") == STATE_DONE)
    status = queue.job(job["job_id"])
    assert status["failed"] == 1
    assert status["processed"] == 3
    assert status["errors"][0]["token_hint"].endswith("***")
    queue.stop()


def test_cancel_stops_remaining_tokens() -> None:
    queue = _queue(workers=1)
    release = threading.Event()

    def worker(token: str) -> None:
        if token == "t0":
            release.wait(2)

    job = queue.submit(kind=KIND_CHECK, tokens=[f"t{index}" for index in range(50)], worker=worker)
    assert _wait_until(lambda: (queue.job(job["job_id"]) or {}).get("state") == "running")
    assert queue.cancel(job["job_id"]) is True
    release.set()
    assert _wait_until(lambda: (queue.job(job["job_id"]) or {}).get("finished_at") is not None)
    status = queue.job(job["job_id"])
    assert status["state"] == STATE_CANCELLED
    assert status["processed"] + status["skipped"] == 50
    queue.stop()


def test_lanes_do_not_block_each_other() -> None:
    queue = _queue(workers=2)
    gate = threading.Event()
    refreshed: list[str] = []

    def slow_check(token: str) -> None:
        gate.wait(2)

    def refresh(token: str) -> None:
        refreshed.append(token)

    check_job = queue.submit(
        kind=KIND_CHECK,
        tokens=[f"c{index}" for index in range(40)],
        worker=slow_check,
    )
    refresh_job = queue.submit(
        kind=KIND_REFRESH,
        tokens=["r1", "r2"],
        worker=refresh,
    )
    assert _wait_until(lambda: len(refreshed) == 2, timeout=10)
    assert (queue.job(refresh_job["job_id"]) or {}).get("state") == STATE_DONE
    gate.set()
    assert _wait_until(lambda: (queue.job(check_job["job_id"]) or {}).get("state") == STATE_DONE, timeout=10)
    queue.stop()


def test_finish_hook_receives_final_payload() -> None:
    queue = _queue()
    finished: list[dict] = []

    def worker(token: str) -> None:
        return None

    job = queue.submit(
        kind=KIND_CHECK,
        tokens=["a", "b"],
        worker=worker,
        on_finish=lambda _job, payload: finished.append(payload),
    )
    assert _wait_until(lambda: bool(finished))
    assert finished[0]["job_id"] == job["job_id"]
    assert finished[0]["state"] == STATE_DONE
    queue.stop()


def test_submit_rejects_empty_selection() -> None:
    queue = _queue()
    with pytest.raises(ValueError):
        queue.submit(kind=KIND_CHECK, tokens=[], worker=lambda token: None)
    queue.stop()


def test_queue_reports_stats() -> None:
    queue = _queue()
    stats = queue.stats()
    assert stats["workers"] >= 1
    assert stats["worker_target"] == 4
    assert stats["active_jobs"] == 0
    queue.stop()


def test_max_active_caps_one_job_without_occupying_the_worker_pool() -> None:
    queue = _queue(workers=4)
    gate = threading.Event()
    release = threading.Event()
    state_lock = threading.Lock()
    check_active = 0
    peak_check_active = 0
    refreshed: list[str] = []

    def slow_check(token: str) -> None:
        nonlocal check_active, peak_check_active
        with state_lock:
            check_active += 1
            peak_check_active = max(peak_check_active, check_active)
        gate.set()
        release.wait(3)
        with state_lock:
            check_active -= 1

    def refresh(token: str) -> None:
        refreshed.append(token)

    check_job = queue.submit(
        kind=KIND_CHECK,
        tokens=[f"c{index}" for index in range(10)],
        worker=slow_check,
        max_active=1,
    )
    assert gate.wait(3), "the capped job never started a token"
    assert check_active == 1

    # Three of the four workers must remain available for another lane while
    # the capped check job still has nine tokens queued.
    refresh_job = queue.submit(
        kind=KIND_REFRESH,
        tokens=["r1", "r2"],
        worker=refresh,
    )
    assert _wait_until(lambda: sorted(refreshed) == ["r1", "r2"], timeout=3)
    assert (queue.job(refresh_job["job_id"]) or {}).get("state") == STATE_DONE
    assert (queue.job(check_job["job_id"]) or {}).get("state") == "running"

    release.set()
    assert _wait_until(
        lambda: (queue.job(check_job["job_id"]) or {}).get("state") == STATE_DONE,
        timeout=8,
    )
    status = queue.job(check_job["job_id"])
    assert status is not None
    assert status["processed"] == 10
    assert status["failed"] == 0
    assert status["max_active"] == 1
    assert peak_check_active == 1
    queue.stop()


def test_max_active_zero_keeps_full_worker_concurrency() -> None:
    queue = _queue(workers=4)
    state_lock = threading.Lock()
    active = 0
    peak = 0
    reached = threading.Event()
    release = threading.Event()

    def worker(token: str) -> None:
        nonlocal active, peak
        with state_lock:
            active += 1
            peak = max(peak, active)
            if active >= 4:
                reached.set()
        release.wait(3)
        with state_lock:
            active -= 1

    job = queue.submit(
        kind=KIND_CHECK,
        tokens=[f"t{index}" for index in range(8)],
        worker=worker,
        max_active=0,
    )
    assert reached.wait(3), "max_active=0 must let every worker run concurrently"
    assert (queue.job(job["job_id"]) or {}).get("max_active") == 0
    release.set()
    assert _wait_until(
        lambda: (queue.job(job["job_id"]) or {}).get("state") == STATE_DONE,
        timeout=5,
    )
    assert peak == 4
    queue.stop()


def test_cancel_a_capped_job_still_skips_queued_tokens() -> None:
    queue = _queue(workers=4)
    gate = threading.Event()
    release = threading.Event()

    def worker(token: str) -> None:
        if token == "t0":
            gate.set()
            release.wait(3)

    job = queue.submit(
        kind=KIND_CHECK,
        tokens=[f"t{index}" for index in range(50)],
        worker=worker,
        max_active=1,
    )
    assert gate.wait(3)
    assert queue.cancel(job["job_id"]) is True
    release.set()
    assert _wait_until(
        lambda: (queue.job(job["job_id"]) or {}).get("finished_at") is not None,
        timeout=5,
    )
    # With spare workers the cancelled job may finalize while t0 is still
    # running; the active token is counted once its worker returns.
    assert _wait_until(
        lambda: sum(
            int((queue.job(job["job_id"]) or {}).get(key) or 0)
            for key in ("processed", "skipped")
        )
        == 50,
        timeout=5,
    )
    status = queue.job(job["job_id"])
    assert status is not None
    assert status["state"] == STATE_CANCELLED
    assert status["processed"] + status["skipped"] == 50
    queue.stop()


def test_capped_job_does_not_starve_a_later_job_in_the_same_lane() -> None:
    queue = _queue(workers=4)
    first_started = threading.Event()
    second_started = threading.Event()
    release = threading.Event()

    def first_worker(token: str) -> None:
        first_started.set()
        release.wait(3)

    def second_worker(token: str) -> None:
        second_started.set()

    first_job = queue.submit(
        kind=KIND_CHECK,
        tokens=[f"first-{index}" for index in range(8)],
        worker=first_worker,
        max_active=1,
    )
    second_job = queue.submit(
        kind=KIND_CHECK,
        tokens=["second-0", "second-1"],
        worker=second_worker,
        max_active=1,
    )
    assert first_started.wait(3)
    assert second_started.wait(3), "a capped first job must not block the next job"
    assert _wait_until(
        lambda: (queue.job(second_job["job_id"]) or {}).get("state") == STATE_DONE,
        timeout=3,
    )
    assert (queue.job(first_job["job_id"]) or {}).get("state") == "running"
    release.set()
    assert _wait_until(
        lambda: (queue.job(first_job["job_id"]) or {}).get("state") == STATE_DONE,
        timeout=8,
    )
    queue.stop()
