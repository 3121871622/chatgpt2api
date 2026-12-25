"""Tests for epay v1 settings, checkout link signing and the notify endpoint.

All tests use an isolated SQLite file under pytest's tmp_path and a fake
billing service.  Nothing here talks to the network or a real payment gateway.
"""
from __future__ import annotations

import json
import os
import stat
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from api import epay_admin, payment_epay
from services import epay_service as epay
from services.epay_service import EpayDisabledError, EpayError, EpayService
from services.storage.user_center_models import (
    UserPaymentEventModel,
    UserRechargeOrderModel,
)
from utils.timezone import beijing_now_str

TEST_KEY = "test-epay-key"
TEST_PID = "1001"
TEST_ORDER = "QM20261224000000TEST0001"
OTHER_ORDER = "QM20261224000000TEST0002"
AUTH = {"Authorization": f"Bearer {os.environ.get('QINGMENG_AUTH_KEY', 'test-auth-key')}"}

# Independently computed (see the task report): ASCII-only parameter set with
# sign/sign_type/empty values excluded, sorted by key, ``&``-joined, key
# appended directly, MD5 lower hex.
KNOWN_SIGN_VECTOR = "a236d963a8e6622343e63aaf7965bfb7"
KNOWN_SIGN_PARAMS = {
    "pid": "1001",
    "type": "alipay",
    "out_trade_no": "QM20261224000000TEST0001",
    "notify_url": "https://example.com/api/payment/epay/notify",
    "return_url": "https://example.com/user",
    "name": "VIP",
    "money": "1.00",
    "sign_type": "MD5",
}


@pytest.fixture()
def svc(tmp_path, monkeypatch):
    # Host-level EPAY_* variables must not influence these unit tests.
    for names in epay._ENV_FIELDS.values():
        for name in names:
            monkeypatch.delenv(name, raising=False)
    service = EpayService(
        data_dir=tmp_path,
        database_url=f"sqlite:///{(tmp_path / 'epay.db').as_posix()}",
    )
    monkeypatch.setattr(epay, "epay_service", service)
    return service


def _configure(service: EpayService, **overrides):
    patch = {
        "enabled": True,
        "mode": "epay",
        "gateway_url": "https://pay.example.test",
        "pid": TEST_PID,
        "merchant_key": TEST_KEY,
        "notify_url": "https://qm.example.test/api/payment/epay/notify",
        "return_url": "https://qm.example.test/user/#/wallet",
        "channels": ["alipay", "wxpay"],
        "default_channel": "alipay",
        "min_amount_cents": 1,
        "sign_type": "MD5",
    }
    patch.update(overrides)
    return service.update_settings(patch)


def _add_order(
    service: EpayService,
    order_id: str = TEST_ORDER,
    amount_cents: int = 100,
    status: str = "pending",
    provider: str = "epay",
    provider_trade_no: str = "",
    provider_order: str | None = None,
):
    now = beijing_now_str()
    with service.Session() as session:
        session.add(
            UserRechargeOrderModel(
                id=order_id,
                user_id="user-1",
                kind="topup",
                plan_id=None,
                amount_cents=amount_cents,
                status=status,
                provider=provider,
                provider_order=provider_order if provider_order is not None else order_id,
                provider_trade_no=provider_trade_no,
                pay_url="",
                created_at=now,
                paid_at=now if status == "paid" else "",
                expires_at="",
                updated_at=now,
            )
        )
        session.commit()


def _notify_params(
    order_id: str = TEST_ORDER,
    amount_cents: int = 100,
    *,
    trade_no: str = "T2026122400000001",
    pid: str = TEST_PID,
    trade_status: str = "TRADE_SUCCESS",
    key: str = TEST_KEY,
    **extra,
):
    params = {
        "pid": pid,
        "trade_no": trade_no,
        "out_trade_no": order_id,
        "type": "alipay",
        "name": "VIP",
        "money": epay.cents_to_money(amount_cents),
        "trade_status": trade_status,
    }
    params.update(extra)
    params["sign"] = epay.sign_params(params, key)
    params["sign_type"] = "MD5"
    return params


