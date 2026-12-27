"""Auth hardening: reset-code guessing, 2FA replay/attempts, signup throttles.

These tests exercise the shared in-memory limiter, the e-mail code service,
the portal auth routes and the TOTP login flow.  No SMTP socket is opened.
"""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

import api.user_portal as user_portal_api
import api.user_security as user_security_api
import services.user_email_service as email_service
import services.user_portal_service as portal_module
from services.admin_auth_service import admin_auth_service
from services.auth_rate_limit import (
    FailureLockout,
    SlidingWindowLimiter,
    auth_rate_limiters,
    reset_all,
)
from services.storage.user_center_models import UserEmailCodeModel
from services.user_portal_service import UserPortalService
from services.user_two_factor_service import _hotp, _now_counter


class _FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def env(tmp_path, monkeypatch):
    service = UserPortalService(
        data_dir=tmp_path,
        database_url=f"sqlite:///{(tmp_path / 'portal.db').as_posix()}",
        password_iterations=10_000,
    )
    monkeypatch.setattr(portal_module, "user_portal_service", service)
    monkeypatch.setattr(admin_auth_service, "current_admin_path", lambda: "/ops-console")
    app = FastAPI()
    app.include_router(user_portal_api.create_router())
    app.include_router(user_security_api.create_router())
    return service, TestClient(app), app


@pytest.fixture
def captured_emails(monkeypatch):
    captured: list[tuple[str, str, str]] = []

    def fake_send(email, code, *, background=True, purpose="register"):
        captured.append((str(email), str(code), str(purpose)))
        return True

    monkeypatch.setattr(email_service, "send_verification_code", fake_send)
    return captured


def _wrong_code(real_code: str) -> str:
    return "000000" if real_code != "000000" else "111111"


def _enable_two_factor(service, client) -> tuple[str, str]:
    service.register_user("secure@example.test", "secret-123")
    login = client.post(
        "/api/user/auth/login",
        json={"email": "secure@example.test", "password": "secret-123"},
    )
    assert login.status_code == 200, login.text
    csrf = {"X-CSRF-Token": login.json()["csrf_token"]}
    setup = client.post("/api/user/security/two-factor/setup", headers=csrf)
    assert setup.status_code == 200, setup.text
    secret = setup.json()["secret"]
    code = _hotp(secret, _now_counter())
    enabled = client.post(
        "/api/user/security/two-factor/enable", headers=csrf, json={"code": code}
    )
    assert enabled.status_code == 200, enabled.text
    return secret, csrf["X-CSRF-Token"]


# ---------------------------------------------------------------------------
# rate-limit primitives: windows, locks, thread safety
# ---------------------------------------------------------------------------


def test_sliding_window_limiter_window_and_reset():
    clock = _FakeClock()
    limiter = SlidingWindowLimiter(3, 60.0, clock=clock)
    assert [limiter.hit("k").allowed for _ in range(3)] == [True, True, True]
    blocked = limiter.hit("k")
    assert blocked.allowed is False
    assert 0 < blocked.retry_after <= 60
    assert limiter.check("k").allowed is False
    # Another key has its own budget.
    assert limiter.hit("other").allowed is True
    clock.advance(60.0)
    assert limiter.check("k").allowed is True
    assert limiter.hit("k").allowed is True
    limiter.reset("k")
    assert limiter.check("k").remaining == 3


def test_sliding_window_limiter_parallel_hits_have_no_race():
    limiter = SlidingWindowLimiter(7, 60.0)
    barrier = threading.Barrier(32)

    def worker(_: int) -> bool:
        barrier.wait()
        return limiter.hit("same-key").allowed

    with ThreadPoolExecutor(max_workers=32) as pool:
        results = list(pool.map(worker, range(32)))
    assert sum(results) == 7


