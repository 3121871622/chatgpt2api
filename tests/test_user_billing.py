"""Tests for the user-center wallet / pricing / usage-billing MVP (task-18)."""
from __future__ import annotations

import asyncio
import uuid

import pytest

from services.log_service import LoggedCall
from services.model_catalog_service import get_model_catalog
from services.storage.user_center_models import (
    UserAccountModel,
    UserBillingRecordModel,
    UserWalletLedgerModel,
)
from services.user_billing_service import (
    DEFAULT_PRICE_CENTS,
    InsufficientBalanceError,
    UserBillingService,
)
import services.user_billing_service as billing_module


def _service(tmp_path) -> UserBillingService:
    return UserBillingService(f"sqlite:///{(tmp_path / 'billing.db').as_posix()}")


def _make_user(service: UserBillingService, *, group_id: int | None = None, status: str = "active") -> str:
    user_id = uuid.uuid4().hex
    with service.Session() as session:
        session.add(
            UserAccountModel(
                id=user_id,
                email=f"{user_id}@example.com",
                display_name="tester",
                password_hash="x",
                group_id=group_id,
                status=status,
                created_at="2026-01-01 00:00:00",
                updated_at="2026-01-01 00:00:00",
            )
        )
        session.commit()
    return user_id


def _seed_and_pick(service: UserBillingService) -> tuple[str, str]:
    service.seed_defaults()
    rows = service.list_prices()
    token_model = next(row["model"] for row in rows if row["unit"] == "token")
    image_model = next(row["model"] for row in rows if row["unit"] == "image")
    return token_model, image_model


def _charge(service, user_id, *, model, call_id, status="success", total_tokens=1_000_000, detail=None, result=None, **extra):
    if result is None:
        result = {"id": "x", "usage": {"total_tokens": total_tokens}} if model else {}
    return service.charge_call(
        identity={"id": "key-1", "name": "owner", "role": "user", "owner_user_id": user_id},
        call_id=call_id,
        endpoint="/v1/chat/completions",
        model=model,
        status=status,
        detail=detail or {},
        result=result,
        **extra,
    )


def test_seed_defaults_covers_catalog_at_10_cents_with_auto_units(tmp_path):
    service = _service(tmp_path)
    first = service.seed_defaults()
    catalog = get_model_catalog()
    expected_models = list(dict.fromkeys([*catalog.chat_models, *catalog.image_models]))
    assert first["total"] == len(expected_models)
    assert first["created"] == len(expected_models)

    rows = service.list_prices()
    assert {row["model"] for row in rows} == set(expected_models)
    image_models = set(catalog.image_models)
    for row in rows:
        assert row["price_cents"] == DEFAULT_PRICE_CENTS == 10
        if row["model"] in image_models:
            assert row["unit"] == "image"
        elif "video" in row["model"].lower():
            assert row["unit"] == "video_second"
        else:
            assert row["unit"] == "token"

    # Second seed only fills missing rows and never overwrites a manual price.
    service.upsert_price(rows[0]["model"], unit=rows[0]["unit"], price_cents=99, enabled=True)
    second = service.seed_defaults()
    assert second["created"] == 0
    changed = next(r for r in service.list_prices() if r["model"] == rows[0]["model"])
    assert changed["price_cents"] == 99


def test_owner_key_success_charges_0_1_yuan_per_m_tokens_and_is_idempotent(tmp_path):
    service = _service(tmp_path)
    token_model, _ = _seed_and_pick(service)
    user_id = _make_user(service)
    service.adjust_balance(user_id, 1000, note="seed")

    record = _charge(service, user_id, model=token_model, call_id="call-owner-1", total_tokens=1_000_000)
    assert record is not None
    assert record["amount_cents"] == 10
    assert record["quantity"] == 1_000_000
    assert record["unit"] == "token"
    assert service.wallet(user_id)["balance_cents"] == 990

    # Same call_id again: returns the old record and does not touch the wallet.
    again = _charge(service, user_id, model=token_model, call_id="call-owner-1", total_tokens=1_000_000)
    assert again is not None and again["amount_cents"] == 10
    assert service.wallet(user_id)["balance_cents"] == 990

    usage = service.billing_records(user_id)
    assert len(usage) == 1
    assert usage[0]["call_id"] == "call-owner-1"
    ledger = service.ledger(user_id)
    consumes = [row for row in ledger if row["kind"] == "consume"]
    assert len(consumes) == 1
    assert consumes[0]["amount_cents"] == -10
    assert consumes[0]["balance_after_cents"] == 990


