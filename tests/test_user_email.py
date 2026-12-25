"""Tests for the user e-mail notification service and its admin settings API.

``smtplib`` is always replaced with an in-process fake; nothing here opens a
socket or sends a real e-mail.  The fake also records the connection type so
SSL vs STARTTLS behaviour and the configured timeout can be asserted.
"""
from __future__ import annotations

import json
import os
import stat
import threading

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import email_admin
from services import user_email_service as email_service
from services.user_email_service import (
    EmailError,
    EmailNotConfiguredError,
    EmailSendError,
    UserEmailService,
    build_order_paid_email,
    build_subscription_started_email,
    build_verification_code_email,
    build_welcome_email,
)

SECRET = "smtp-secret-password"
AUTH = {"Authorization": f"Bearer {os.environ.get('QINGMENG_AUTH_KEY', 'test-auth-key')}"}

BASE_SETTINGS = {
    "enabled": True,
    "smtp_host": "smtp.example.test",
    "smtp_port": 465,
    "use_ssl": True,
    "username": "mailer@example.test",
    "password": SECRET,
    "from_email": "noreply@example.test",
    "from_name": "倾梦GPT",
    "base_url": "https://qm.example.test/user",
}


class FakeSMTP:
    """Minimal stand-in for smtplib.SMTP / SMTP_SSL."""

    instances: list["FakeSMTP"] = []
    fail = False

    def __init__(self, host, port, timeout=None, context=None):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.context = context
        self.is_ssl = False
        self.login_calls: list[tuple[str, str]] = []
        self.starttls_calls: list[object] = []
        self.messages: list[object] = []
        self.quit_called = False
        FakeSMTP.instances.append(self)

    def starttls(self, context=None):
        self.starttls_calls.append(context)

    def login(self, username, password):
        self.login_calls.append((username, password))

    def send_message(self, message):
        if FakeSMTP.fail:
            raise email_service.smtplib.SMTPException("simulated smtp failure")
        self.messages.append(message)
        return {}

    def quit(self):
        self.quit_called = True


class FakeSMTPSSL(FakeSMTP):
    def __init__(self, host, port, timeout=None, context=None):
        super().__init__(host, port, timeout=timeout, context=context)
        self.is_ssl = True


