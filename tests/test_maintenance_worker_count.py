"""Background maintenance pools must stay bounded (1.9.47)."""

from services.account_processing import (
    MAINTENANCE_WORKER_CAP,
    account_processing_worker_count,
    maintenance_worker_count,
)


def test_maintenance_worker_pool_is_bounded() -> None:
    assert MAINTENANCE_WORKER_CAP == 16
    assert maintenance_worker_count(0) == 0
    assert maintenance_worker_count(1) == 1
    assert maintenance_worker_count(3) == 3
    assert maintenance_worker_count(200) == MAINTENANCE_WORKER_CAP
    assert maintenance_worker_count(10_000) == MAINTENANCE_WORKER_CAP


def test_foreground_pool_keeps_global_limit() -> None:
    # The cap must not leak into foreground batch sizing.
    assert account_processing_worker_count(200) >= MAINTENANCE_WORKER_CAP
