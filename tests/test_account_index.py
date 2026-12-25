from __future__ import annotations

import random

import pytest

from services.account_index import (
    IMAGE_MODE,
    TEXT_MODE,
    AccountSelectionIndex,
    normalize_bucket_part,
)


def _classifier(account: dict) -> tuple[bool, bool, str, str]:
    return (
        bool(account.get("image_ready")),
        bool(account.get("text_ready")),
        str(account.get("plan") or "unknown"),
        str(account.get("source") or "web"),
    )


def _account(image: bool = True, text: bool = True, plan: str = "plus", source: str = "web") -> dict:
    return {
        "image_ready": image,
        "text_ready": text,
        "plan": plan,
        "source": source,
    }


def test_normalize_bucket_part() -> None:
    assert normalize_bucket_part("  Plus ") == "plus"
    assert normalize_bucket_part(None) == "unknown"
    assert normalize_bucket_part("") == "unknown"


def test_single_capacity_and_release() -> None:
    index = AccountSelectionIndex(_classifier)
    for number in range(10):
        index.add(f"tok-{number}", _account())

    leased = {index.acquire(IMAGE_MODE, max_concurrency=1) for _ in range(10)}
    assert len(leased) == 10
    assert None not in leased
    assert index.acquire(IMAGE_MODE, max_concurrency=1) is None

    token = next(iter(leased))
    index.release(token, max_concurrency=1)
    assert index.acquire(IMAGE_MODE, max_concurrency=1) == token


def test_release_without_saturation_keeps_round_robin() -> None:
    index = AccountSelectionIndex(_classifier)
    for number in range(3):
        index.add(f"tok-{number}", _account())

    first = index.acquire(IMAGE_MODE, max_concurrency=3)
    second = index.acquire(IMAGE_MODE, max_concurrency=3)
    assert first != second
    index.release(first, max_concurrency=3)
    third = index.acquire(IMAGE_MODE, max_concurrency=3)
    assert third not in {None}


def test_excluded_tokens_are_skipped_but_kept() -> None:
    index = AccountSelectionIndex(_classifier)
    index.add("a", _account())
    index.add("b", _account())

    token = index.acquire(IMAGE_MODE, excluded={"a"}, max_concurrency=1)
    assert token == "b"
    index.release("b", max_concurrency=1)
    token = index.acquire(IMAGE_MODE, excluded={"b"}, max_concurrency=1)
    assert token == "a"


def test_plan_filter_routes_to_matching_bucket() -> None:
    index = AccountSelectionIndex(_classifier)
    index.add("pro-1", _account(plan="pro"))
    index.add("plus-1", _account(plan="plus"))

    assert index.acquire(IMAGE_MODE, plans={"pro"}) == "pro-1"
    assert index.acquire(IMAGE_MODE, plans={"plus"}) == "plus-1"
    assert index.acquire(IMAGE_MODE, plans={"team"}) is None
    assert index.count_ready(IMAGE_MODE, plans={"pro"}) == 1


def test_source_filter_routes_to_matching_bucket() -> None:
    index = AccountSelectionIndex(_classifier)
    index.add("web-1", _account(source="web"))
    index.add("codex-1", _account(source="codex"))

    assert index.acquire(IMAGE_MODE, sources={"codex"}) == "codex-1"
    assert index.acquire(IMAGE_MODE, sources={"web"}) == "web-1"


def test_unready_account_leaves_pool() -> None:
    index = AccountSelectionIndex(_classifier)
    index.add("a", _account())
    assert index.acquire(IMAGE_MODE) == "a"
    index.release("a")

    index.add("a", _account(image=False))
    assert index.has_ready(IMAGE_MODE) is False
    assert index.acquire(IMAGE_MODE) is None
    assert index.has_ready(TEXT_MODE) is True


def test_rebucket_never_double_leases() -> None:
    index = AccountSelectionIndex(_classifier)
    index.add("a", _account(plan="pro"))
    index.add("a", _account(plan="plus"))
    index.add("a", _account(plan="pro"))

    assert index.acquire(IMAGE_MODE, plans={"pro"}, max_concurrency=2) == "a"
    assert index.acquire(IMAGE_MODE, plans={"plus"}, max_concurrency=2) is None
    index.release("a", max_concurrency=2)
    assert index.acquire(IMAGE_MODE, plans={"plus"}, max_concurrency=2) is None
    assert index.acquire(IMAGE_MODE, plans={"pro"}, max_concurrency=2) == "a"


def test_remove_stops_selection() -> None:
    index = AccountSelectionIndex(_classifier)
    index.add("a", _account())
    index.add("b", _account())
    index.remove("a")
    assert index.count_ready(IMAGE_MODE) == 1
    assert index.acquire(IMAGE_MODE) == "b"
    assert index.acquire(IMAGE_MODE) is None


def test_rekey_moves_inflight_and_membership() -> None:
    index = AccountSelectionIndex(_classifier)
    index.add("old", _account())
    assert index.acquire(IMAGE_MODE, max_concurrency=1) == "old"
    index.rekey("old", "new")
    assert index.acquire(IMAGE_MODE, max_concurrency=1) is None
    index.release("new", max_concurrency=1)
    assert index.acquire(IMAGE_MODE, max_concurrency=1) == "new"


def test_sync_removes_stale_entries() -> None:
    index = AccountSelectionIndex(_classifier)
    index.sync({"a": _account(), "b": _account()})
    assert index.count_ready(IMAGE_MODE) == 2
    changed = index.sync({"b": _account(), "c": _account()})
    assert changed == 2
    assert index.count_ready(IMAGE_MODE) == 2
    assert index.acquire(IMAGE_MODE) in {"b", "c"}


def test_iter_ready_filters() -> None:
    index = AccountSelectionIndex(_classifier)
    for number in range(5):
        index.add(f"p{number}", _account(plan="pro"))
    index.add("x", _account(plan="plus"))

    ready = set(index.iter_ready(IMAGE_MODE, plans={"pro"}))
    assert ready == {f"p{number}" for number in range(5)}


def test_acquire_is_constant_time_with_large_pool() -> None:
    """A 50k pool must serve sequential leases without full-pool scans."""
    index = AccountSelectionIndex(_classifier)
    pool_size = 50_000
    for number in range(pool_size):
        index.add(f"token-{number}", _account())

    rng = random.Random(7)
    for _ in range(pool_size):
        token = index.acquire(IMAGE_MODE, max_concurrency=64)
        assert token is not None
        if rng.random() < 0.5:
            index.release(token, max_concurrency=64)

    stats = index.stats()
    assert stats["tracked"] == pool_size
    # Lazy invalidation is allowed; a healthy pool should still scan about once
    # per acquire instead of once per account.
    assert stats["scanned"] < pool_size * 3


def test_small_bucket_does_not_get_equal_share() -> None:
    index = AccountSelectionIndex(_classifier)
    for number in range(2):
        index.add(f"plus-{number}", _account(plan="plus"))
    for number in range(8):
        index.add(f"free-{number}", _account(plan="free"))

    picks = [index.acquire(IMAGE_MODE, max_concurrency=1000) for _ in range(1000)]
    plus = sum(1 for token in picks if token and token.startswith("plus-"))
    # 2 Plus accounts vs 8 free accounts should receive roughly 20%, not 50%
    # as the old bucket-cursor did.
    assert 170 <= plus <= 230


def test_stats_shape() -> None:
    index = AccountSelectionIndex(_classifier)
    index.add("a", _account())
    stats = index.stats()
    assert stats["tracked"] == 1
    assert stats["image_ready"] == 1
    assert stats["text_ready"] == 1
    assert stats["image_buckets"] == 1