def test_failed_and_text_review_calls_are_not_charged(tmp_path):
    service = _service(tmp_path)
    token_model, _ = _seed_and_pick(service)
    user_id = _make_user(service)
    service.adjust_balance(user_id, 100, note="seed")

    for index, status in enumerate(("failed", "text_review", "error")):
        assert _charge(service, user_id, model=token_model, call_id=f"bad-{index}", status=status) is None

    assert service.wallet(user_id)["balance_cents"] == 100
    assert service.billing_records(user_id) == []


def test_zero_price_free_model_still_records_usage_without_wallet_movement(tmp_path):
    service = _service(tmp_path)
    token_model, _ = _seed_and_pick(service)
    user_id = _make_user(service)
    service.adjust_balance(user_id, 100, note="seed")
    service.upsert_price(token_model, unit="token", price_cents=0, enabled=True)

    record = _charge(service, user_id, model=token_model, call_id="call-free-price")
    assert record is not None
    assert record["status"] == "free"
    assert record["amount_cents"] == 0
    assert record["quantity"] == 1_000_000
    assert service.wallet(user_id)["balance_cents"] == 100
    assert service.billing_records(user_id)[0]["call_id"] == "call-free-price"
    assert service.summary(user_id)["usage"]["calls_30d"] == 1
    assert service.monitor_data(user_id)["calls_30d"] == 1
    assert [row for row in service.ledger(user_id) if row["kind"] == "consume"] == []


def test_token_price_is_per_million_tokens_and_rounds_up_to_a_cent(tmp_path):
    service = _service(tmp_path)
    token_model, _ = _seed_and_pick(service)
    user_id = _make_user(service)
    service.adjust_balance(user_id, 100, note="seed")

    # 0.10 CNY per 1M tokens: a quarter million tokens costs 2.5 cents and
    # integer-cent ledger rounds up to 3 cents; two million costs 20 cents.
    quarter = _charge(
        service, user_id, model=token_model, call_id="call-quarter-m", total_tokens=250_000
    )
    assert quarter is not None and quarter["amount_cents"] == 3
    assert quarter["quantity"] == 250_000 and quarter["unit"] == "token"
    two_m = _charge(
        service, user_id, model=token_model, call_id="call-two-m", total_tokens=2_000_000
    )
    assert two_m is not None and two_m["amount_cents"] == 20
    assert service.wallet(user_id)["balance_cents"] == 77


def test_admin_keys_and_legacy_unowned_user_keys_are_never_charged(tmp_path):
    service = _service(tmp_path)
    token_model, _ = _seed_and_pick(service)
    user_id = _make_user(service)
    service.adjust_balance(user_id, 100, note="seed")

    admin_result = service.charge_call(
        identity={"id": "admin", "role": "admin", "owner_user_id": user_id},
        call_id="call-admin",
        endpoint="/v1/chat/completions",
        model=token_model,
        status="success",
        result={"usage": {"total_tokens": 1000}},
    )
    assert admin_result is None

    legacy_result = service.charge_call(
        identity={"id": "legacy-key", "role": "user"},
        call_id="call-legacy",
        endpoint="/v1/chat/completions",
        model=token_model,
        status="success",
        result={"usage": {"total_tokens": 1000}},
    )
    assert legacy_result is None

    # An owner id pointing at a missing portal user is also a no-op.
    missing = service.charge_call(
        identity={"id": "k", "role": "user", "owner_user_id": "missing-user"},
        call_id="call-missing",
        endpoint="/v1/chat/completions",
        model=token_model,
        status="success",
        result={"usage": {"total_tokens": 1000}},
    )
    assert missing is None
    assert service.wallet(user_id)["balance_cents"] == 100
    assert service.billing_records(user_id) == []


def test_user_rate_override_replaces_group_rate_and_stacks_special_rate(tmp_path):
    service = _service(tmp_path)
    group = service.create_group(code="pro", name="Pro", multiplier_bp=20000)
    token_model, _ = _seed_and_pick(service)
    user_id = _make_user(service, group_id=group["id"])
    service.adjust_balance(user_id, 1000, note="seed")

    base = next(row for row in service.pricing_for_user(user_id) if row["model"] == token_model)
    assert base["group_multiplier_bp"] == 20000
    assert base["effective_multiplier_bp"] == 20000
    assert base["effective_price_cents"] == 20

    service.set_user_rate_override(user_id, 5000)
    row = next(row for row in service.pricing_for_user(user_id) if row["model"] == token_model)
    assert row["user_multiplier_bp"] == 5000
    assert row["effective_multiplier_bp"] == 5000

    service.set_group_special_rate(group["id"], token_model, 5000)
    row = next(row for row in service.pricing_for_user(user_id) if row["model"] == token_model)
    assert row["effective_multiplier_bp"] == 5000
    assert row["special_multiplier_bp"] == 5000
    assert row["effective_price_cents"] == 3

    record = _charge(service, user_id, model=token_model, call_id="override-call-1", total_tokens=1_000_000)
    assert record is not None and record["amount_cents"] == 3
    assert "用户专属倍率 5000bp" in record["description"]
    assert "组特殊倍率 5000bp" in record["description"]

    assert service.delete_user_rate_override(user_id)["deleted"] is True
    row = next(row for row in service.pricing_for_user(user_id) if row["model"] == token_model)
    assert row["effective_multiplier_bp"] == 20000


