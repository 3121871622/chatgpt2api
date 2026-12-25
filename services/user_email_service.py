"""User-facing e-mail notifications backed by admin-managed SMTP settings.

Settings live in ``data/email_settings.json`` and are written atomically with
mode 0600.  The SMTP password is write-only: public views expose only
``has_password`` and a blank (or masked) password in an update means "keep the
old value".

``send_email`` is the low-level delivery call and raises :class:`EmailError`.
The notification helpers (``send_welcome`` and friends) are best-effort: they
never raise into a request path, they skip when e-mail is disabled or not
configured, and by default they deliver on a daemon thread so a slow SMTP
server can never block registration or payment callbacks.
"""
from __future__ import annotations

import html as _html
import json
import os
import re
import smtplib
import ssl
import threading
from collections.abc import Mapping
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from services.application_database import DEFAULT_DATA_DIR
from utils.log import logger
from utils.timezone import beijing_now_str

EMAIL_SETTINGS_FILENAME = "email_settings.json"
SITE_NAME = "倾梦GPT"
DEFAULT_FROM_NAME = SITE_NAME
DEFAULT_SMTP_PORT = 465
SMTP_TIMEOUT_SECONDS = 15

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PASSWORD_MASKS = frozenset({"", "***", "••••••", "********"})
_MAX_SUBJECT_LENGTH = 200
_MAX_BASE_URL_LENGTH = 500
_MAX_EMAIL_LENGTH = 320
_MAX_NAME_LENGTH = 80

_FIELDS = (
    "enabled",
    "smtp_host",
    "smtp_port",
    "use_ssl",
    "starttls",
    "username",
    "password",
    "from_email",
    "from_name",
    "base_url",
    "updated_at",
)

_FIELD_LABELS = {
    "smtp_host": "SMTP 服务器",
    "from_email": "发件人邮箱",
    "password": "SMTP 密码",
}

# Accepted aliases so a slightly different admin form (or an older draft) can
# still save the obvious fields.  Unknown keys are ignored.
_ALIASES = {
    "host": "smtp_host",
    "port": "smtp_port",
    "ssl": "use_ssl",
    "tls": "starttls",
    "smtp_user": "username",
    "smtp_username": "username",
    "smtp_password": "password",
    "sender": "from_email",
    "sender_email": "from_email",
    "sender_name": "from_name",
    "site_url": "base_url",
    "portal_url": "base_url",
}


class EmailError(ValueError):
    """Settings or delivery error; the message is safe to show to an admin."""


class EmailNotConfiguredError(EmailError):
    """SMTP is not configured (or e-mail notifications are switched off)."""


class EmailSendError(EmailError):
    """The SMTP server could not be reached or rejected the message."""


# ---------------------------------------------------------------------------
# generic helpers
# ---------------------------------------------------------------------------

def _clean(value: object) -> str:
    return str(value if value is not None else "").strip()


def _as_bool(value: object, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"1", "true", "yes", "on"}:
            return True
        if lowered in {"0", "false", "no", "off"}:
            return False
        return default
    if isinstance(value, (int, float)):
        return bool(value)
    return default


def _has_newline(value: str) -> bool:
    return "\r" in value or "\n" in value


def _normalise_host(value: object) -> str:
    host = _clean(value)
    if not host:
        return ""
    if len(host) > 253 or any(ord(ch) < 32 or ch.isspace() for ch in host):
        raise EmailError("SMTP 服务器地址无效")
    if "://" in host or "/" in host:
        raise EmailError("SMTP 服务器只填写主机名，不要包含协议或路径")
    return host


def _normalise_port(value: object) -> int:
    if isinstance(value, bool):
        raise EmailError("SMTP 端口必须是 1-65535 的整数")
    try:
        port = int(str(value).strip()) if not isinstance(value, int) else value
    except (TypeError, ValueError) as exc:
        raise EmailError("SMTP 端口必须是 1-65535 的整数") from exc
    if port < 1 or port > 65535:
        raise EmailError("SMTP 端口必须是 1-65535 的整数")
    return port


