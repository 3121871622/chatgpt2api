from __future__ import annotations

import asyncio

import pytest

from services.admission import (
    AdmissionGate,
    AdmissionTimeout,
    base_limit_for_cores,
    reset_admission_gate,
    resolve_base_limit,
)


def test_base_limit_scales_with_cores() -> None:
    assert base_limit_for_cores(2) == 64
    assert base_limit_for_cores(32) == 512
    assert base_limit_for_cores(64) == 1024
    assert base_limit_for_cores(128) == 2048
    assert base_limit_for_cores(10000) == 4096


def test_env_override(monkeypatch) -> None:
    monkeypatch.setenv("QINGMENG_MAX_REQUEST_CONCURRENCY", "777")
    assert resolve_base_limit() == 777
    monkeypatch.setenv("QINGMENG_MAX_REQUEST_CONCURRENCY", "nope")
    assert resolve_base_limit() >= 64


def test_gate_limits_concurrency() -> None:
    async def scenario() -> None:
        gate = AdmissionGate(limit_getter=lambda: 2, queue_timeout_seconds=0.05, minimum=1)
        active = 0
        peak = 0

        async def worker() -> None:
            nonlocal active, peak
            try:
                await gate.acquire()
            except AdmissionTimeout:
                return
            try:
                active += 1
                peak = max(peak, active)
                await asyncio.sleep(0.08)
                active -= 1
            finally:
                gate.release()

        await asyncio.gather(*(worker() for _ in range(6)))
        stats = gate.stats()
        assert peak <= 2
        assert stats["rejected_total"] >= 1
        assert stats["inflight"] == 0

    asyncio.run(scenario())


def test_release_wakes_waiter() -> None:
    async def scenario() -> None:
        gate = AdmissionGate(limit_getter=lambda: 1, queue_timeout_seconds=1.0, minimum=1)
        assert await gate.acquire()
        waiter = asyncio.create_task(gate.acquire(1.0))
        await asyncio.sleep(0.02)
        assert not waiter.done()
        gate.release()
        assert await asyncio.wait_for(waiter, timeout=0.5) is True
        gate.release()

    asyncio.run(scenario())


def test_timeout_raises() -> None:
    async def scenario() -> None:
        gate = AdmissionGate(limit_getter=lambda: 1, queue_timeout_seconds=0.01, minimum=1)
        await gate.acquire()
        with pytest.raises(AdmissionTimeout):
            await gate.acquire(0.01)
        gate.release()

    asyncio.run(scenario())


def test_singleton_bound_to_governor() -> None:
    reset_admission_gate()
    from services.admission import admission_gate

    gate = admission_gate()
    assert gate.limit() >= 64
