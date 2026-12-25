from __future__ import annotations

from services.adaptive_governor import (
    LEVEL_CRITICAL,
    LEVEL_NORMAL,
    MODE_MANUAL,
    AdaptiveGovernor,
)


class _Clock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _governor(settings: dict | None = None, base: dict | None = None) -> tuple[AdaptiveGovernor, _Clock]:
    clock = _Clock()
    config = {
        "enabled": True,
        "mode": "auto",
        "cpu_high": 85,
        "mem_high": 90,
        "cpu_low": 70,
        "mem_low": 80,
        "restore_hold_seconds": 300,
        "sample_interval_seconds": 5,
        "min_scale_percent": 20,
        "hardware_override": "auto",
    }
    config.update(settings or {})
    governor = AdaptiveGovernor(
        settings_getter=lambda: config,
        base_getter=lambda: (base or {"account_processing_concurrency": 200, "worker_threads": 100}),
        clock=clock,
    )
    return governor, clock


def test_initial_state_is_full_speed() -> None:
    governor, _clock = _governor()
    snapshot = governor.snapshot()
    assert snapshot["scale"] == 1.0
    assert snapshot["level"] == LEVEL_NORMAL
    assert governor.effective_limit(200) == 200


def test_cpu_overload_downgrades_one_step() -> None:
    governor, _clock = _governor()
    governor.evaluate_sample(86.0, 40.0)
    assert governor.scale() == 0.75
    assert governor.snapshot()["level"] in {"warning", "critical"}
    assert governor.effective_limit(200) == 150


def test_high_load_average_alone_never_downgrades() -> None:
    governor, _clock = _governor()
    # Host-wide load can be huge (other containers / IO wait) while this
    # service is far below its CPU watermark; it must not trigger a downgrade.
    governor.evaluate_sample(60.0, 40.0, load_average=100.0)
    assert governor.scale() == 1.0
    governor.evaluate_sample(84.9, 40.0, load_average=100.0)
    assert governor.scale() == 1.0


def test_memory_overload_also_downgrades() -> None:
    governor, _clock = _governor()
    governor.evaluate_sample(20.0, 91.0)
    assert governor.scale() == 0.75


def test_repeated_overload_reaches_floor_and_stops() -> None:
    governor, _clock = _governor()
    for _ in range(10):
        governor.evaluate_sample(99.0, 99.0)
        _clock.advance(5)
    assert governor.scale() == 0.2
    assert governor.snapshot()["level"] == LEVEL_CRITICAL
    assert governor.effective_limit(100, floor=1) == 20
    assert governor.effective_limit(2, floor=1) == 1


def test_min_scale_percent_is_respected() -> None:
    governor, clock = _governor({"min_scale_percent": 50})
    for _ in range(6):
        governor.evaluate_sample(99.0, 99.0)
        clock.advance(5)
    assert governor.scale() == 0.5


def test_recovery_requires_continuous_hold() -> None:
    governor, clock = _governor()
    governor.evaluate_sample(90.0, 50.0)
    assert governor.scale() == 0.75

    clock.advance(10)
    governor.evaluate_sample(50.0, 40.0)
    clock.advance(120)
    governor.evaluate_sample(50.0, 40.0)
    assert governor.scale() == 0.75  # not yet 300s

    clock.advance(190)
    governor.evaluate_sample(50.0, 40.0)
    assert governor.scale() == 1.0
    assert governor.snapshot()["level"] == LEVEL_NORMAL


def test_recovery_timer_resets_when_load_returns() -> None:
    governor, clock = _governor()
    governor.evaluate_sample(90.0, 50.0)
    clock.advance(5)
    governor.evaluate_sample(50.0, 40.0)
    clock.advance(200)
    governor.evaluate_sample(72.0, 40.0)  # between the bands
    clock.advance(200)
    governor.evaluate_sample(50.0, 40.0)
    assert governor.scale() == 0.75
    clock.advance(310)
    governor.evaluate_sample(50.0, 40.0)
    assert governor.scale() == 1.0


def test_manual_mode_pins_user_value() -> None:
    governor, _clock = _governor({"mode": MODE_MANUAL})
    governor.evaluate_sample(99.0, 99.0)
    assert governor.scale() == 1.0
    assert governor.effective_limit(200) == 200


def test_disabled_mode_pins_user_value() -> None:
    governor, _clock = _governor({"enabled": False})
    governor.evaluate_sample(99.0, 99.0)
    assert governor.scale() == 1.0


def test_switching_to_manual_restores_immediately() -> None:
    governor, clock = _governor()
    governor.evaluate_sample(90.0, 50.0)
    assert governor.scale() == 0.75
    clock.advance(5)
    governor._settings_getter = lambda: {
        "enabled": True,
        "mode": MODE_MANUAL,
        "restore_hold_seconds": 300,
    }
    governor.evaluate_sample(90.0, 50.0)
    assert governor.scale() == 1.0


def test_partial_samples_do_not_flicker() -> None:
    governor, _clock = _governor()
    governor.evaluate_sample(None, 40.0)
    assert governor.scale() == 1.0
    governor.evaluate_sample(90.0, None)
    assert governor.scale() == 0.75


def test_listener_receives_snapshots() -> None:
    governor, _clock = _governor()
    seen: list[dict] = []
    governor.add_listener(seen.append)
    governor.evaluate_sample(90.0, 50.0)
    assert seen and seen[-1]["scale"] == 0.75


def test_effective_concurrency_never_zero() -> None:
    governor, clock = _governor()
    for _ in range(8):
        governor.evaluate_sample(99.0, 99.0)
        clock.advance(5)
    assert governor.effective_limit(3) >= 1
    assert governor.effective_concurrency(1) == 1


def test_hardware_override_is_projected() -> None:
    governor, _clock = _governor({"hardware_override": "flagship"})
    hardware = governor.snapshot()["hardware"]
    assert hardware["effective_tier"] == "flagship"
    assert hardware["detected_tier"]
    assert hardware["recommended"]["account_processing_concurrency"] >= 512