def _normalise_email(value: object, label: str = "邮箱地址") -> str:
    email = _clean(value)
    if not email:
        return ""
    if (
        len(email) > _MAX_EMAIL_LENGTH
        or _has_newline(email)
        or not _EMAIL_RE.fullmatch(email)
    ):
        raise EmailError(f"{label}格式无效")
    return email


def _normalise_username(value: object) -> str:
    username = _clean(value)
    if len(username) > _MAX_EMAIL_LENGTH or _has_newline(username):
        raise EmailError("SMTP 用户名无效")
    return username


def _normalise_password(value: object) -> str:
    # Passwords may legitimately contain leading/trailing spaces; keep them
    # verbatim.  Only the "unchanged" sentinel comparison trims the input.
    if value is None:
        return ""
    return str(value)[:1000]


def _normalise_from_name(value: object) -> str:
    name = _clean(value)
    if _has_newline(name) or len(name) > _MAX_NAME_LENGTH:
        raise EmailError("发件人名称无效（不能包含换行，最多 80 个字符）")
    return name


def _normalise_base_url(value: object) -> str:
    url = _clean(value)
    if not url:
        return ""
    parsed = urlsplit(url)
    if (
        len(url) > _MAX_BASE_URL_LENGTH
        or any(ch.isspace() for ch in url)
        or parsed.scheme.lower() not in {"http", "https"}
        or not parsed.netloc
    ):
        raise EmailError("用户中心地址必须是 http(s) 开头的完整 URL")
    return url.rstrip("/")


def _default_state() -> dict[str, Any]:
    return {
        "enabled": False,
        "smtp_host": "",
        "smtp_port": DEFAULT_SMTP_PORT,
        "use_ssl": True,
        "starttls": False,
        "username": "",
        "password": "",
        "from_email": "",
        "from_name": DEFAULT_FROM_NAME,
        "base_url": "",
        "updated_at": "",
    }


def _merge_field(state: dict[str, Any], field: str, value: object) -> None:
    if field == "enabled":
        state["enabled"] = _as_bool(value, state["enabled"])
    elif field == "smtp_host":
        state["smtp_host"] = _normalise_host(value)
    elif field == "smtp_port":
        state["smtp_port"] = _normalise_port(value)
    elif field == "use_ssl":
        state["use_ssl"] = _as_bool(value, state["use_ssl"])
    elif field == "starttls":
        state["starttls"] = _as_bool(value, state["starttls"])
    elif field == "username":
        state["username"] = _normalise_username(value)
    elif field == "password":
        state["password"] = _normalise_password(value)
    elif field == "from_email":
        state["from_email"] = _normalise_email(value, "发件人邮箱")
    elif field == "from_name":
        state["from_name"] = _normalise_from_name(value)
    elif field == "base_url":
        state["base_url"] = _normalise_base_url(value)
    elif field == "updated_at":
        state["updated_at"] = _clean(value)[:64]


def _missing_fields(state: Mapping[str, Any]) -> list[str]:
    missing: list[str] = []
    if not state.get("smtp_host"):
        missing.append("smtp_host")
    if not state.get("from_email"):
        missing.append("from_email")
    # A username without a password cannot authenticate.  An empty username
    # is allowed for an unauthenticated SMTP relay on localhost/LAN.
    if state.get("username") and not state.get("password"):
        missing.append("password")
    return missing


def _missing_message(missing: list[str]) -> str:
    labels = "、".join(_FIELD_LABELS.get(field, field) for field in missing)
    return f"邮件通知尚未配置：缺少 {labels}"


# ---------------------------------------------------------------------------
# message templates (pure functions; safe to unit-test directly)
# ---------------------------------------------------------------------------

def _safe_text(value: object, default: str = "") -> str:
    text = _clean(value)
    if not text:
        return default
    return " ".join(text.replace("\r", " ").replace("\n", " ").split())


def _greeting_name(name: object) -> str:
    return _safe_text(name) or "用户"


def _format_cents(value: object) -> str:
    try:
        cents = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return ""
    return f"¥{cents / 100:.2f}"