def test_group_topup_rate_changes_credited_amount(tmp_path):
    service = _service(tmp_path)
    group = service.create_group(code="topup-pro", name="Topup Pro", multiplier_bp=10000)
    user_id = _make_user(service, group_id=group["id"])
    service.set_group_topup_rate(group["id"], 9500)
    order = service.create_topup_order(user_id, 1000)
    service.mark_recharge_order_paid(order["id"], provider_trade_no="test-topup-rate")
    assert service.wallet(user_id)["balance_cents"] == 950
    assert any(
        row["kind"] == "topup" and "充值倍率 0.95x" in row["description"]
        for row in service.ledger(user_id)
    )

    # Restoring 1x returns to the plain amount for new orders.
    service.delete_group_topup_rate(group["id"])
    second = service.create_topup_order(user_id, 1000)
    service.mark_recharge_order_paid(second["id"], provider_trade_no="test-topup-rate-2")
    assert service.wallet(user_id)["balance_cents"] == 1950


def test_redemption_code_credits_once_and_records_ledger(tmp_path):
    from services.user_redemption_service import RedemptionError, UserRedemptionService

    service = _service(tmp_path)
    user_id = _make_user(service)
    redemptions = UserRedemptionService(service)
    created = redemptions.create_codes(amount_cents=500, count=1, name="活动")
    assert len(created) == 1 and created[0]["code"].startswith("QM")
    assert service.wallet(user_id)["balance_cents"] == 0

    result = redemptions.redeem(user_id, created[0]["code"])
    assert result["amount_cents"] == 500
    assert result["balance_cents"] == 500
    assert redemptions.list_codes()[0]["used"] is True
    ledger = service.ledger(user_id)
    assert ledger[0]["kind"] == "redemption"
    assert ledger[0]["amount_cents"] == 500

    with pytest.raises(RedemptionError):
        redemptions.redeem(user_id, created[0]["code"])


def test_preflight_blocks_models_outside_key_whitelist(tmp_path):
    from services.user_billing_service import BillingError

    service = _service(tmp_path)
    token_model, _ = _seed_and_pick(service)
    user_id = _make_user(service)
    service.adjust_balance(user_id, 1000, note="seed")
    identity = {
        "id": "key-model-limit",
        "name": "limited",
        "role": "user",
        "owner_user_id": user_id,
        "model_limits": ["another-model"],
    }
    with pytest.raises(BillingError, match="密钥不允许"):
        service.preflight_call(identity, token_model)
    identity["model_limits"] = [token_model]
    service.preflight_call(identity, token_model)


def test_group_multiplier_applies_to_token_price(tmp_path):
    service = _service(tmp_path)
    token_model, _ = _seed_and_pick(service)
    group = service.create_group(code="vip", name="VIP", multiplier_bp=15000)
    user_id = _make_user(service, group_id=group["id"])
    service.adjust_balance(user_id, 1000, note="seed")

    record = _charge(service, user_id, model=token_model, call_id="call-vip", total_tokens=1_000_000)
    assert record is not None
    assert record["amount_cents"] == 15  # 10 cents * 1.5
    assert service.summary(user_id)["group"]["multiplier_bp"] == 15000