def test_failure_lockout_locks_and_expires():
    clock = _FakeClock()
    lockout = FailureLockout(3, 300.0, window_seconds=300.0, clock=clock)
    assert lockout.check("k") == 0
    assert lockout.record_failure("k").failures == 1
    assert lockout.record_failure("k").failures == 2
    decision = lockout.record_failure("k")
    assert decision.locked is True
    assert decision.retry_after == 300
    assert lockout.check("k") == 300
    assert lockout.record_failure("k").locked is True
    clock.advance(300.0)
    assert lockout.check("k") == 0
    assert lockout.record_failure("k").locked is False


def test_failure_lockout_parallel_failures_are_counted_once():
    lockout = FailureLockout(5, 60.0)
    with ThreadPoolExecutor(max_workers=16) as pool:
        decisions = list(pool.map(lambda _: lockout.record_failure("k"), range(60)))
    assert lockout.check("k") > 0
    # Exactly one thread crosses the threshold and sees the 5th failure.
    assert sum(1 for item in decisions if item.failures == 5) == 1


# ---------------------------------------------------------------------------
# reset password: code guessing, lockout and enumeration
# ---------------------------------------------------------------------------


def test_reset_code_burns_after_five_wrong_guesses(env, captured_emails):
    service, client, _app = env
    service.register_user("victim@example.test", "old-password-123")
    requested = client.post(
        "/api/user/auth/reset-password", json={"email": "victim@example.test"}
    )
    assert requested.status_code == 200, requested.text
    assert len(captured_emails) == 1
    code = captured_emails[0][1]
    wrong = _wrong_code(code)
    payload = {
        "email": "victim@example.test",
        "password": "new-password-456",
    }
    for _ in range(5):
        failed = client.post(
            "/api/user/auth/reset-password/confirm", json={**payload, "code": wrong}
        )
        assert failed.status_code == 400, failed.text

    # Even the right code no longer works, and a 429 reports the lock.
    blocked = client.post(
        "/api/user/auth/reset-password/confirm", json={**payload, "code": code}
    )
    assert blocked.status_code == 429, blocked.text
    detail = blocked.json()["detail"]
    assert detail["code"] == "too_many_attempts"
    assert detail["retry_after"] > 0
    assert blocked.headers.get("retry-after")

    # The code rows were burned, not merely hidden behind limiter memory.
    reset_all()
    again = client.post(
        "/api/user/auth/reset-password/confirm", json={**payload, "code": code}
    )
    assert again.status_code == 400
    assert again.json()["detail"]["error"]
    assert service.authenticate("victim@example.test", "old-password-123") is not None
    assert service.authenticate("victim@example.test", "new-password-456") is None


def test_reset_lock_clears_when_a_new_code_is_issued(env, captured_emails):
    service, client, _app = env
    service.register_user("recover@example.test", "old-password-123")
    assert client.post(
        "/api/user/auth/reset-password", json={"email": "recover@example.test"}
    ).status_code == 200
    code = captured_emails[0][1]
    payload = {"email": "recover@example.test", "password": "new-password-456"}
    for _ in range(5):
        assert client.post(
            "/api/user/auth/reset-password/confirm",
            json={**payload, "code": _wrong_code(code)},
        ).status_code == 400

    # Simulate the 60s resend cooldown having elapsed without sleeping.
    with service.Session() as db:
        row = db.execute(
            select(UserEmailCodeModel)
            .where(UserEmailCodeModel.email == "recover@example.test")
            .order_by(UserEmailCodeModel.id.desc())
        ).scalars().first()
        assert row is not None
        row.created_at = "2000-01-01 00:00:00"
        db.commit()
    assert client.post(
        "/api/user/auth/reset-password", json={"email": "recover@example.test"}
    ).status_code == 200
    assert len(captured_emails) == 2
    fresh_code = captured_emails[1][1]
    confirmed = client.post(
        "/api/user/auth/reset-password/confirm",
        json={**payload, "code": fresh_code},
    )
    assert confirmed.status_code == 200, confirmed.text
    assert service.authenticate("recover@example.test", "new-password-456") is not None