def _field(obj: object, key: str, default: object = "") -> object:
    try:
        if isinstance(obj, Mapping):
            return obj.get(key, default)
        return getattr(obj, key, default)
    except Exception:  # noqa: BLE001 - template must never fail on a shape change
        return default


def _html_layout(title: str, body_html: str) -> str:
    return (
        '<div style="margin:0;padding:24px;background:#f3f4f6;">'
        '<div style="max-width:560px;margin:0 auto;padding:32px;background:#ffffff;'
        "border-radius:12px;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',"
        'Roboto,Helvetica,Arial,sans-serif;font-size:14px;line-height:1.75;color:#1f2937;">'
        f'<h2 style="margin:0 0 16px;font-size:18px;line-height:1.4;color:#111827;">{_html.escape(title)}</h2>'
        f"{body_html}"
        '<hr style="border:0;border-top:1px solid #e5e7eb;margin:24px 0 12px;">'
        f'<p style="margin:0;color:#9ca3af;font-size:12px;">此邮件由 {_html.escape(SITE_NAME)} 系统自动发送，请勿直接回复。</p>'
        "</div></div>"
    )


def _link_block(base_url: object) -> tuple[str, str]:
    """Return (plain-text line, html line) for the configured portal link."""
    url = _clean(base_url)
    if not url:
        return "", ""
    safe = _html.escape(url, quote=True)
    return f"\n访问用户中心：{url}\n", (
        f'<p style="margin:16px 0 0;"><a href="{safe}" style="color:#2563eb;">访问用户中心</a></p>'
    )


def build_test_email() -> tuple[str, str, str]:
    subject = f"【{SITE_NAME}】SMTP 测试邮件"
    text = (
        "这是一封来自倾梦GPT 的测试邮件。\n\n"
        "收到此邮件说明邮箱通知配置可用。\n"
        f"发送时间：{beijing_now_str()}\n"
    )
    body = (
        "<p>这是一封来自倾梦GPT 的测试邮件。</p>"
        "<p>收到此邮件说明邮箱通知配置可用。</p>"
        f'<p style="color:#6b7280;">发送时间：{_html.escape(beijing_now_str())}</p>'
    )
    return subject, text, _html_layout("SMTP 测试邮件", body)


def build_verification_code_email(
    code: object, *, purpose: str = "register"
) -> tuple[str, str, str]:
    code_text = _clean(code)
    if not code_text:
        raise EmailError("验证码不能为空")
    if len(code_text) > 128:
        code_text = code_text[:128]
    if purpose == "password_reset":
        subject = f"【{SITE_NAME}】重置密码验证码：{code_text}"
        text = (
            "您好：\n\n"
            f"您正在重置登录密码，验证码是：{code_text}\n\n"
            "请在找回密码页面填写该验证码并设置新密码。验证码 10 分钟内有效；请勿转发给他人，如非本人操作请忽略此邮件。\n"
        )
        body = (
            "<p>您好：</p>"
            "<p>您正在重置登录密码，验证码是：</p>"
            '<p style="margin:16px 0;font-size:28px;font-weight:700;letter-spacing:6px;color:#111827;">'
            f"{_html.escape(code_text)}</p>"
            '<p style="color:#6b7280;">请在找回密码页面填写该验证码并设置新密码。验证码 10 分钟内有效；请勿转发给他人，如非本人操作请忽略此邮件。</p>'
        )
        return subject, text, _html_layout("重置登录密码", body)
    subject = f"【{SITE_NAME}】邮箱验证码：{code_text}"
    text = (
        "您好：\n\n"
        f"您的邮箱验证码是：{code_text}\n\n"
        "请在页面中填写该验证码以完成验证。请勿将验证码转发给他人；如非本人操作，请忽略此邮件。\n"
    )
    body = (
        "<p>您好：</p>"
        "<p>您的邮箱验证码是：</p>"
        '<p style="margin:16px 0;font-size:28px;font-weight:700;letter-spacing:6px;color:#111827;">'
        f"{_html.escape(code_text)}</p>"
        '<p style="color:#6b7280;">请在页面中填写该验证码以完成验证。请勿将验证码转发给他人；如非本人操作，请忽略此邮件。</p>'
    )
    return subject, text, _html_layout("邮箱验证码", body)