def _notice_count(service: EpayService) -> int:
    with service.Session() as session:
        return int(session.execute(select(func.count(UserPaymentEventModel.id))).scalar_one())


def _order_status(service: EpayService, order_id: str = TEST_ORDER) -> str:
    with service.Session() as session:
        order = session.get(UserRechargeOrderModel, order_id)
        assert order is not None
        return str(order.status)


class _FakeBilling:
    """Minimal stand-in for user_billing_service.mark_recharge_order_paid."""

    def __init__(self, service: EpayService):
        self.service = service
        self.calls: list[tuple[str, str, str]] = []

    def mark_recharge_order_paid(
        self, order_id: str, *, provider_trade_no: str = "", provider: str = "epay"
    ):
        self.calls.append((order_id, provider, provider_trade_no))
        with self.service.Session() as session:
            order = session.get(UserRechargeOrderModel, order_id)
            if order is None:
                return None
            if order.status == "paid":
                return {"id": order.id, "status": order.status}
            if order.status != "pending":
                raise ValueError(f"订单状态为 {order.status}，不能标记为已支付")
            now = beijing_now_str()
            order.status = "paid"
            order.paid_at = now
            order.provider = provider
            order.provider_trade_no = provider_trade_no
            order.updated_at = now
            session.commit()
            return {
                "id": order.id,
                "status": order.status,
                "provider": provider,
                "provider_trade_no": provider_trade_no,
            }


def _notify_client(monkeypatch, billing):
    app = FastAPI()
    app.include_router(payment_epay.create_router())
    monkeypatch.setattr(payment_epay, "user_billing_service", billing)
    return TestClient(app)


# ---------------------------------------------------------------------------
# signature / settings
# ---------------------------------------------------------------------------

def test_sign_vector_verify_and_tamper_detection():
    assert epay.sign_params(KNOWN_SIGN_PARAMS, TEST_KEY) == KNOWN_SIGN_VECTOR
    signed = {**KNOWN_SIGN_PARAMS, "sign": KNOWN_SIGN_VECTOR}
    assert epay.verify_sign(signed, TEST_KEY) is True
    # Empty values, sign and sign_type do not participate in the canonical string.
    with_empty = {**KNOWN_SIGN_PARAMS, "param": ""}
    assert epay.sign_params(with_empty, TEST_KEY) == KNOWN_SIGN_VECTOR
    tampered = {**signed, "money": "1.01"}
    assert epay.verify_sign(tampered, TEST_KEY) is False
    assert epay.verify_sign({**signed, "sign": "0" * 32}, TEST_KEY) is False
    assert epay.verify_sign(signed, "wrong-key") is False
    # Non-ASCII values are signed as UTF-8 and round-trip.
    chinese = {**KNOWN_SIGN_PARAMS, "name": "VIP会员"}
    assert epay.verify_sign({**chinese, "sign": epay.sign_params(chinese, TEST_KEY)}, TEST_KEY)


def test_money_parser_is_strict():
    assert epay.money_to_cents("1.00") == 100
    assert epay.money_to_cents("0.01") == 1
    assert epay.money_to_cents("1") == 100
    for bad in ("1.001", "-1.00", "1e2", "NaN", "Infinity", " 1.00x", "1,00"):
        assert epay.money_to_cents(bad) is None, bad


