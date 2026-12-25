import time

from services.account_index import IMAGE_MODE, AccountSelectionIndex
from services.account_scoring import candidate_score, freshness_score, last_used_epoch
from services.account_service import AccountService


def test_last_used_epoch_parses_all_storage_shapes() -> None:
    assert last_used_epoch({}) == 0.0
    assert last_used_epoch({"last_used_at": ""}) == 0.0
    assert last_used_epoch({"last_used_at": "garbage"}) == 0.0
    assert last_used_epoch({"last_used_at": 1_700_000_000}) == 1_700_000_000
    assert last_used_epoch({"last_used_at": 1_700_000_000_000}) == 1_700_000_000
    plain = last_used_epoch({"last_used_at": "2026-11-11 10:00:00"})
    iso = last_used_epoch({"last_used_at": "2026-11-11T10:00:00+00:00"})
    assert plain == iso > 0


def test_freshness_prefers_never_or_long_idle_accounts() -> None:
    now = time.time()
    assert freshness_score({}, now=now) == 1.0
    assert freshness_score({"last_used_at": now - 90_000}, now=now) == 1.0
    assert freshness_score({"last_used_at": now - 60}, now=now) < 0.01


def test_fresh_account_outranks_slightly_healthier_recent_one() -> None:
    now = time.time()
    established = {
        "image_success_ewma": 1.0,
        "image_success_alpha": 300.0,
        "image_success_beta": 5.0,
        "quota": 25,
        "last_used_at": now - 30,
    }
    fresh = {"quota": 25}
    wins = sum(candidate_score(fresh) > candidate_score(established) for _ in range(200))
    assert wins > 150


def _classifier(account: dict) -> tuple[bool, bool, str, str]:
    return True, True, "free", "web"


def test_lru_view_feeds_never_used_accounts_to_the_queue_head() -> None:
    now = time.time()
    store = {}
    for number in range(50):
        store[f"used-{number}"] = {"last_used_at": now - number}
    for number in range(50):
        store[f"fresh-{number}"] = {}
    ordered = list(AccountService._least_recently_used_view(store))
    assert all(token.startswith("fresh-") for token in ordered[:50])
    # Oldest use comes before the most recent use.
    assert ordered.index("used-49") < ordered.index("used-0")

    index = AccountSelectionIndex(_classifier)
    index.sync(AccountService._least_recently_used_view(store))
    first_leases = {index.acquire(IMAGE_MODE, max_concurrency=1) for _ in range(50)}
    assert all(token.startswith("fresh-") for token in first_leases)