def test_group_special_rate_multiplies_group_multiplier_and_feeds_pricing(tmp_path):
    service = _service(tmp_path)
    token_model, _ = _seed_and_pick(service)
    group = service.create_group(code="special", name="Special", multiplier_bp=15000)
    user_id = _make_user(service, group_id=group["id"])
    service.adjust_balance(user_id, 1000, note="seed")
    rule = service.set_group_special_rate(group["id"], token_model, 5000)
    assert rule["multiplier_bp"] == 5000

    priced = next(item for item in service.pricing_for_user(user_id) if item["model"] == token_model)
    assert priced["group_multiplier_bp"] == 15000
    assert priced["special_multiplier_bp"] == 5000
    assert priced["effective_price_cents"] == 8  # ceil(10 cents × 1.5 × 0.5)

    record = _charge(
        service, user_id, model=token_model, call_id="call-group-special", total_tokens=1_000_000
    )
    assert record is not None and record["amount_cents"] == 8
    assert "组特殊倍率 5000bp" in record["description"]
    assert service.wallet(user_id)["balance_cents"] == 992

    listed = service.list_group_special_rates(group["id"])
    assert [item["model"] for item in listed] == [token_model]
    service.delete_group_special_rate(group["id"], token_model)
    assert service.list_group_special_rates(group["id"]) == []


def test_image_charge_uses_delivered_image_count(tmp_path):
    service = _service(tmp_path)
    _, image_model = _seed_and_pick(service)
    user_id = _make_user(service)
    service.adjust_balance(user_id, 1000, note="seed")

    record = service.charge_call(
        identity={"id": "k", "role": "user", "owner_user_id": user_id},
        call_id="call-image-1",
        endpoint="/v1/images/generations",
        model=image_model,
        status="success",
        detail={"result_data_count": 3, "image_request": True},
        result=None,
    )
    assert record is not None
    assert record["unit"] == "image"
    assert record["quantity"] == 3
    assert record["amount_cents"] == 30
    assert service.wallet(user_id)["balance_cents"] == 970

    # A success with no delivered image does not create a charge.
    assert service.charge_call(
        identity={"id": "k", "role": "user", "owner_user_id": user_id},
        call_id="call-image-empty",
        endpoint="/v1/images/generations",
        model=image_model,
        status="success",
        detail={"result_data_count": 0},
        result=None,
    ) is None
    assert service.wallet(user_id)["balance_cents"] == 970


def test_wallet_adjust_topup_and_mark_paid_are_idempotent(tmp_path):
    service = _service(tmp_path)
    user_id = _make_user(service)

    adjusted = service.adjust_balance(user_id, 100, note="初始充值")
    assert adjusted["balance_cents"] == 100
    adjusted_down = service.adjust_balance(user_id, -30, note="扣回")
    assert adjusted_down["balance_cents"] == 70
    # Negative adjustments clamp at zero instead of creating debt.
    clamped = service.adjust_balance(user_id, -1000, note="清零")
    assert clamped["balance_cents"] == 0
    assert clamped["amount_cents"] == -70

    order = service.create_topup_order(user_id, 50)
    assert order["status"] == "pending"
    assert order["amount_cents"] == 50
    assert order["provider_order"] == order["id"]
    assert service.find_recharge_order_by_provider_order(order["id"])["id"] == order["id"]

    paid = service.mark_recharge_order_paid(order["id"], provider_trade_no="T-1", provider="epay")
    assert paid is not None and paid["status"] == "paid"
    assert service.wallet(user_id)["balance_cents"] == 50
    again = service.mark_recharge_order_paid(order["id"], provider_trade_no="T-1", provider="epay")
    assert again is not None and again["status"] == "paid"
    assert service.wallet(user_id)["balance_cents"] == 50  # no double credit

    assert service.mark_recharge_order_paid("missing-order") is None
    topups = [row for row in service.ledger(user_id) if row["kind"] == "topup"]
    assert len(topups) == 1 and topups[0]["amount_cents"] == 50


def test_subscription_payment_grants_included_credit_and_applies_discount(tmp_path):
    service = _service(tmp_path)
    token_model, _ = _seed_and_pick(service)
    user_id = _make_user(service)
    service.adjust_balance(user_id, 100, note="seed")

    plan = service.create_plan(
        code="pro",
        name="Pro 月卡",
        price_cents=50,
        duration_days=30,
        discount_bp=9000,
        included_cents=20,
    )
    result = service.subscribe(user_id, plan["id"])
    assert result["subscription"]["status"] == "active"
    assert result["subscription"]["plan_name"] == "Pro 月卡"
    assert result["wallet"]["balance_cents"] == 70  # 100 - 50 + 20
    kinds = [row["kind"] for row in service.ledger(user_id)]
    assert kinds.count("subscription") == 1
    assert kinds.count("grant") == 1

    summary = service.summary(user_id)
    assert summary["plan"]["id"] == plan["id"]
    assert summary["subscription"]["plan_id"] == plan["id"]
    assert summary["group"] is not None

    # 10 cents per 1M tokens × 1M tokens, times the 90% plan discount = 9 cents.
    first_expiry = summary["subscription"]["expires_at"]
    record = _charge(service, user_id, model=token_model, call_id="call-plan-1", total_tokens=1_000_000)
    assert record is not None
    assert record["amount_cents"] == 9
    assert service.wallet(user_id)["balance_cents"] == 61

    # Renewing extends from the current expiry and grants again.
    second = service.subscribe(user_id, plan["id"])
    assert second["subscription"]["expires_at"] > first_expiry
    assert second["wallet"]["balance_cents"] == 31  # 61 - 50 + 20

    expensive = service.create_plan(code="huge", name="Huge", price_cents=100000)
    with pytest.raises(InsufficientBalanceError):
        service.subscribe(user_id, expensive["id"])