def build_welcome_email(name: object = "", *, base_url: object = "") -> tuple[str, str, str]:
    display = _greeting_name(name)
    link_text, link_html = _link_block(base_url)
    subject = f"【{SITE_NAME}】欢迎加入 {SITE_NAME}"
    text = (
        f"{display}，您好：\n\n"
        f"欢迎使用 {SITE_NAME}，您的账号已注册成功。\n"
        "现在可以在用户中心登录、充值并创建 API 密钥。\n"
        f"{link_text}"
        "\n如非本人注册，请忽略此邮件。\n"
    )
    body = (
        f"<p>{_html.escape(display)}，您好：</p>"
        f"<p>欢迎使用 {_html.escape(SITE_NAME)}，您的账号已注册成功。</p>"
        "<p>现在可以在用户中心登录、充值并创建 API 密钥。</p>"
        f"{link_html}"
        '<p style="color:#6b7280;">如非本人注册，请忽略此邮件。</p>'
    )
    return subject, text, _html_layout("欢迎加入", body)


def build_order_paid_email(
    name: object = "",
    order: object = None,
    *,
    base_url: object = "",
) -> tuple[str, str, str]:
    display = _greeting_name(name)
    order_id = _safe_text(_field(order, "id", ""))
    amount = _format_cents(_field(order, "amount_cents", ""))
    kind_raw = _safe_text(_field(order, "kind", ""))
    kind_label = {"topup": "充值", "plan": "套餐"}.get(kind_raw, kind_raw or "充值")
    paid_at = _safe_text(_field(order, "paid_at", ""))
    link_text, link_html = _link_block(base_url)
    subject = f"【{SITE_NAME}】{kind_label}订单支付成功"
    lines = [
        f"{display}，您好：",
        "",
        f"您的{kind_label}订单已支付成功。",
        f"订单号：{order_id or '-'}",
    ]
    if amount:
        lines.append(f"订单金额：{amount}")
    lines.append(f"订单类型：{kind_label}")
    if paid_at:
        lines.append(f"支付时间：{paid_at}")
    lines.append(link_text.rstrip("\n"))
    text = "\n".join(lines) + "\n\n如未进行此项操作，请及时联系管理员。\n"

    body_parts = [
        f"<p>{_html.escape(display)}，您好：</p>",
        f"<p>您的{_html.escape(kind_label)}订单已支付成功。</p>",
        "<table style=\"border-collapse:collapse;font-size:14px;\">",
        f'<tr><td style="padding:4px 12px 4px 0;color:#6b7280;">订单号</td><td>{_html.escape(order_id or "-")}</td></tr>',
    ]
    if amount:
        body_parts.append(
            f'<tr><td style="padding:4px 12px 4px 0;color:#6b7280;">订单金额</td><td>{_html.escape(amount)}</td></tr>'
        )
    body_parts.append(
        f'<tr><td style="padding:4px 12px 4px 0;color:#6b7280;">订单类型</td><td>{_html.escape(kind_label)}</td></tr>'
    )
    if paid_at:
        body_parts.append(
            f'<tr><td style="padding:4px 12px 4px 0;color:#6b7280;">支付时间</td><td>{_html.escape(paid_at)}</td></tr>'
        )
    body_parts.append("</table>")
    body_parts.append(link_html)
    body_parts.append('<p style="color:#6b7280;">如未进行此项操作，请及时联系管理员。</p>')
    return subject, text, _html_layout(f"{kind_label}订单支付成功", "".join(body_parts))


