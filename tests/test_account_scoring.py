from services.account_scoring import (
    candidate_score,
    capability_match_score,
    egress_key,
    image_health_score,
    latency_score,
    plan_value_factor,
    quota_urgency_score,
    record_image_health,
)


def test_image_health_tracks_beta_samples() -> None:
    account: dict = {}
    record_image_health(account, success=True)
    assert account["image_success_alpha"] == 2.0
    record_image_health(account, success=False, failure_code="upstream_unavailable")
    assert account["image_success_beta"] == 2.0


def test_latency_score_and_ewma() -> None:
    fast = {"image_latency_ewma_ms": 5000}
    slow = {"image_latency_ewma_ms": 120000}
    assert latency_score(fast) > latency_score(slow)
    account: dict = {}
    record_image_health(account, success=True, duration_ms=10000)
    assert 30000 < account["image_latency_ewma_ms"] < 45000


def test_quota_urgency_prefers_fast_reset() -> None:
    # Dates are relative to "now" on purpose: hardcoded restore_at values go
    # stale once they pass and both accounts then score identically.
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    soon = {
        "quota": 20,
        "image_quota_unknown": False,
        "restore_at": (now + timedelta(hours=1)).isoformat(),
    }
    far = {
        "quota": 20,
        "image_quota_unknown": False,
        "restore_at": (now + timedelta(days=30)).isoformat(),
    }
    assert quota_urgency_score(soon) > quota_urgency_score(far)


def test_paid_plan_has_small_positive_weight() -> None:
    assert plan_value_factor({"type": "plus"}) > plan_value_factor({"type": "free"})
    assert plan_value_factor({"type": "team"}) > plan_value_factor({"type": "free"})


def test_health_score_prefers_successful_account() -> None:
    healthy = {"image_success_ewma": 1.0, "quota": 20, "image_quota_unknown": False}
    flaky = {"image_success_ewma": 0.2, "quota": 20, "image_quota_unknown": False}
    assert image_health_score(healthy) > image_health_score(flaky)


def test_health_score_prefers_more_quota() -> None:
    rich = {"image_success_ewma": 0.9, "quota": 100, "image_quota_unknown": False}
    poor = {"image_success_ewma": 0.9, "quota": 1, "image_quota_unknown": False}
    assert candidate_score(rich) > candidate_score(poor)


def test_capability_match_is_soft() -> None:
    account = {"image_capabilities": {"image_generation": 1}}
    assert capability_match_score(account, {"image_generation"}) == 1.0
    assert capability_match_score(account, {"image_generation", "gif"}) < 1.0
    assert capability_match_score(account, {"image_generation", "gif"}) > 0


def test_record_health_updates_ewma_and_capabilities() -> None:
    account = {}
    record_image_health(
        account,
        success=True,
        capabilities={"image_generation", "gif"},
    )
    assert account["image_success_ewma"] > 0.9
    assert account["image_capabilities"]["gif"] == 1
    record_image_health(account, success=False, failure_code="upstream_rate_limited")
    assert account["image_success_ewma"] < 1.0
    assert account["image_rate_limit_ewma"] > 0


def test_request_level_failure_does_not_lower_account_health() -> None:
    account = {"image_success_ewma": 0.8}
    record_image_health(
        account,
        success=False,
        failure_code="content_policy_violation",
    )
    assert account["image_success_ewma"] == 0.8


def test_egress_key_does_not_expose_proxy_credentials() -> None:
    key = egress_key({"proxy": "http://user:secret@proxy.example.com:8080"})
    assert key == "proxy:proxy.example.com"
    assert "secret" not in key
