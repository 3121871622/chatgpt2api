from __future__ import annotations

from services.hardware_profile import (
    TIER_FLAGSHIP,
    TIER_HIGH,
    TIER_LOW,
    TIER_MEDIUM,
    TIER_SEEDED_FLAG,
    classify_tier,
    recommended_parameters,
    tier_default_updates,
)


def test_classify_tier_boundaries() -> None:
    assert classify_tier(2, 4 * 1024 ** 3) == TIER_LOW
    assert classify_tier(8, 16 * 1024 ** 3) == TIER_MEDIUM
    assert classify_tier(16, 32 * 1024 ** 3) == TIER_HIGH
    assert classify_tier(32, 128 * 1024 ** 3) == TIER_FLAGSHIP
    # A huge core count with little RAM stays in the lower tier: memory gates
    # the classification because the account pool is memory bound.
    assert classify_tier(32, 8 * 1024 ** 3) == TIER_LOW
    assert classify_tier(32, 16 * 1024 ** 3) == TIER_MEDIUM


def test_recommended_parameters_grow_with_tier() -> None:
    low = recommended_parameters(TIER_LOW)
    medium = recommended_parameters(TIER_MEDIUM)
    high = recommended_parameters(TIER_HIGH)
    flagship = recommended_parameters(TIER_FLAGSHIP)
    for key in low:
        assert low[key] <= medium[key] <= high[key] <= flagship[key]


def test_seed_never_overwrites_explicit_settings() -> None:
    stored = {
        "account_processing_concurrency": 1000,
        "worker_threads": 200,
    }
    updates = tier_default_updates(stored, TIER_FLAGSHIP, already_seeded=False)
    assert "account_processing_concurrency" not in updates
    assert "worker_threads" not in updates
    assert updates["account_check_workers"] == recommended_parameters(TIER_FLAGSHIP)["account_check_workers"]


def test_seed_is_one_shot() -> None:
    assert tier_default_updates({}, TIER_HIGH, already_seeded=True) == {}


def test_seed_marker_constant() -> None:
    assert TIER_SEEDED_FLAG == "adaptive_tier_seeded"