def build_subscription_started_email(
    name: object = "",
    plan: object = None,
    *,
    base_url: object = "",
) -> tuple[str, str, str]:
    display = _greeting_name(name)
    plan_name = _safe_text(
        _field(plan, "name", "") or _field(plan, "plan_name", "") or _field(plan, "title", "")
    ) or "套餐"
    duration = _safe_text(_field(plan, "duration_days", ""))
    included = _format_cents(_field(plan, "included_cents", ""))
    link_text, link_html = _link_block(base_url)
    subject = f"【{SITE_NAME}】套餐已开通：{plan_name}"
    details: list[str] = []
    if duration:
        details.append(f"有效期：{duration} 天")
    if included:
        details.append(f"赠送额度：{included}")
    text = (
        f"{display}，您好：\n\n"
        f"您已成功开通套餐「{plan_name}」。\n"
        + ("\n".join(details) + "\n" if details else "")
        + link_text
        + "\n感谢您的支持，祝使用愉快。\n"
    )
    body = (
        f"<p>{_html.escape(display)}，您好：</p>"
        f"<p>您已成功开通套餐「{_html.escape(plan_name)}」。</p>"
    )
    if details:
        body += "<ul>" + "".join(f"<li>{_html.escape(line)}</li>" for line in details) + "</ul>"
    body += link_html
    body += "<p>感谢您的支持，祝使用愉快。</p>"
    return subject, text, _html_layout("套餐已开通", body)


# ---------------------------------------------------------------------------
# service
# ---------------------------------------------------------------------------