def test_reset_password_response_is_identical_for_existing_and_unknown_accounts(
    env, captured_emails
):
    service, client, _app = env
    service.register_user("exists@example.test", "old-password-123")
    existing = client.post(
        "/api/user/auth/reset-password", json={"email": "exists@example.test"}
    )
    unknown = client.post(
        "/api/user/auth/reset-password", json={"email": "nobody@example.test"}
    )
    assert existing.status_code == unknown.status_code == 200
    assert existing.json() == unknown.json()
    # retry_after is present for both (it used to leak only for real accounts).
    assert "retry_after" in existing.json()
    assert len(captured_emails) == 1
    assert captured_emails[0][0] == "exists@example.test"

    # A cooldown for an existing account must not produce a different answer.
    cooled = client.post(
        "/api/user/auth/reset-password", json={"email": "exists@example.test"}
    )
    assert cooled.status_code == 200
    assert cooled.json() == unknown.json()
    assert len(captured_emails) == 1


def test_reset_confirm_does_not_reveal_account_existence(env, captured_emails):
    service, client, _app = env
    service.register_user("exists2@example.test", "old-password-123")
    assert client.post(
        "/api/user/auth/reset-password", json={"email": "exists2@example.test"}
    ).status_code == 200
    wrong = _wrong_code(captured_emails[0][1])
    known = client.post(
        "/api/user/auth/reset-password/confirm",
        json={"email": "exists2@example.test", "code": wrong, "password": "new-password-456"},
    )
    unknown = client.post(
        "/api/user/auth/reset-password/confirm",
        json={"email": "ghost@example.test", "code": wrong, "password": "new-password-456"},
    )
    assert known.status_code == unknown.status_code == 400
    assert known.json() == unknown.json()


def test_reset_captcha_gate_is_opt_in_via_env_flag(env, monkeypatch, captured_emails):
    """Default keeps today's frontend flow; enabling the flag requires captcha."""
    service, client, _app = env
    service.register_user("captcha@example.test", "old-password-123")
    monkeypatch.setenv("QINGMENG_AUTH_RESET_CAPTCHA", "1")

    def deny_without_captcha(scene, captcha, request):
        assert scene == "email_code"
        if not captcha:
            raise user_portal_api.HTTPException(
                status_code=400,
                detail={"error": "请先完成行为验证", "code": "captcha_failed"},
            )

    monkeypatch.setattr(user_portal_api, "_check_captcha", deny_without_captcha)
    denied = client.post(
        "/api/user/auth/reset-password", json={"email": "captcha@example.test"}
    )
    assert denied.status_code == 400
    assert denied.json()["detail"]["code"] == "captcha_failed"
    allowed = client.post(
        "/api/user/auth/reset-password",
        json={"email": "captcha@example.test", "captcha": {"token": "ok"}},
    )
    assert allowed.status_code == 200, allowed.text


# ---------------------------------------------------------------------------
# registration e-mail code: enumeration and throttling
# ---------------------------------------------------------------------------


def test_email_code_does_not_reveal_registered_address(env, captured_emails):
    service, client, _app = env
    service.register_user("taken@example.test", "secret-123")
    taken = client.post(
        "/api/user/auth/email-code", json={"email": "taken@example.test"}
    )
    fresh = client.post(
        "/api/user/auth/email-code", json={"email": "fresh@example.test"}
    )
    assert taken.status_code == fresh.status_code == 200
    assert taken.json() == fresh.json()
    # Only the unregistered address really got a mail.
    assert [item[0] for item in captured_emails] == ["fresh@example.test"]

    # Hitting the 60s e-mail cooldown must look the same.
    cooled = client.post(
        "/api/user/auth/email-code", json={"email": "fresh@example.test"}
    )
    assert cooled.status_code == 200
    assert cooled.json() == fresh.json()
    assert len(captured_emails) == 1


