from services.upstream_circuit import UpstreamCircuitBreaker


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_breaker_opens_on_error_rate_and_closes_after_cooldown() -> None:
    clock = _Clock()
    breaker = UpstreamCircuitBreaker(
        window_seconds=30,
        min_samples=10,
        error_rate=0.5,
        cooldown_seconds=10,
        clock=clock,
    )
    for _ in range(6):
        breaker.record(False)
    for _ in range(4):
        breaker.record(True)
    assert breaker.is_open()
    assert breaker.snapshot()["open"] is True

    clock.now += 11
    assert breaker.is_open() is False
    assert breaker.snapshot()["samples"] == 0


def test_breaker_does_not_open_below_min_samples() -> None:
    clock = _Clock()
    breaker = UpstreamCircuitBreaker(min_samples=20, clock=clock)
    for _ in range(5):
        breaker.record(False)
    assert breaker.is_open() is False


def test_breaker_ignores_events_while_open() -> None:
    clock = _Clock()
    breaker = UpstreamCircuitBreaker(
        min_samples=2,
        cooldown_seconds=5,
        clock=clock,
    )
    breaker.record(False)
    breaker.record(False)
    assert breaker.is_open()
    breaker.record(True)
    assert breaker.snapshot()["samples"] == 2