def test_settings_masked_and_key_retention(svc):
    assert svc.public_settings()["has_key"] is False
    assert svc.public_settings()["ready"] is False
    with pytest.raises(EpayError):
        svc.update_settings({"enabled": True})  # missing gateway/pid/key/notify

    view = _configure(svc)
    assert view["has_key"] is True
    assert view["merchant_key"] == epay.MASK
    assert view["merchant_key_masked"] == epay.MASK
    assert TEST_KEY not in json.dumps(view, ensure_ascii=False)
    assert view["ready"] is True and view["available"] is True
    assert svc.internal_settings()["merchant_key"] == TEST_KEY

    # Re-sending the mask / blank leaves the stored key untouched.
    updated = svc.update_settings({"merchant_key": "***", "default_channel": "wxpay"})
    assert updated["default_channel"] == "wxpay"
    assert updated["has_key"] is True
    assert svc.internal_settings()["merchant_key"] == TEST_KEY
    svc.update_settings({"merchant_key": ""})
    assert svc.internal_settings()["merchant_key"] == TEST_KEY

    # clear_merchant_key only works when epay is not left enabled/ready-less.
    with pytest.raises(EpayError):
        svc.update_settings({"clear_merchant_key": True})
    svc.update_settings({"enabled": False, "clear_merchant_key": True})
    assert svc.public_settings()["has_key"] is False

    settings_file = svc.settings_path
    assert settings_file.exists()
    raw = json.loads(settings_file.read_text(encoding="utf-8"))
    assert raw["merchant_key"] == ""
    if os.name != "nt":
        assert stat.S_IMODE(settings_file.stat().st_mode) == 0o600


def test_settings_environment_override(svc, monkeypatch):
    _configure(svc)
    monkeypatch.setenv("EPAY_PID", "2222")
    monkeypatch.setenv("EPAY_CHANNELS", "wxpay")
    view = svc.public_settings()
    assert view["pid"] == "2222"
    assert view["channels"] == ["wxpay"]
    assert view["default_channel"] == "wxpay"  # repaired to the first channel
    assert "pid" in view["env_overrides"] and "channels" in view["env_overrides"]
    assert TEST_KEY not in json.dumps(view, ensure_ascii=False)


# ---------------------------------------------------------------------------
# checkout link
# ---------------------------------------------------------------------------

def test_create_payment_url_contract(svc):
    _configure(svc)
    url = svc.create_payment_url({"id": TEST_ORDER, "amount_cents": 123})
    assert url.startswith("https://pay.example.test/submit.php?")
    query = parse_qs(urlsplit(url).query)
    flat = {key: values[0] for key, values in query.items()}
    assert flat["pid"] == TEST_PID
    assert flat["type"] == "alipay"
    assert flat["out_trade_no"] == TEST_ORDER
    assert flat["money"] == "1.23"
    assert flat["notify_url"] == "https://qm.example.test/api/payment/epay/notify"
    assert flat["return_url"] == "https://qm.example.test/user/#/wallet"
    assert flat["sign_type"] == "MD5"
    assert epay.verify_sign(flat, TEST_KEY) is True
    assert TEST_KEY not in url

    wx = svc.create_payment_url({"id": TEST_ORDER, "amount_cents": 100, "pay_type": "wxpay"})
    assert parse_qs(urlsplit(wx).query)["type"] == ["wxpay"]

    with pytest.raises(EpayError):
        svc.create_payment_url({"id": TEST_ORDER, "amount_cents": 100, "pay_type": "bitcoin"})
    svc.update_settings({"min_amount_cents": 1000})
    with pytest.raises(EpayError):
        svc.create_payment_url({"id": TEST_ORDER, "amount_cents": 999})
    svc.update_settings({"enabled": False})
    with pytest.raises(EpayDisabledError):
        svc.create_payment_url({"id": TEST_ORDER, "amount_cents": 1000})


# ---------------------------------------------------------------------------
# verify_notify
# ---------------------------------------------------------------------------

def test_verify_notify_accepts_exact_match(svc):
    _configure(svc)
    _add_order(svc)
    params = _notify_params()
    result = svc.verify_notify(params)
    assert result["ok"] is True
    assert result["reason"] == "ok"
    assert result["duplicate"] is False
    assert result["order_id"] == TEST_ORDER
    assert result["amount_cents"] == 100
    assert result["trade_no"] == "T2026122400000001"
    assert result["order"]["status"] == "pending"

    # A second lookups sees the same pending row until billing marks it paid.
    assert svc.verify_notify(params)["ok"] is True