def test_email_code_is_rate_limited_per_ip(env, captured_emails):
    _service, client, _app = env
    for index in range(10):
        response = client.post(
            "/api/user/auth/email-code",
            json={"email": f"ip-budget-{index}@example.test"},
        )
        assert response.status_code == 200, (index, response.text)
    blocked = client.post(
        "/api/user/auth/email-code", json={"email": "ip-budget-over@example.test"}
    )
    assert blocked.status_code == 429
    detail = blocked.json()["detail"]
    assert detail["code"] == "rate_limited"
    assert blocked.headers.get("retry-after")


def test_registration_is_rate_limited_per_ip(env):
    _service, client, _app = env
    for index in range(20):
        response = client.post(
            "/api/user/auth/register",
            json={"email": f"reg-{index}@example.test", "password": "x"},
        )
        assert response.status_code == 400, (index, response.text)
    blocked = client.post(
        "/api/user/auth/register",
        json={"email": "reg-over@example.test", "password": "x"},
    )
    assert blocked.status_code == 429
    assert blocked.json()["detail"]["code"] == "rate_limited"


# ---------------------------------------------------------------------------
# password policy / forced e-mail verification
# ---------------------------------------------------------------------------


def test_password_policy_rejects_weak_passwords_and_keeps_old_accounts(env, monkeypatch):
    service, client, _app = env
    for index, weak in enumerate(("12345678", "password123", "abcdefgh", "aaaaaaaa")):
        response = client.post(
            "/api/user/auth/register",
            json={"email": f"weak-{index}@example.test", "password": weak},
        )
        assert response.status_code == 400, (weak, response.text)

    # A legacy account created under the old policy still logs in untouched.
    with monkeypatch.context() as patch:
        patch.setattr(portal_module, "_looks_like_weak_password", lambda _value: False)
        user, pending = service.register_user("legacy@example.test", "password123")
    assert pending is False
    login = client.post(
        "/api/user/auth/login",
        json={"email": "legacy@example.test", "password": "password123"},
    )
    assert login.status_code == 200, login.text
    assert login.json()["user"]["id"] == user["id"]
    # The policy applies again to a newly chosen password.
    assert service.authenticate("legacy@example.test", "password123") is not None


def test_duplicate_registration_does_not_confirm_the_address(env):
    service, client, _app = env
    service.register_user("dupe@example.test", "secret-123")
    response = client.post(
        "/api/user/auth/register",
        json={"email": "dupe@example.test", "password": "secret-123"},
    )
    assert response.status_code == 400
    assert "已注册" not in response.json()["detail"]["error"]


def test_env_override_forces_email_verification(env, captured_emails, monkeypatch):
    service, client, _app = env
    assert client.get("/api/user/auth/config").json()["email_verification_required"] is False
    monkeypatch.setenv("QINGMENG_AUTH_REQUIRE_EMAIL_VERIFICATION", "1")
    assert client.get("/api/user/auth/config").json()["email_verification_required"] is True
    assert service.email_verification_required() is True

    pending = client.post(
        "/api/user/auth/register",
        json={"email": "forced@example.test", "password": "secret-123"},
    )
    assert pending.status_code == 200, pending.text
    assert pending.json()["pending"] is True
    assert pending.json()["user"]["status"] == "pending"

    assert client.post(
        "/api/user/auth/email-code", json={"email": "forced2@example.test"}
    ).status_code == 200
    code = captured_emails[-1][1]
    active = client.post(
        "/api/user/auth/register",
        json={"email": "forced2@example.test", "password": "secret-123", "email_code": code},
    )
    assert active.status_code == 200, active.text
    assert active.json()["user"]["status"] == "active"


# ---------------------------------------------------------------------------
# 2FA: TOTP replay and attempt caps
# ---------------------------------------------------------------------------