class UserEmailService:
    """File-backed SMTP settings plus the smtplib delivery path."""

    def __init__(self, data_dir: Path | str | None = None) -> None:
        self._data_dir = Path(data_dir) if data_dir is not None else Path(DEFAULT_DATA_DIR)
        self.settings_path = self._data_dir / EMAIL_SETTINGS_FILENAME
        self._lock = threading.RLock()

    # ------------------------------------------------------------------ state
    def _load_state(self) -> dict[str, Any]:
        state = _default_state()
        try:
            raw = json.loads(self.settings_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return state
        if isinstance(raw, Mapping):
            for field in _FIELDS:
                if field not in raw or raw[field] is None:
                    continue
                try:
                    _merge_field(state, field, raw[field])
                except EmailError:
                    # A hand-edited/corrupt field falls back to its default
                    # instead of taking the admin API down.
                    logger.warning(
                        {"event": "email_settings_field_invalid", "field": field}
                    )
            if state["use_ssl"] and state["starttls"]:
                state["starttls"] = False
        return state

    def internal_settings(self) -> dict[str, Any]:
        """Effective settings including the password; never return to a client."""
        return self._load_state()

    def _public_view(self, state: Mapping[str, Any]) -> dict[str, Any]:
        missing = _missing_fields(state)
        configured = not missing
        return {
            "enabled": bool(state.get("enabled")),
            "smtp_host": str(state.get("smtp_host") or ""),
            "smtp_port": int(state.get("smtp_port") or DEFAULT_SMTP_PORT),
            "use_ssl": bool(state.get("use_ssl")),
            "starttls": bool(state.get("starttls")),
            "username": str(state.get("username") or ""),
            "from_email": str(state.get("from_email") or ""),
            "from_name": str(state.get("from_name") or ""),
            "base_url": str(state.get("base_url") or ""),
            "has_password": bool(state.get("password")),
            "configured": configured,
            "ready": bool(state.get("enabled")) and configured,
            "missing": missing,
            "updated_at": str(state.get("updated_at") or ""),
        }

    def get_settings(self, masked: bool = True) -> dict[str, Any]:
        state = self._load_state()
        if not masked:
            return dict(state)
        return self._public_view(state)

    def is_enabled(self) -> bool:
        state = self._load_state()
        return bool(state.get("enabled")) and not _missing_fields(state)

    # --------------------------------------------------------------- settings
    def update_settings(self, patch: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(patch, Mapping):
            raise EmailError("设置必须是 JSON 对象")
        with self._lock:
            state = self._load_state()
            data: dict[str, Any] = dict(patch)
            for source, target in _ALIASES.items():
                if source in data and target not in data:
                    data[target] = data[source]

            ssl_explicit = "use_ssl" in data and data["use_ssl"] is not None
            tls_explicit = "starttls" in data and data["starttls"] is not None
            if ssl_explicit:
                state["use_ssl"] = _as_bool(data["use_ssl"], state["use_ssl"])
            if tls_explicit:
                state["starttls"] = _as_bool(data["starttls"], state["starttls"])

            # An admin form may send just one of the two switches.  Treat a
            # lone "use TLS" choice as an exclusive mode selection instead of
            # forcing them to uncheck the other one.
            if ssl_explicit and not tls_explicit and state["use_ssl"]:
                state["starttls"] = False
            if tls_explicit and not ssl_explicit and state["starttls"]:
                state["use_ssl"] = False
            if state["use_ssl"] and state["starttls"]:
                raise EmailError("use_ssl 与 starttls 只能二选一")

            for field in ("enabled", "smtp_host", "smtp_port", "username", "from_email", "from_name", "base_url"):
                if field in data and data[field] is not None:
                    _merge_field(state, field, data[field])

            if data.get("clear_password") is True:
                state["password"] = ""
            if "password" in data and data["password"] is not None:
                raw_password = str(data["password"]).strip()
                # The masked placeholder (or an empty field) means "unchanged".
                if raw_password not in _PASSWORD_MASKS:
                    state["password"] = _normalise_password(data["password"])

            if state["enabled"]:
                missing = _missing_fields(state)
                if missing:
                    labels = "、".join(_FIELD_LABELS.get(field, field) for field in missing)
                    raise EmailError(f"启用邮件通知前请补全：{labels}")

            state["updated_at"] = beijing_now_str()
            payload = {field: state[field] for field in _FIELDS}
            self._write_state(payload)
            return self._public_view(state)

    def _write_state(self, payload: Mapping[str, Any]) -> None:
        self.settings_path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.settings_path.with_name(self.settings_path.name + ".tmp")
        try:
            with open(temp, "w", encoding="utf-8") as handle:
                json.dump(dict(payload), handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            try:
                os.chmod(temp, 0o600)
            except OSError:
                pass
            os.replace(temp, self.settings_path)
        finally:
            try:
                temp.unlink()
            except OSError:
                pass

    # ---------------------------------------------------------------- sending
    def _connect(self, settings: Mapping[str, Any]):
        host = str(settings.get("smtp_host") or "")
        port = int(settings.get("smtp_port") or DEFAULT_SMTP_PORT)
        if settings.get("use_ssl"):
            return smtplib.SMTP_SSL(
                host,
                port,
                timeout=SMTP_TIMEOUT_SECONDS,
                context=ssl.create_default_context(),
            )
        connection = smtplib.SMTP(host, port, timeout=SMTP_TIMEOUT_SECONDS)
        if settings.get("starttls"):
            connection.starttls(context=ssl.create_default_context())
        return connection

    @staticmethod
    def _build_message(
        settings: Mapping[str, Any], to: str, subject: str, text: str, html: str | None
    ) -> EmailMessage:
        from_email = str(settings.get("from_email") or "")
        from_name = str(settings.get("from_name") or "") or from_email
        message = EmailMessage()
        message["From"] = formataddr((from_name, from_email))
        message["To"] = to
        message["Subject"] = subject
        domain = from_email.rsplit("@", 1)[-1] if "@" in from_email else None
        message["Message-ID"] = make_msgid(domain=domain)
        message.set_content(text or "")
        if html:
            message.add_alternative(html, subtype="html")
        return message

    def _deliver(
        self, settings: Mapping[str, Any], to: str, subject: str, text: str, html: str | None
    ) -> dict[str, Any]:
        message = self._build_message(settings, to, subject, text, html)
        connection = None
        try:
            connection = self._connect(settings)
            if settings.get("username"):
                connection.login(
                    str(settings.get("username") or ""),
                    str(settings.get("password") or ""),
                )
            refused = connection.send_message(message)
            if refused:
                raise EmailSendError(f"邮件服务器拒绝收件人：{to}")
            return {
                "ok": True,
                "to": to,
                "subject": subject,
                "message_id": str(message["Message-ID"]),
            }
        except EmailError:
            raise
        except Exception as exc:  # noqa: BLE001 - wrap smtplib/socket/TLS errors
            detail = _clean(exc) or exc.__class__.__name__
            logger.warning(
                {
                    "event": "email_send_error",
                    "to": _mask_email(to),
                    "error": detail[:200],
                }
            )
            raise EmailSendError(f"邮件发送失败：{detail[:200]}") from exc
        finally:
            if connection is not None:
                try:
                    connection.quit()
                except Exception:  # noqa: BLE001 - best-effort cleanup
                    pass

    def send_email(
        self, to: object, subject: object, text: object, html: object = None
    ) -> dict[str, Any]:
        """Send one plain/HTML e-mail; raises :class:`EmailError` on failure.

        The master switch is honoured: when ``enabled`` is false this raises
        ``EmailNotConfiguredError``.  ``send_test`` is the admin-only escape
        hatch that can test SMTP before switching notifications on.
        """
        settings = self._load_state()
        if not settings.get("enabled"):
            raise EmailNotConfiguredError("邮件通知未启用")
        missing = _missing_fields(settings)
        if missing:
            raise EmailNotConfiguredError(_missing_message(missing))

        target = _normalise_email(to, "收件人邮箱")
        if not target:
            raise EmailError("收件人邮箱不能为空")
        subject_text = _clean(subject)
        if not subject_text:
            raise EmailError("邮件主题不能为空")
        if _has_newline(subject_text):
            raise EmailError("邮件主题不能包含换行")
        if len(subject_text) > _MAX_SUBJECT_LENGTH:
            subject_text = subject_text[:_MAX_SUBJECT_LENGTH]
        html_text = None if html is None else str(html)
        text_text = "" if text is None else str(text)
        return self._deliver(settings, target, subject_text, text_text, html_text)

    def send_test(self, to: object = "") -> dict[str, Any]:
        """Send a test mail using the saved SMTP config.

        Works while ``enabled`` is false as long as the connection fields are
        complete, so an admin can verify SMTP first and switch it on after.
        """
        settings = self._load_state()
        missing = _missing_fields(settings)
        if missing:
            raise EmailNotConfiguredError(_missing_message(missing))
        target = _normalise_email(to, "收件人邮箱") or str(settings.get("from_email") or "")
        if not target:
            raise EmailError("收件人邮箱不能为空")
        subject, text, html = build_test_email()
        result = self._deliver(settings, target, subject, text, html)
        result["message"] = "测试邮件已发送，请检查收件箱（含垃圾邮件）"
        return result


# ---------------------------------------------------------------------------
# module-level singleton and public helpers
# ---------------------------------------------------------------------------

user_email_service = UserEmailService()


def get_settings(masked: bool = True) -> dict[str, Any]:
    return user_email_service.get_settings(masked=masked)


def update_settings(patch: Mapping[str, Any]) -> dict[str, Any]:
    return user_email_service.update_settings(patch)


def is_enabled() -> bool:
    return user_email_service.is_enabled()


def send_email(
    to: object, subject: object, text: object, html: object = None
) -> dict[str, Any]:
    return user_email_service.send_email(to, subject, text, html)


def send_test(to: object = "") -> dict[str, Any]:
    return user_email_service.send_test(to)


def _mask_email(value: object) -> str:
    text = _clean(value)
    if "@" not in text:
        return ""
    local, _, domain = text.partition("@")
    return (local[:2] + "***@" + domain) if local else "***@" + domain


def _notify(
    kind: str,
    to: object,
    subject: str,
    text: str,
    html: str | None = None,
    *,
    background: bool,
) -> bool:
    """Best-effort delivery used by notifications; never raises.

    Returns True when the message was handed to SMTP (or to the background
    thread).  Disabled/unconfigured mail is a silent False plus a log line.
    """
    try:
        settings = user_email_service.get_settings(masked=False)
        if not settings.get("enabled"):
            logger.debug({"event": "user_email_skipped", "kind": kind, "reason": "disabled"})
            return False
        try:
            from services.user_notification_service import is_event_enabled

            if not is_event_enabled(kind):
                logger.debug(
                    {"event": "user_email_skipped", "kind": kind, "reason": "event_disabled"}
                )
                return False
        except Exception:
            # A damaged optional switches file must never block urgent mail.
            pass
        if _missing_fields(settings):
            logger.debug({"event": "user_email_skipped", "kind": kind, "reason": "not_configured"})
            return False
        target = _normalise_email(to, "收件人邮箱")
        if not target:
            logger.warning({"event": "user_email_skipped", "kind": kind, "reason": "invalid_recipient"})
            return False

        def _deliver() -> bool:
            try:
                user_email_service.send_email(target, subject, text, html)
                logger.info(
                    {"event": "user_email_sent", "kind": kind, "to": _mask_email(target)}
                )
                return True
            except Exception as exc:  # noqa: BLE001 - never break the caller
                logger.warning(
                    {
                        "event": "user_email_send_failed",
                        "kind": kind,
                        "to": _mask_email(target),
                        "error": _clean(exc)[:200],
                    }
                )
                return False

        if not background:
            return _deliver()
        try:
            thread = threading.Thread(
                target=_deliver,
                name=f"user-email-{kind or 'notify'}",
                daemon=True,
            )
            thread.start()
            return True
        except Exception as exc:  # noqa: BLE001 - thread start failed
            logger.warning(
                {"event": "user_email_thread_failed", "kind": kind, "error": _clean(exc)[:200]}
            )
            return False
    except Exception as exc:  # noqa: BLE001 - e.g. settings file or parse race
        logger.warning(
            {"event": "user_email_notify_failed", "kind": kind, "error": _clean(exc)[:200]}
        )
        return False


def _build_base_url() -> str:
    return str(user_email_service.get_settings(masked=False).get("base_url") or "")


def send_verification_code(
    email: object, code: object, *, background: bool = True, purpose: str = "register"
) -> bool:
    """E-mail a sign-up / e-mail-verification code.  Never raises."""
    try:
        subject, text, html = build_verification_code_email(code, purpose=purpose)
        return _notify("verification_code", email, subject, text, html, background=background)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            {"event": "user_email_notify_failed", "kind": "verification_code", "error": _clean(exc)[:200]}
        )
        return False


def send_welcome(email: object, name: object = "", *, background: bool = True) -> bool:
    """Welcome message after a successful portal registration.  Never raises."""
    try:
        subject, text, html = build_welcome_email(name, base_url=_build_base_url())
        return _notify("welcome", email, subject, text, html, background=background)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            {"event": "user_email_notify_failed", "kind": "welcome", "error": _clean(exc)[:200]}
        )
        return False


def send_order_paid(
    email: object, name: object = "", order: object = None, *, background: bool = True
) -> bool:
    """Receipt after a recharge order is marked paid.  Never raises."""
    try:
        subject, text, html = build_order_paid_email(name, order, base_url=_build_base_url())
        return _notify("order_paid", email, subject, text, html, background=background)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            {"event": "user_email_notify_failed", "kind": "order_paid", "error": _clean(exc)[:200]}
        )
        return False


def send_subscription_started(
    email: object, name: object = "", plan: object = None, *, background: bool = True
) -> bool:
    """Notice after a plan subscription becomes active.  Never raises."""
    try:
        subject, text, html = build_subscription_started_email(
            name, plan, base_url=_build_base_url()
        )
        return _notify("subscription_started", email, subject, text, html, background=background)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            {"event": "user_email_notify_failed", "kind": "subscription_started", "error": _clean(exc)[:200]}
        )
        return False


__all__ = [
    "EMAIL_SETTINGS_FILENAME",
    "SITE_NAME",
    "DEFAULT_FROM_NAME",
    "DEFAULT_SMTP_PORT",
    "SMTP_TIMEOUT_SECONDS",
    "EmailError",
    "EmailNotConfiguredError",
    "EmailSendError",
    "UserEmailService",
    "user_email_service",
    "get_settings",
    "update_settings",
    "is_enabled",
    "send_email",
    "send_test",
    "send_verification_code",
    "send_welcome",
    "send_order_paid",
    "send_subscription_started",
    "build_test_email",
    "build_verification_code_email",
    "build_welcome_email",
    "build_order_paid_email",
    "build_subscription_started_email",
]