def test_verify_notify_rejects_tampering_and_mismatches(svc):
    _configure(svc)
    _add_order(svc)
    assert svc.verify_notify(_notify_params())["ok"] is True

    # Unsigned-ish tamper: changing money breaks the signature.
    bad_sign = dict(_notify_params())
    bad_sign["money"] = "1.01"
    assert svc.verify_notify(bad_sign)["reason"] == "invalid_signature"

    # Signed by the merchant key but for a different amount than the order.
    wrong_amount = _notify_params(amount_cents=101)
    result = svc.verify_notify(wrong_amount)
    assert result["ok"] is False and result["reason"] == "amount_mismatch"

    wrong_pid = _notify_params(pid="9999")
    assert svc.verify_notify(wrong_pid)["reason"] == "pid_mismatch"

    failed_status = _notify_params(trade_status="WAIT_BUYER_PAY")
    assert svc.verify_notify(failed_status)["reason"] == "trade_not_success"

    unknown = _notify_params(order_id="QM20261224000000NOPE0001")
    assert svc.verify_notify(unknown)["reason"] == "order_not_found"

    rsa = dict(_notify_params(), sign_type="RSA")
    assert svc.verify_notify(rsa)["reason"] == "unsupported_sign_type"

    # None of the rejected attempts changed the order.
    assert _order_status(svc) == "pending"


def test_verify_notify_paid_order_is_duplicate_but_trade_no_conflict_is_rejected(svc):
    _configure(svc)
    _add_order(svc, status="paid", provider_trade_no="T-OLD")
    same = _notify_params(trade_no="T-OLD")
    result = svc.verify_notify(same)
    assert result["ok"] is True and result["duplicate"] is True

    # Same paid order, a different provider trade number: refuse to overwrite.
    conflict = _notify_params(trade_no="T-OTHER")
    assert svc.verify_notify(conflict)["reason"] == "trade_no_conflict"

    _add_order(svc, order_id=OTHER_ORDER, status="canceled")
    canceled = _notify_params(order_id=OTHER_ORDER, trade_no="T-CANCELED")
    assert svc.verify_notify(canceled)["reason"] == "order_not_pending"


# ---------------------------------------------------------------------------
# notify endpoint
# ---------------------------------------------------------------------------

def test_notify_endpoint_success_then_idempotent(svc, monkeypatch):
    _configure(svc)
    _add_order(svc)
    fake = _FakeBilling(svc)
    client = _notify_client(monkeypatch, fake)
    params = _notify_params()

    first = client.post("/api/payment/epay/notify", data=params)
    assert first.status_code == 200
    assert first.text == "success"
    assert _order_status(svc) == "paid"
    assert _notice_count(svc) == 1
    assert fake.calls == [(TEST_ORDER, "epay", "T2026122400000001")]

    second = client.post("/api/payment/epay/notify", data=params)
    assert second.status_code == 200
    assert second.text == "success"
    assert _order_status(svc) == "paid"
    assert _notice_count(svc) == 1
    assert len(fake.calls) == 1  # already paid + event exists -> no second mark call

    event = svc.get_payment_event("epay:T2026122400000001")
    assert event is not None and event["provider"] == "epay"
    payload = event["payload"]
    assert payload["out_trade_no"] == TEST_ORDER
    assert "sign" not in payload and "sign_type" not in payload
    assert TEST_KEY not in json.dumps(payload, ensure_ascii=False)