@pytest.fixture(autouse=True)
def fake_smtp(monkeypatch):
    """Every test gets a fake SMTP transport; no real mail can leave the box."""
    FakeSMTP.instances.clear()
    FakeSMTP.fail = False
    monkeypatch.setattr(email_service.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(email_service.smtplib, "SMTP_SSL", FakeSMTPSSL)
    yield
    FakeSMTP.instances.clear()
    FakeSMTP.fail = False


@pytest.fixture()
def svc(tmp_path, monkeypatch):
    service = UserEmailService(data_dir=tmp_path)
    monkeypatch.setattr(email_service, "user_email_service", service)
    return service


def _configure(svc: UserEmailService, **overrides):
    return svc.update_settings({**BASE_SETTINGS, **overrides})


# ---------------------------------------------------------------------------
# settings: masking, persistence, validation
# ---------------------------------------------------------------------------

def test_settings_mask_password_and_file_mode(svc: UserEmailService):
    saved = _configure(svc)

    assert saved["has_password"] is True
    assert "password" not in saved
    assert SECRET not in json.dumps(saved, ensure_ascii=False)
    assert saved["configured"] is True
    assert saved["ready"] is True
    assert saved["missing"] == []
    assert saved["enabled"] is True

    # The secret is still stored server-side and only the internal view sees it.
    assert svc.internal_settings()["password"] == SECRET
    assert svc.get_settings(masked=False)["password"] == SECRET
    on_disk = json.loads(svc.settings_path.read_text(encoding="utf-8"))
    assert on_disk["password"] == SECRET
    if os.name != "nt":
        assert stat.S_IMODE(svc.settings_path.stat().st_mode) == 0o600


def test_blank_or_masked_password_keeps_existing(svc: UserEmailService):
    _configure(svc)

    for placeholder in ("", "***", "••••••", "********"):
        saved = svc.update_settings({"password": placeholder, "from_name": "改名"})
        assert saved["has_password"] is True
        assert svc.internal_settings()["password"] == SECRET
        assert saved["from_name"] == "改名"

    cleared = svc.update_settings({"clear_password": True, "enabled": False})
    assert cleared["has_password"] is False
    assert "password" not in cleared
    assert svc.internal_settings()["password"] == ""

    # With a username but no password, enabling must be rejected again.
    with pytest.raises(EmailError) as exc_info:
        svc.update_settings({"enabled": True})
    assert "SMTP 密码" in str(exc_info.value)


def test_enabling_requires_connection_fields(svc: UserEmailService):
    with pytest.raises(EmailError) as exc_info:
        svc.update_settings({"enabled": True})
    assert "SMTP 服务器" in str(exc_info.value)
    assert "发件人邮箱" in str(exc_info.value)
    # A rejected update must not flip the persisted switch.
    assert svc.get_settings()["enabled"] is False


def test_ssl_and_starttls_are_exclusive_modes(svc: UserEmailService):
    saved = svc.update_settings(
        {"smtp_host": "smtp.example.test", "from_email": "noreply@example.test", "starttls": True}
    )
    assert saved["starttls"] is True
    assert saved["use_ssl"] is False

    with pytest.raises(EmailError):
        svc.update_settings({"use_ssl": True, "starttls": True})

    saved = svc.update_settings({"use_ssl": True})
    assert saved["use_ssl"] is True
    assert saved["starttls"] is False


@pytest.mark.parametrize(
    "patch",
    [
        {"smtp_port": 0},
        {"smtp_port": 70000},
        {"smtp_port": "not-a-number"},
        {"smtp_host": "smtp://smtp.example.test"},
        {"from_email": "not-an-email"},
        {"base_url": "ftp://qm.example.test"},
        {"from_name": "bad\nname"},
    ],
)
def test_invalid_settings_raise(svc: UserEmailService, patch):
    with pytest.raises(EmailError):
        svc.update_settings(patch)


# ---------------------------------------------------------------------------
# low-level send_email behaviour (smtplib mocked)
# ---------------------------------------------------------------------------

def test_send_email_uses_ssl_login_timeout_and_headers(svc: UserEmailService):
    _configure(svc)
    result = svc.send_email(
        "user@example.test", "测试主题", "纯文本内容", "<p>HTML 内容</p>"
    )

    assert result["ok"] is True
    assert result["to"] == "user@example.test"
    assert result["subject"] == "测试主题"
    assert result["message_id"]

    assert len(FakeSMTP.instances) == 1
    connection = FakeSMTP.instances[0]
    assert isinstance(connection, FakeSMTPSSL)
    assert connection.is_ssl is True
    assert connection.host == "smtp.example.test"
    assert connection.port == 465
    assert connection.timeout == email_service.SMTP_TIMEOUT_SECONDS
    assert connection.login_calls == [("mailer@example.test", SECRET)]
    assert connection.starttls_calls == []
    assert connection.quit_called is True

    message = connection.messages[0]
    assert message["To"] == "user@example.test"
    assert message["Subject"] == "测试主题"
    assert "noreply@example.test" in str(message["From"])
    assert "纯文本内容" in message.get_body(preferencelist=("plain",)).get_content()
    html_part = message.get_body(preferencelist=("html",))
    assert html_part is not None
    assert "HTML 内容" in html_part.get_content()


def test_send_email_starttls_uses_plain_smtp_without_login_when_no_username(svc: UserEmailService):
    svc.update_settings(
        {
            **BASE_SETTINGS,
            "username": "",
            "password": "",
            "use_ssl": False,
            "starttls": True,
            "smtp_port": 587,
        }
    )
    result = svc.send_email("user@example.test", "主题", "正文")
    assert result["ok"] is True

    assert len(FakeSMTP.instances) == 1
    connection = FakeSMTP.instances[0]
    assert isinstance(connection, FakeSMTPSSL) is False
    assert connection.port == 587
    assert len(connection.starttls_calls) == 1
    assert connection.starttls_calls[0] is not None
    assert connection.login_calls == []
    assert connection.quit_called is True


def test_send_email_when_disabled_or_not_configured_raises(svc: UserEmailService):
    # nothing configured yet and disabled
    with pytest.raises(EmailNotConfiguredError):
        svc.send_email("user@example.test", "主题", "正文")

    svc.update_settings({**BASE_SETTINGS, "enabled": False})
    with pytest.raises(EmailNotConfiguredError) as exc_info:
        svc.send_email("user@example.test", "主题", "正文")
    assert "未启用" in str(exc_info.value)
    assert FakeSMTP.instances == []


def test_send_email_wraps_smtp_failure_and_still_quits(svc: UserEmailService):
    _configure(svc)
    FakeSMTP.fail = True

    with pytest.raises(EmailSendError) as exc_info:
        svc.send_email("user@example.test", "主题", "正文")
    assert "邮件发送失败" in str(exc_info.value)
    assert FakeSMTP.instances[0].quit_called is True
    # The password must not leak through an error message.
    assert SECRET not in str(exc_info.value)


def test_send_email_wraps_connection_failure_without_leaking_password(svc, monkeypatch):
    _configure(svc)

    def boom(*args, **kwargs):
        raise OSError("connection refused")

    monkeypatch.setattr(email_service.smtplib, "SMTP_SSL", boom)
    with pytest.raises(EmailSendError) as exc_info:
        svc.send_email("user@example.test", "主题", "正文")
    assert "connection refused" in str(exc_info.value)
    assert SECRET not in str(exc_info.value)


def test_send_email_rejects_invalid_recipient_and_subject(svc: UserEmailService):
    _configure(svc)
    with pytest.raises(EmailError):
        svc.send_email("not-an-email", "主题", "正文")
    with pytest.raises(EmailError):
        svc.send_email("user@example.test", "", "正文")
    with pytest.raises(EmailError):
        svc.send_email("user@example.test", "a\nb", "正文")
    assert FakeSMTP.instances == []


# ---------------------------------------------------------------------------
# send_test and templates
# ---------------------------------------------------------------------------

def test_send_test_works_before_enabling(svc: UserEmailService):
    svc.update_settings({**BASE_SETTINGS, "enabled": False})
    result = svc.send_test("admin@example.test")

    assert result["ok"] is True
    assert result["to"] == "admin@example.test"
    assert "测试" in result["message"]
    connection = FakeSMTP.instances[0]
    message = connection.messages[0]
    assert "测试" in message["Subject"]
    assert "邮箱通知配置可用" in message.get_body(
        preferencelist=("plain",)
    ).get_content()

    # Empty "to" falls back to the configured From address.
    result = svc.send_test("")
    assert result["to"] == "noreply@example.test"


def test_send_test_requires_config(svc: UserEmailService):
    with pytest.raises(EmailNotConfiguredError):
        svc.send_test("admin@example.test")


def test_verification_code_template():
    subject, text, html = build_verification_code_email("123456")
    assert "123456" in subject
    assert "123456" in text
    assert "123456" in html
    with pytest.raises(EmailError):
        build_verification_code_email("")


def test_welcome_template_and_html_escaping():
    subject, text, html = build_welcome_email("小明", base_url="https://qm.example.test/user")
    assert "欢迎" in subject
    assert "小明" in text
    assert "https://qm.example.test/user" in text
    assert "小明" in html
    assert "https://qm.example.test/user" in html

    _, _, escaped = build_welcome_email("<script>alert(1)</script>")
    assert "<script>" not in escaped
    assert "&lt;script&gt;" in escaped


def test_order_paid_template():
    order = {
        "id": "QM20261224000000TEST0001",
        "amount_cents": 1234,
        "kind": "topup",
        "paid_at": "2026-12-24 10:00:00",
    }
    subject, text, html = build_order_paid_email("小明", order)
    assert "充值" in subject
    assert "QM20261224000000TEST0001" in text
    assert "¥12.34" in text
    assert "充值" in text
    assert "QM20261224000000TEST0001" in html
    assert "¥12.34" in html

    plan_subject, _, _ = build_order_paid_email("小明", {**order, "kind": "plan"})
    assert "套餐" in plan_subject

    _, _, escaped = build_order_paid_email("小明", {"id": "<b>id</b>", "kind": "topup"})
    assert "<b>id</b>" not in escaped
    assert "&lt;b&gt;id&lt;/b&gt;" in escaped


def test_subscription_started_template():
    plan = {"name": "月卡", "duration_days": 30, "included_cents": 500}
    subject, text, html = build_subscription_started_email("小明", plan)
    assert "月卡" in subject
    assert "月卡" in text
    assert "30 天" in text
    assert "¥5.00" in text
    assert "月卡" in html


# ---------------------------------------------------------------------------
# best-effort notification helpers
# ---------------------------------------------------------------------------

def test_notifications_are_skipped_when_disabled(svc: UserEmailService):
    svc.update_settings({**BASE_SETTINGS, "enabled": False})
    assert email_service.send_welcome("user@example.test", "小明", background=False) is False
    assert email_service.send_order_paid("user@example.test", "小明", {"id": "x"}, background=False) is False
    assert email_service.send_verification_code("user@example.test", "123456", background=False) is False
    assert FakeSMTP.instances == []


def test_notifications_send_templates_when_enabled(svc: UserEmailService):
    _configure(svc)

    assert email_service.send_welcome("user@example.test", "小明", background=False) is True
    assert email_service.send_verification_code("user@example.test", "654321", background=False) is True
    assert email_service.send_order_paid(
        "user@example.test",
        "小明",
        {"id": "ORDER-1", "amount_cents": 100, "kind": "topup"},
        background=False,
    ) is True
    assert email_service.send_subscription_started(
        "user@example.test", "小明", {"name": "月卡", "duration_days": 30}, background=False
    ) is True

    subjects = [conn.messages[0]["Subject"] for conn in FakeSMTP.instances]
    assert len(subjects) == 4
    assert any("欢迎" in s for s in subjects)
    assert any("654321" in s for s in subjects)
    assert any("订单" in s for s in subjects)
    assert any("月卡" in s for s in subjects)


def test_notifications_never_raise_on_delivery_failure(svc: UserEmailService, monkeypatch):
    _configure(svc)

    def boom(*args, **kwargs):
        raise RuntimeError("smtp blew up")

    monkeypatch.setattr(svc, "send_email", boom)
    # best-effort: the helper reports False but does not raise into the caller
    assert email_service.send_welcome("user@example.test", "小明", background=False) is False
    assert email_service.send_order_paid("user@example.test", "小明", {"id": "x"}, background=False) is False
    assert email_service.send_subscription_started("user@example.test", "小明", {"name": "x"}, background=False) is False
    assert email_service.send_verification_code("user@example.test", "123", background=False) is False


def test_notifications_reject_invalid_recipient(svc: UserEmailService):
    _configure(svc)
    assert email_service.send_welcome("not-an-email", "小明", background=False) is False
    assert FakeSMTP.instances == []


def test_notification_defaults_to_a_background_thread(svc: UserEmailService, monkeypatch):
    _configure(svc)
    called = threading.Event()
    seen = {}

    def fake_send(to, subject, text, html=None):
        seen["to"] = to
        called.set()
        return {"ok": True}

    monkeypatch.setattr(svc, "send_email", fake_send)
    assert email_service.send_welcome("user@example.test", "小明") is True
    assert called.wait(timeout=5), "background e-mail thread did not run"
    assert seen["to"] == "user@example.test"


# ---------------------------------------------------------------------------
# admin API
# ---------------------------------------------------------------------------

@pytest.fixture()
def client(svc: UserEmailService):
    app = FastAPI()
    app.include_router(email_admin.create_router())
    return TestClient(app)


def test_admin_email_api_requires_admin(client: TestClient):
    assert client.get("/api/admin/email-settings").status_code == 401
    assert client.put("/api/admin/email-settings", json={"enabled": True}).status_code == 401
    assert client.post("/api/admin/email-settings/test", json={"to": "a@b.test"}).status_code == 401


def test_admin_email_api_mask_and_empty_password_keep(client: TestClient, svc: UserEmailService):
    before = client.get("/api/admin/email-settings", headers=AUTH)
    assert before.status_code == 200
    assert before.json()["has_password"] is False
    assert "password" not in before.json()

    saved = client.put(
        "/api/admin/email-settings",
        json={
            "enabled": True,
            "smtp_host": "smtp.example.test",
            "smtp_port": 465,
            "use_ssl": True,
            "username": "mailer@example.test",
            "password": SECRET,
            "from_email": "noreply@example.test",
            "from_name": "倾梦GPT",
            "base_url": "https://qm.example.test/user",
        },
        headers=AUTH,
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["has_password"] is True
    assert "password" not in body
    assert SECRET not in saved.text
    assert body["ready"] is True
    assert body["configured"] is True
    assert svc.internal_settings()["password"] == SECRET

    # Echo computed fields back (extra="allow") and send a blank password.
    after = client.put(
        "/api/admin/email-settings",
        json={"password": "", "from_name": "新名字", "has_password": True, "configured": True},
        headers=AUTH,
    )
    assert after.status_code == 200, after.text
    assert after.json()["has_password"] is True
    assert after.json()["from_name"] == "新名字"
    assert svc.internal_settings()["password"] == SECRET

    fetched = client.get("/api/admin/email-settings", headers=AUTH)
    assert fetched.status_code == 200
    assert fetched.json()["has_password"] is True
    assert SECRET not in fetched.text
    assert "password" not in fetched.json()


def _error_message(response) -> str:
    """The bare test app keeps FastAPI's {"detail": {...}} wrapper; the full
    app's exception handler flattens it to {"error": ...}.  Accept either."""
    payload = response.json()
    if isinstance(payload.get("error"), str):
        return payload["error"]
    detail = payload.get("detail")
    if isinstance(detail, dict):
        return str(detail.get("error") or "")
    return str(detail or "")


def test_admin_email_api_validation_error_is_400(client: TestClient):
    response = client.put(
        "/api/admin/email-settings", json={"enabled": True}, headers=AUTH
    )
    assert response.status_code == 400
    assert "SMTP 服务器" in _error_message(response)


def test_admin_email_test_endpoint(client: TestClient, svc: UserEmailService):
    # Configure SMTP but keep notifications disabled: a test send is still OK.
    svc.update_settings({**BASE_SETTINGS, "enabled": False})
    ok = client.post(
        "/api/admin/email-settings/test",
        json={"to": "admin@example.test"},
        headers=AUTH,
    )
    assert ok.status_code == 200, ok.text
    payload = ok.json()
    assert payload["ok"] is True
    assert payload["to"] == "admin@example.test"
    assert "测试" in payload["message"]
    assert "测试" in FakeSMTP.instances[0].messages[0]["Subject"]

    # No JSON body -> fall back to the configured From address.
    empty = client.post("/api/admin/email-settings/test", headers=AUTH)
    assert empty.status_code == 200
    assert empty.json()["to"] == "noreply@example.test"

    bad = client.post(
        "/api/admin/email-settings/test",
        json={"to": "not-an-email"},
        headers=AUTH,
    )
    assert bad.status_code == 400

    FakeSMTP.fail = True
    failed = client.post(
        "/api/admin/email-settings/test",
        json={"to": "admin@example.test"},
        headers=AUTH,
    )
    assert failed.status_code == 400
    assert "邮件发送失败" in _error_message(failed)