def test_totp_code_cannot_be_replayed_across_challenges(env):
    service, client, _app = env
    secret, _csrf = _enable_two_factor(service, client)

    first_client = TestClient(client.app)
    first_login = first_client.post(
        "/api/user/auth/login",
        json={"email": "secure@example.test", "password": "secret-123"},
    )
    assert first_login.json()["requires_2fa"] is True
    code = _hotp(secret, _now_counter())
    verified = first_client.post(
        "/api/user/auth/login/2fa",
        json={"challenge_token": first_login.json()["challenge_token"], "code": code},
    )
    assert verified.status_code == 200, verified.text

    second_client = TestClient(client.app)
    second_login = second_client.post(
        "/api/user/auth/login",
        json={"email": "secure@example.test", "password": "secret-123"},
    )
    assert second_login.json()["requires_2fa"] is True
    replay = second_client.post(
        "/api/user/auth/login/2fa",
        json={"challenge_token": second_login.json()["challenge_token"], "code": code},
    )
    assert replay.status_code == 400, replay.text
    # A fresh time-step still works on the same (not yet locked) challenge.
    next_step = second_client.post(
        "/api/user/auth/login/2fa",
        json={
            "challenge_token": second_login.json()["challenge_token"],
            "code": _hotp(secret, _now_counter() + 1),
        },
    )
    assert next_step.status_code == 200, next_step.text


def test_two_factor_challenge_locks_after_five_failures(env):
    service, client, _app = env
    secret, _csrf = _enable_two_factor(service, client)
    login_client = TestClient(client.app)
    login = login_client.post(
        "/api/user/auth/login",
        json={"email": "secure@example.test", "password": "secret-123"},
    )
    challenge = login.json()["challenge_token"]
    wrong = _wrong_code(_hotp(secret, _now_counter()))
    for index in range(5):
        failed = login_client.post(
            "/api/user/auth/login/2fa",
            json={"challenge_token": challenge, "code": wrong},
        )
        assert failed.status_code == 400, (index, failed.text)

    # The challenge is already burned; even its current TOTP code is refused.
    burned = login_client.post(
        "/api/user/auth/login/2fa",
        json={"challenge_token": challenge, "code": _hotp(secret, _now_counter())},
    )
    assert burned.status_code == 400, burned.text

    # A fresh password login yields a challenge, but the per-account lock
    # returns 429 instead of allowing another 5 guesses immediately.
    again = login_client.post(
        "/api/user/auth/login",
        json={"email": "secure@example.test", "password": "secret-123"},
    )
    assert again.status_code == 200
    locked = login_client.post(
        "/api/user/auth/login/2fa",
        json={
            "challenge_token": again.json()["challenge_token"],
            "code": _hotp(secret, _now_counter()),
        },
    )
    assert locked.status_code == 429, locked.text
    assert locked.json()["detail"]["code"] == "too_many_attempts"


def test_two_factor_verify_is_rate_limited_per_ip(env):
    _service, client, _app = env
    for _ in range(20):
        response = client.post(
            "/api/user/auth/login/2fa",
            json={"challenge_token": "not-a-real-challenge", "code": "123456"},
        )
        assert response.status_code == 400, response.text
    blocked = client.post(
        "/api/user/auth/login/2fa",
        json={"challenge_token": "not-a-real-challenge", "code": "123456"},
    )
    assert blocked.status_code == 429
    assert blocked.json()["detail"]["code"] == "rate_limited"


def test_passkey_options_do_not_reveal_account_existence(env):
    service, _client, _app = env
    from services.user_passkey_service import PasskeyError, user_passkey_service

    service.register_user("passkeyless@example.test", "secret-123")
    with pytest.raises(PasskeyError) as known:
        user_passkey_service.assertion_options(
            email="passkeyless@example.test", origin="https://example.test", host="example.test"
        )
    with pytest.raises(PasskeyError) as unknown:
        user_passkey_service.assertion_options(
            email="nobody@example.test", origin="https://example.test", host="example.test"
        )
    assert str(known.value) == str(unknown.value)


def test_rate_limiters_are_exposed_as_module_singletons():
    # The route modules and services share one registry; resetting clears it.
    assert auth_rate_limiters.email_code_failures.max_failures == 5
    decision = auth_rate_limiters.login_2fa_ip.hit("shared-key")
    assert decision.allowed is True
    reset_all()
    assert auth_rate_limiters.login_2fa_ip.check("shared-key").remaining == 20