def test_notify_endpoint_rejects_bad_signature_and_amount(svc, monkeypatch):
    _configure(svc)
    _add_order(svc)
    fake = _FakeBilling(svc)
    client = _notify_client(monkeypatch, fake)

    unsigned = dict(_notify_params())
    unsigned["money"] = "0.01"
    bad = client.post("/api/payment/epay/notify", data=unsigned)
    assert bad.status_code == 200 and bad.text == "fail"
    assert _order_status(svc) == "pending"
    assert _notice_count(svc) == 0 and fake.calls == []

    # Correctly signed but different amount must not reach billing either.
    wrong_amount = _notify_params(amount_cents=99)
    bad2 = client.post("/api/payment/epay/notify", data=wrong_amount)
    assert bad2.text == "fail"
    assert _order_status(svc) == "pending"
    assert _notice_count(svc) == 0 and fake.calls == []

    forbidden = client.post("/api/payment/epay/notify", data=params_without_sign())
    assert forbidden.text == "fail"
    assert _order_status(svc) == "pending"


def params_without_sign() -> dict[str, str]:
    params = _notify_params()
    params.pop("sign", None)
    return params


def test_notify_accepts_get_query_and_recovers_from_event_then_crash(svc, monkeypatch):
    _configure(svc)
    _add_order(svc)
    fake = _FakeBilling(svc)
    client = _notify_client(monkeypatch, fake)

    # GET query compatibility (classic epay notify).
    via_get = client.get("/api/payment/epay/notify", params=_notify_params(trade_no="T-GET"))
    assert via_get.status_code == 200 and via_get.text == "success"
    assert _order_status(svc) == "paid"
    assert fake.calls[-1] == (TEST_ORDER, "epay", "T-GET")

    # Simulate: event was recorded by a previous attempt, then the process
    # crashed *before* billing marked the order paid.  Replaying the verified
    # notification must still drive the idempotent mark-paid call.
    _add_order(svc, order_id=OTHER_ORDER)
    params = _notify_params(order_id=OTHER_ORDER, trade_no="T-RECOVER")
    assert svc.record_payment_event(
        "epay:T-RECOVER", {"out_trade_no": OTHER_ORDER, "trade_no": "T-RECOVER"}
    ) is True
    assert _order_status(svc, OTHER_ORDER) == "pending"
    recovered = client.post("/api/payment/epay/notify", data=params)
    assert recovered.text == "success"
    assert _order_status(svc, OTHER_ORDER) == "paid"
    assert ("QM20261224000000TEST0002", "epay", "T-RECOVER") in fake.calls
    assert _notice_count(svc) == 2


def test_notify_event_key_cannot_be_replayed_for_another_order(svc, monkeypatch):
    _configure(svc)
    _add_order(svc, order_id=OTHER_ORDER)
    fake = _FakeBilling(svc)
    client = _notify_client(monkeypatch, fake)

    # An existing event for the same provider trade_no but an unrelated order
    # means the notification is inconsistent: do not credit.
    assert svc.record_payment_event(
        "epay:T-CONFLICT", {"out_trade_no": "SOME-OTHER-ORDER"}
    ) is True
    params = _notify_params(order_id=OTHER_ORDER, trade_no="T-CONFLICT")
    response = client.post("/api/payment/epay/notify", data=params)
    assert response.text == "fail"
    assert _order_status(svc, OTHER_ORDER) == "pending"
    assert fake.calls == []


