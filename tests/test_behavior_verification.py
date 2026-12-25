"""Behaviour verification settings/signature tests (1.9.91)."""
from __future__ import annotations

import hashlib
import hmac

import pytest

import services.behavior_verification_service as bv
from services.behavior_verification_service import (
    BehaviorVerificationService,
    VerificationConfigError,
    VerificationError,
)


def _configured_geetest4(tmp_path):
    service = BehaviorVerificationService(tmp_path)
    service.update_settings(
        {
            "enabled": True,
            "provider": "geetest4",
            "mode": "bind",
            "geetest4_captcha_id": "gt4-site-id",
            "geetest4_captcha_key": "gt4-secret-key",
            "geetest3_captcha_id": "",
            "geetest3_captcha_key": "",
            "turnstile_site_key": "",
            "turnstile_secret_key": "",
            "protect_register": True,
            "protect_login": True,
            "protect_email_code": True,
        }
    )
    return service


def test_geetest4_verify_computes_hmac_and_accepts_success(tmp_path, monkeypatch):
    service = _configured_geetest4(tmp_path)
    assert service.is_required("register") is True
    assert service.is_required("login") is True
    calls = []

    def fake_post(url, data, **kwargs):
        calls.append((url, dict(data)))
        return {"status": "success", "result": "success"}

    monkeypatch.setattr(bv, "_post", fake_post)
    payload = {
        "lot_number": "lot-number-1",
        "captcha_output": "opaque-output",
        "pass_token": "pass-token",
        "gen_time": "1799999999",
    }
    service.verify("register", payload)
    url, form = calls[0]
    assert "gcaptcha4.geetest.com/validate" in url
    assert "captcha_id=gt4-site-id" in url
    expected = hmac.new(b"gt4-secret-key", b"lot-number-1", hashlib.sha256).hexdigest()
    assert form["sign_token"] == expected
    assert form["lot_number"] == "lot-number-1"
    assert len(form["sign_token"]) == 64


def test_geetest4_verify_requires_payload_and_rejects_fail(tmp_path, monkeypatch):
    service = _configured_geetest4(tmp_path)
    with pytest.raises(VerificationError):
        service.verify("register", None)
    with pytest.raises(VerificationError):
        service.verify("register", {"lot_number": "x"})

    monkeypatch.setattr(bv, "_post", lambda url, data, **kwargs: {"status": "success", "result": "fail"})
    with pytest.raises(VerificationError):
        service.verify(
            "register",
            {
                "lot_number": "lot-number-1",
                "captcha_output": "opaque-output",
                "pass_token": "pass-token",
                "gen_time": "1799999999",
            },
        )


def test_geetest4_verify_accepts_provider_bypass_success(tmp_path, monkeypatch):
    service = _configured_geetest4(tmp_path)
    monkeypatch.setattr(
        bv,
        "_post",
        lambda url, data, **kwargs: {
            "status": "success", "result": "success", "reason": "bypass status",
        },
    )
    service.verify(
        "login",
        {
            "lot_number": "lot-number-1",
            "captcha_output": "opaque-output",
            "pass_token": "pass-token",
            "gen_time": "1799999999",
        },
    )


def test_turnstile_verify_calls_siteverify_and_checks_success(tmp_path, monkeypatch):
    service = BehaviorVerificationService(tmp_path)
    service.update_settings(
        {
            "enabled": True,
            "provider": "turnstile",
            "turnstile_site_key": "turnstile-site",
            "turnstile_secret_key": "turnstile-secret",
        }
    )
    calls = []

    def fake_post(url, data, **kwargs):
        calls.append((url, dict(data)))
        return {"success": True}

    monkeypatch.setattr(bv, "_post", fake_post)
    service.verify("login", {"token": "token-1"}, remote_ip="1.2.3.4")
    assert calls[0][0].startswith("https://challenges.cloudflare.com/turnstile/v0/siteverify")
    assert calls[0][1]["secret"] == "turnstile-secret"
    assert calls[0][1]["response"] == "token-1"
    assert calls[0][1]["remoteip"] == "1.2.3.4"

    monkeypatch.setattr(bv, "_post", lambda url, data, **kwargs: {"success": False})
    with pytest.raises(VerificationError):
        service.verify("login", {"token": "token-2"})


def test_verification_settings_refuse_enable_without_credentials(tmp_path):
    service = BehaviorVerificationService(tmp_path)
    with pytest.raises(VerificationConfigError):
        service.update_settings({"enabled": True, "provider": "geetest4"})
    view = service.admin_view()
    assert view["has_geetest4_key"] is False
    assert "geetest4_captcha_key" not in view
    assert service.is_required("register") is False