def test_plan_order_mark_paid_activates_subscription_once(tmp_path):
    service = _service(tmp_path)
    user_id = _make_user(service)
    plan = service.create_plan(
        code="starter", name="Starter", price_cents=30, duration_days=7, included_cents=5
    )
    order = service.create_plan_order(user_id, plan["id"])
    assert order["kind"] == "plan" and order["plan_id"] == plan["id"]

    paid = service.mark_recharge_order_paid(order["id"], provider="epay", provider_trade_no="P-1")
    assert paid is not None and paid["status"] == "paid"
    summary = service.summary(user_id)
    assert summary["subscription"] is not None
    assert summary["subscription"]["plan_id"] == plan["id"]
    assert service.wallet(user_id)["balance_cents"] == 5

    service.mark_recharge_order_paid(order["id"], provider="epay", provider_trade_no="P-1")
    assert service.wallet(user_id)["balance_cents"] == 5  # grant not repeated
    assert [row["kind"] for row in service.ledger(user_id)].count("grant") == 1


def test_logged_call_hook_charges_success_and_skips_failure(tmp_path, monkeypatch):
    service = _service(tmp_path)
    token_model, _ = _seed_and_pick(service)
    user_id = _make_user(service)
    service.adjust_balance(user_id, 100, note="seed")
    monkeypatch.setattr(billing_module, "user_billing_service", service)

    call = LoggedCall(
        identity={"id": "key-1", "name": "owner", "role": "user", "owner_user_id": user_id},
        endpoint="/v1/chat/completions",
        model=token_model,
        summary="文本生成",
    )

    def handler(payload):
        return {"id": "chatcmpl-test", "usage": {"total_tokens": 1_000_000}}

    response = asyncio.run(call.run(handler, {}))
    assert response == {"id": "chatcmpl-test", "usage": {"total_tokens": 1_000_000}}
    records = service.billing_records(user_id)
    assert len(records) == 1
    assert records[0]["call_id"] == call.call_id
    assert records[0]["amount_cents"] == 10
    assert service.wallet(user_id)["balance_cents"] == 90

    # A failing handler is logged as failed and does not charge.
    failed_call = LoggedCall(
        identity={"id": "key-1", "name": "owner", "role": "user", "owner_user_id": user_id},
        endpoint="/v1/chat/completions",
        model=token_model,
        summary="文本生成",
    )

    def broken_handler(payload):
        raise RuntimeError("upstream exploded")

    asyncio.run(failed_call.run(broken_handler, {}))
    assert service.wallet(user_id)["balance_cents"] == 90
    assert len(service.billing_records(user_id)) == 1


def test_admin_list_users_and_group_crud_smoke(tmp_path):
    service = _service(tmp_path)
    group = service.create_group(
        code="team", name="Team", multiplier_bp=12000, allowed_models=["gpt-6", "gpt-image-2"]
    )
    assert group["allowed_models"] == ["gpt-6", "gpt-image-2"]
    user_id = _make_user(service, group_id=group["id"])
    listing = service.list_users(query="tester")
    assert listing["total"] == 1
    assert listing["items"][0]["id"] == user_id
    assert listing["items"][0]["group_name"] == "Team"
    assert listing["items"][0]["balance_cents"] == 0

    updated = service.update_user(user_id, {"display_name": "改名"})
    assert updated["display_name"] == "改名"
    assert service.model_allowed(user_id, "gpt-6") is True
    assert service.model_allowed(user_id, "not-allowed") is False

    with pytest.raises(Exception):
        service.delete_group(group["id"])
    group2 = service.create_group(code="empty", name="Empty")
    assert service.delete_group(group2["id"])["deleted"] is True

    plans = service.create_plan(code="p1", name="P1")
    assert service.update_plan(plans["id"], {"price_cents": 20})["price_cents"] == 20
    assert service.delete_plan(plans["id"])["deleted"] is True