def test_notify_duplicate_parameters_are_rejected(svc, monkeypatch):
    _configure(svc)
    _add_order(svc)
    fake = _FakeBilling(svc)
    client = _notify_client(monkeypatch, fake)
    params = _notify_params()
    query = "&".join(f"{k}={v}" for k, v in params.items())
    # Duplicate sign in the query string: the API must not pick one silently.
    response = client.post(
        f"/api/payment/epay/notify?{query}&sign={'a' * 32}",
        data=params,
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert response.text == "fail"
    assert _order_status(svc) == "pending"
    assert fake.calls == []


# ---------------------------------------------------------------------------
# admin settings endpoints
# ---------------------------------------------------------------------------

def test_admin_settings_require_admin_and_mask_key(svc, monkeypatch):
    app = FastAPI()
    app.include_router(epay_admin.create_router())
    client = TestClient(app)

    assert client.get("/api/admin/payment-settings").status_code == 401
    assert client.put("/api/admin/payment-settings", json={"enabled": True}).status_code == 401

    before = client.get("/api/admin/payment-settings", headers=AUTH)
    assert before.status_code == 200
    assert before.json()["has_key"] is False

    payload = {
        "enabled": True,
        "gateway_url": "https://pay.example.test",
        "pid": TEST_PID,
        "merchant_key": TEST_KEY,
        "notify_url": "https://qm.example.test/api/payment/epay/notify",
        "return_url": "https://qm.example.test/user/#/wallet",
        "channels": ["alipay", "wxpay"],
        "default_channel": "alipay",
        "min_amount_cents": 1,
    }
    saved = client.put("/api/admin/payment-settings", json=payload, headers=AUTH)
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["has_key"] is True
    assert body["merchant_key"] == epay.MASK
    assert TEST_KEY not in saved.text
    assert body["available"] is True
    assert svc.internal_settings()["merchant_key"] == TEST_KEY

    # Changing another field while echoing the mask must not clear the key.
    after = client.put(
        "/api/admin/payment-settings",
        json={"merchant_key": "***", "default_channel": "wxpay"},
        headers=AUTH,
    )
    assert after.status_code == 200
    assert after.json()["default_channel"] == "wxpay"
    assert after.json()["has_key"] is True
    assert svc.internal_settings()["merchant_key"] == TEST_KEY

    # The secret must not appear in the serialized settings view.
    fetched = client.get("/api/admin/payment-settings", headers=AUTH)
    assert TEST_KEY not in fetched.text
    assert fetched.json()["merchant_key"] == epay.MASK


def test_admin_put_validation_error_is_400(svc):
    app = FastAPI()
    app.include_router(epay_admin.create_router())
    client = TestClient(app)
    response = client.put(
        "/api/admin/payment-settings",
        json={"enabled": True, "mode": "epay"},
        headers=AUTH,
    )
    assert response.status_code == 400
    assert "error" in response.json()["detail"]

    response = client.put(
        "/api/admin/payment-settings",
        json={"sign_type": "RSA"},
        headers=AUTH,
    )
    assert response.status_code == 400


# ---------------------------------------------------------------------------
# browser return (never fulfils)
# ---------------------------------------------------------------------------

def test_return_endpoint_redirects_without_fulfilling(svc):
    _configure(svc)
    _add_order(svc)
    app = FastAPI()
    app.include_router(payment_epay.create_router())
    client = TestClient(app, follow_redirects=False)

    forged = {
        "out_trade_no": TEST_ORDER,
        "trade_no": "FORGED",
        "trade_status": "TRADE_SUCCESS",
        "money": "1.00",
        "sign": "f" * 32,
    }
    response = client.get("/api/payment/epay/return", params=forged)
    assert response.status_code == 302
    location = response.headers["location"]
    parts = urlsplit(location)
    assert f"{parts.scheme}://{parts.netloc}" == "https://qm.example.test"
    assert parts.path == "/user/" and parts.fragment == "/wallet"
    assert parse_qs(parts.query)["out_trade_no"] == [TEST_ORDER]
    assert _order_status(svc) == "pending"
    assert _notice_count(svc) == 0

    # If return_url is mistakenly pointed at this very endpoint, do not loop.
    _configure(svc, return_url="https://qm.example.test/api/payment/epay/return")
    same = client.get("/api/payment/epay/return", params={"out_trade_no": TEST_ORDER})
    assert same.status_code == 200
    assert same.json()["out_trade_no"] == TEST_ORDER
    assert "服务端异步通知" in same.json()["message"]
    assert _order_status(svc) == "pending"

    # Unsafe out_trade_no values are not echoed back.
    injected = client.get(
        "/api/payment/epay/return", params={"out_trade_no": '"><script>alert(1)</script>'}
    )
    assert injected.status_code == 200
    assert "<script>" not in injected.text
    assert injected.json()["out_trade_no"] == ""
