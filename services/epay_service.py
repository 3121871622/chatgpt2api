"""Epay (易支付 v1) settings, checkout links and notify verification.

The module never performs a network request.  A checkout URL is built locally
from the admin-managed settings; the browser carries it to the gateway, and the
gateway later POSTs/GETs a signed notification back to our public notify
route.  Only a signature-verified, amount-matched notification for a known
order can reach ``user_billing_service.mark_recharge_order_paid``.

The settings file  ``data/epay_settings.json`` is written atomically with
mode 0600.  ``merchant_key`` is a server-side secret: public views only expose
``has_key``/a mask, and it is never logged.  Environment variables override
the file for deployments that inject secrets from the platform.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import threading
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from services.application_database import (
    DEFAULT_DATA_DIR,
    initialize_application_database,
    resolve_database_url,
)
from services.storage.user_center_models import (
    UserPaymentEventModel,
    UserRechargeOrderModel,
)
from utils.log import logger
from utils.timezone import beijing_now_str

EPAY_SETTINGS_FILENAME = "epay_settings.json"
EVENT_PROVIDER = "epay"
MASK = "***"
MODE_VALUES = ("disabled", "manual", "epay")
DEFAULT_GATEWAY_URL = "https://pay.qmg2s.com"
DEFAULT_CHANNELS = ("alipay", "wxpay")
DEFAULT_CHANNEL = "alipay"
DEFAULT_AMOUNT_OPTIONS_CENTS = [1000, 2000, 5000, 10000, 20000, 50000]

_CHANNEL_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,23}$")
_ORDER_NO_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
_MONEY_RE = re.compile(r"^(?:0|[1-9][0-9]{0,8})(?:\.[0-9]{1,2})?$")
_SIGN_EXCLUDED = frozenset({"sign", "sign_type"})
_MAX_AMOUNT_CENTS = 100_000_000

_FIELD_LABELS = {
    "gateway_url": "网关地址",
    "pid": "商户号",
    "merchant_key": "商户密钥",
    "notify_url": "异步通知地址",
    "channels": "支付方式",
    "default_channel": "默认支付方式",
}

# First non-empty variable for each field wins.  ``EPAY_KEY`` is kept as an
# alias because it was used by the original design draft.
_ENV_FIELDS: dict[str, tuple[str, ...]] = {
    "enabled": ("EPAY_ENABLED",),
    "mode": ("EPAY_MODE",),
    "gateway_url": ("EPAY_GATEWAY_URL",),
    "pid": ("EPAY_PID",),
    "merchant_key": ("EPAY_MERCHANT_KEY", "EPAY_KEY"),
    "notify_url": ("EPAY_NOTIFY_URL",),
    "return_url": ("EPAY_RETURN_URL",),
    "channels": ("EPAY_CHANNELS", "EPAY_PAY_TYPES"),
    "default_channel": ("EPAY_DEFAULT_CHANNEL",),
    "min_amount_cents": ("EPAY_MIN_AMOUNT_CENTS",),
    "sign_type": ("EPAY_SIGN_TYPE",),
}


class EpayError(ValueError):
    """Validation or configuration error; safe to show to an admin."""


class EpayDisabledError(EpayError):
    """Epay is disabled or not fully configured."""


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


def money_to_cents(value: object) -> int | None:
    """Parse the v1 ``money`` field (yuan, <=2 decimals) to integer cents.

    Returns ``None`` for anything outside the documented format so callers can
    distinguish a forged ``money=1e2`` / NaN / float round-trip from a number.
    """
    if value is None:
        return None
    raw = str(value).strip()
    if not _MONEY_RE.fullmatch(raw):
        return None
    try:
        amount = Decimal(raw)
    except (InvalidOperation, ValueError):
        return None
    cents = amount * 100
    if cents != cents.to_integral_value():
        return None
    return int(cents)


def cents_to_money(cents: object) -> str:
    try:
        value = int(cents)
    except (TypeError, ValueError):
        value = 0
    return f"{Decimal(value) / Decimal(100):.2f}"


def sign_params(params: Mapping[str, object], key: str) -> str:
    """Return the v1 MD5 signature for ``params``.

    All non-empty parameters except ``sign``/``sign_type`` are sorted by name
    (ASCII), joined as ``k=v`` pairs with ``&`` and the merchant key appended
    with no separator.  Values are the decoded values (no extra URL encoding).
    """
    items = sorted(
        (str(k), str(v))
        for k, v in params.items()
        if str(k) not in _SIGN_EXCLUDED and v is not None and str(v) != ""
    )
    canonical = "&".join(f"{k}={v}" for k, v in items)
    return hashlib.md5((canonical + str(key or "")).encode("utf-8")).hexdigest()


def verify_sign(params: Mapping[str, object], key: str) -> bool:
    """Constant-time comparison of the supplied ``sign`` with the MD5 digest."""
    if not key:
        return False
    supplied = _clean(params.get("sign")).lower()
    if not supplied or len(supplied) != 32:
        return False
    expected = sign_params(params, str(key))
    return hmac.compare_digest(expected, supplied)


def _normalise_mode(value: object) -> str:
    raw = _clean(value).lower()
    if raw in {"", "epay", "easy", "epay_v1"}:
        return "epay"
    if raw in {"manual", "offline"}:
        return "manual"
    if raw in {"disabled", "disable", "off", "none"}:
        return "disabled"
    raise EpayError("支付模式只能是 disabled、manual 或 epay")


def _normalise_channels(value: object) -> list[str]:
    if isinstance(value, str):
        parts = [p for p in re.split(r"[,\s]+", value) if p]
    elif isinstance(value, (list, tuple, set)):
        parts = [str(p).strip() for p in value if str(p).strip()]
    else:
        raise EpayError("channels 必须是数组或逗号分隔字符串")
    result: list[str] = []
    seen: set[str] = set()
    for part in parts:
        channel = part.strip().lower()
        if not channel:
            continue
        if not _CHANNEL_RE.fullmatch(channel):
            raise EpayError("支付方式名称只能包含小写字母、数字、下划线和连字符")
        if channel not in seen:
            seen.add(channel)
            result.append(channel)
    if len(result) > 12:
        raise EpayError("支付方式数量过多")
    return result


def _normalise_url(value: object, label: str) -> str:
    raw = _clean(value)
    if not raw:
        return ""
    if any(ch in raw for ch in "\r\n\t "):
        raise EpayError(f"{label} 无效")
    try:
        parts = urlsplit(raw)
    except ValueError:
        raise EpayError(f"{label} 无效") from None
    if parts.scheme.lower() not in {"http", "https"} or not parts.netloc:
        raise EpayError(f"{label} 必须是 http(s) URL")
    if parts.username or parts.password:
        raise EpayError(f"{label} 不能包含用户名或密码")
    return raw


def _normalise_gateway_url(value: object) -> str:
    raw = _normalise_url(value, "网关地址")
    if not raw:
        return ""
    parts = urlsplit(raw)
    if parts.query or parts.fragment:
        raise EpayError("网关地址不能带查询参数或片段")
    return raw.rstrip("/")


def _normalise_pid(value: object) -> str:
    raw = _clean(value)
    if not raw:
        return ""
    if len(raw) > 64 or not re.fullmatch(r"[A-Za-z0-9_-]+", raw):
        raise EpayError("商户号只能包含字母、数字、下划线和连字符，且不超过 64 位")
    return raw


def _normalise_merchant_key(value: object) -> str:
    raw = str(value if value is not None else "").strip()
    if len(raw) > 256:
        raise EpayError("商户密钥过长")
    if any(ch in raw for ch in "\r\n\t\x00"):
        raise EpayError("商户密钥包含无效字符")
    return raw


def _parse_min_cents(value: object) -> int:
    if isinstance(value, bool):
        raise EpayError("最低金额无效")
    try:
        cents = int(str(value).strip())
    except (TypeError, ValueError):
        raise EpayError("最低金额必须是整数分") from None
    if cents < 0 or cents > _MAX_AMOUNT_CENTS:
        raise EpayError("最低金额超出允许范围")
    return cents


def _normalise_amount_options(value: object) -> list[int]:
    """Normalize quick top-up amounts as a bounded, sorted list of integer cents.

    Admins may send an array in cents (preferred) or a comma/space separated
    元 string for convenience. Empty means "no quick chips, custom amount only".
    """
    if isinstance(value, str):
        raw_items: list[object] = [item for item in re.split(r"[\s,，;；]+", value) if item]
    elif isinstance(value, (list, tuple, set)):
        raw_items = list(value)
    else:
        raise EpayError("充值面额选项必须是数组或逗号分隔字符串")
    amounts: list[int] = []
    for item in raw_items:
        if isinstance(item, bool):
            raise EpayError("充值面额选项无效")
        try:
            number = float(str(item).strip())
        except (TypeError, ValueError):
            raise EpayError("充值面额选项无效") from None
        if number <= 0:
            raise EpayError("充值面额必须大于 0")
        cents = int(round(number))
        if cents <= 0 or cents > _MAX_AMOUNT_CENTS:
            raise EpayError("充值面额超出允许范围")
        amounts.append(cents)
    if len(amounts) > 24:
        raise EpayError("充值面额选项最多 24 个")
    return sorted(set(amounts))


def _normalise_sign_type(value: object) -> str:
    raw = _clean(value).upper()
    if raw in {"", "MD5"}:
        return "MD5"
    raise EpayError("易支付 v1 仅支持 MD5 签名")


def _default_state() -> dict[str, Any]:
    return {
        "enabled": False,
        "mode": "epay",
        "gateway_url": DEFAULT_GATEWAY_URL,
        "pid": "",
        "merchant_key": "",
        "notify_url": "",
        "return_url": "",
        "channels": list(DEFAULT_CHANNELS),
        "default_channel": DEFAULT_CHANNEL,
        "min_amount_cents": 1,
        "amount_options_cents": list(DEFAULT_AMOUNT_OPTIONS_CENTS),
        "sign_type": "MD5",
        "updated_at": "",
    }


def _repair_default_channel(state: dict[str, Any]) -> None:
    channels = list(state.get("channels") or [])
    default = _clean(state.get("default_channel")).lower()
    if default and default in channels:
        state["default_channel"] = default
    elif channels:
        state["default_channel"] = channels[0]
    else:
        state["default_channel"] = ""


def _merge_field(state: dict[str, Any], field: str, value: object) -> None:
    """Apply one parsed field; raises ``EpayError`` when the value is invalid."""
    if field == "enabled":
        state["enabled"] = _as_bool(value, bool(state.get("enabled")))
    elif field == "mode":
        state["mode"] = _normalise_mode(value)
    elif field == "gateway_url":
        state["gateway_url"] = _normalise_gateway_url(value)
    elif field == "pid":
        state["pid"] = _normalise_pid(value)
    elif field == "merchant_key":
        state["merchant_key"] = _normalise_merchant_key(value)
    elif field == "notify_url":
        state["notify_url"] = _normalise_url(value, "异步通知地址")
    elif field == "return_url":
        state["return_url"] = _normalise_url(value, "同步跳转地址")
    elif field == "channels":
        state["channels"] = _normalise_channels(value)
    elif field == "default_channel":
        state["default_channel"] = _clean(value).lower()
    elif field == "min_amount_cents":
        state["min_amount_cents"] = _parse_min_cents(value)
    elif field == "amount_options_cents":
        state["amount_options_cents"] = _normalise_amount_options(value)
    elif field == "sign_type":
        state["sign_type"] = _normalise_sign_type(value)
    elif field == "updated_at":
        state["updated_at"] = _clean(value)


class EpayService:
    """File-backed epay settings plus DB access for orders/payment events."""

    def __init__(
        self,
        data_dir: Path | str | None = None,
        database_url: str | None = None,
    ) -> None:
        self._data_dir = Path(data_dir) if data_dir is not None else Path(DEFAULT_DATA_DIR)
        self.settings_path = self._data_dir / EPAY_SETTINGS_FILENAME
        self._lock = threading.RLock()
        self.database_url = database_url or resolve_database_url()
        self.engine = initialize_application_database(self.database_url)
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)

    # ------------------------------------------------------------------ state
    def _load_file_state(self) -> dict[str, Any]:
        state = _default_state()
        try:
            raw = json.loads(self.settings_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            raw = None
        if isinstance(raw, Mapping):
            for field in (
                "enabled", "mode", "gateway_url", "pid", "merchant_key",
                "notify_url", "return_url", "channels", "default_channel",
                "min_amount_cents", "amount_options_cents", "sign_type", "updated_at",
            ):
                if field not in raw or raw[field] is None:
                    continue
                try:
                    _merge_field(state, field, raw[field])
                except EpayError:
                    # A hand-edited/corrupt field falls back to the default
                    # instead of taking the admin API (or checkout) down.
                    logger.warning({"event": "epay_settings_field_invalid", "field": field})
            # Accept hand-written "min_amount" (yuan) as a convenience.
            if "min_amount_cents" not in raw and raw.get("min_amount") is not None:
                cents = money_to_cents(raw.get("min_amount"))
                if cents is not None:
                    state["min_amount_cents"] = min(cents, _MAX_AMOUNT_CENTS)
            _repair_default_channel(state)
        return state

    def _effective_with_env(self, state: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
        overridden: list[str] = []
        for field, names in _ENV_FIELDS.items():
            for name in names:
                raw = os.environ.get(name)
                if raw is None or str(raw).strip() == "":
                    continue
                try:
                    _merge_field(state, field, raw)
                    overridden.append(field)
                except EpayError:
                    logger.warning({"event": "epay_env_field_invalid", "env": name})
                break
        _repair_default_channel(state)
        return state, overridden

    def _effective_state(self) -> tuple[dict[str, Any], list[str]]:
        return self._effective_with_env(self._load_file_state())

    def internal_settings(self) -> dict[str, Any]:
        """Effective settings including the secret; never send this to a client."""
        state, _ = self._effective_state()
        return state

    def _missing_fields(self, state: Mapping[str, Any]) -> list[str]:
        missing: list[str] = []
        for field in ("gateway_url", "pid", "merchant_key", "notify_url"):
            if not state.get(field):
                missing.append(field)
        channels = list(state.get("channels") or [])
        default = state.get("default_channel") or ""
        if not channels:
            missing.append("channels")
            if "default_channel" not in missing:
                missing.append("default_channel")
        elif default not in channels:
            missing.append("default_channel")
        return missing

    def _is_ready(self, state: Mapping[str, Any]) -> bool:
        return bool(state.get("sign_type") == "MD5" and not self._missing_fields(state))

    def _is_enabled_state(self, state: Mapping[str, Any]) -> bool:
        return bool(state.get("enabled")) and state.get("mode") == "epay" and self._is_ready(state)

    def public_settings(self) -> dict[str, Any]:
        state, overridden = self._effective_state()
        has_key = bool(state.get("merchant_key"))
        return {
            "enabled": bool(state.get("enabled")),
            "mode": state.get("mode") or "epay",
            "gateway_url": state.get("gateway_url") or "",
            "pid": state.get("pid") or "",
            "merchant_key": MASK if has_key else "",
            "merchant_key_masked": MASK if has_key else "",
            "has_key": has_key,
            "notify_url": state.get("notify_url") or "",
            "return_url": state.get("return_url") or "",
            "channels": list(state.get("channels") or []),
            "default_channel": state.get("default_channel") or "",
            "min_amount_cents": int(state.get("min_amount_cents") or 0),
            "min_amount": cents_to_money(state.get("min_amount_cents") or 0),
            "amount_options_cents": list(state.get("amount_options_cents") or []),
            "amount_options": [cents_to_money(value) for value in state.get("amount_options_cents") or []],
            "sign_type": state.get("sign_type") or "MD5",
            "ready": self._is_ready(state),
            "available": self._is_enabled_state(state),
            "missing": self._missing_fields(state),
            "env_overrides": overridden,
            "updated_at": state.get("updated_at") or "",
        }

    def is_enabled(self) -> bool:
        state, _ = self._effective_state()
        return self._is_enabled_state(state)

    # --------------------------------------------------------------- settings
    def update_settings(self, patch: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(patch, Mapping):
            raise EpayError("设置必须是 JSON 对象")
        with self._lock:
            state = self._load_file_state()
            data: dict[str, Any] = dict(patch)

            # Allow an admin UI to send a nested {"epay": {...}} shape too.
            nested = data.get("epay")
            if isinstance(nested, Mapping):
                merged = dict(nested)
                merged.update({k: v for k, v in data.items() if k != "epay"})
                data = merged

            aliases = {
                "enabled_channels": "channels",
                "pay_types": "channels",
                "types": "channels",
                "min_recharge_cents": "min_amount_cents",
                "default_type": "default_channel",
                "key": "merchant_key",
            }
            for source, target in aliases.items():
                if source in data and target not in data:
                    data[target] = data[source]

            if "enabled" in data and data["enabled"] is not None:
                state["enabled"] = _as_bool(data["enabled"], bool(state["enabled"]))
            if "mode" in data and data["mode"] is not None:
                state["mode"] = _normalise_mode(data["mode"])
            if "gateway_url" in data and data["gateway_url"] is not None:
                state["gateway_url"] = _normalise_gateway_url(data["gateway_url"])
            if "pid" in data and data["pid"] is not None:
                state["pid"] = _normalise_pid(data["pid"])
            if data.get("clear_merchant_key") is True:
                state["merchant_key"] = ""
            if "merchant_key" in data and data["merchant_key"] is not None:
                raw_key = _clean(data["merchant_key"])
                # The masked placeholder (or an empty field) means "unchanged".
                if raw_key not in {"", MASK, "••••••", "********"}:
                    state["merchant_key"] = _normalise_merchant_key(data["merchant_key"])
            if "notify_url" in data and data["notify_url"] is not None:
                state["notify_url"] = _normalise_url(data["notify_url"], "异步通知地址")
            if "return_url" in data and data["return_url"] is not None:
                state["return_url"] = _normalise_url(data["return_url"], "同步跳转地址")
            if "channels" in data and data["channels"] is not None:
                state["channels"] = _normalise_channels(data["channels"])
            if "default_channel" in data and data["default_channel"] is not None:
                requested = _clean(data["default_channel"]).lower()
                if requested and requested not in state["channels"]:
                    raise EpayError("默认支付方式必须包含在 channels 中")
                state["default_channel"] = requested
            _repair_default_channel(state)

            if "min_amount" in data and data["min_amount"] is not None:
                cents = money_to_cents(data["min_amount"])
                if cents is None:
                    raise EpayError("min_amount 格式无效（单位元，最多两位小数）")
                state["min_amount_cents"] = cents
            if "min_amount_cents" in data and data["min_amount_cents"] is not None:
                state["min_amount_cents"] = _parse_min_cents(data["min_amount_cents"])
            if "amount_options_cents" in data and data["amount_options_cents"] is not None:
                state["amount_options_cents"] = _normalise_amount_options(data["amount_options_cents"])
            # Friendly 元 input: "10, 50, 100" or [10, 50, 100].
            if "amount_options_cents" not in data and "amount_options" in data and data["amount_options"] is not None:
                raw_options = data["amount_options"]
                if isinstance(raw_options, str):
                    raw_items: list[object] = [x for x in re.split(r"[\s,，;；]+", raw_options) if x]
                elif isinstance(raw_options, (list, tuple)):
                    raw_items = list(raw_options)
                else:
                    raise EpayError("amount_options 必须是数组或逗号分隔字符串")
                yuan_cents: list[int] = []
                for item in raw_items:
                    cents = money_to_cents(item)
                    if cents is None:
                        raise EpayError("充值面额格式无效（单位元，最多两位小数）")
                    yuan_cents.append(cents)
                state["amount_options_cents"] = _normalise_amount_options(yuan_cents)
            if "sign_type" in data and data["sign_type"] is not None:
                state["sign_type"] = _normalise_sign_type(data["sign_type"])

            effective, _ = self._effective_with_env(dict(state))
            if effective["enabled"] and effective["mode"] == "epay":
                missing = self._missing_fields(effective)
                if missing:
                    labels = "、".join(_FIELD_LABELS.get(f, f) for f in missing)
                    raise EpayError(f"启用易支付前请补全：{labels}")

            state["updated_at"] = beijing_now_str()
            payload = {
                key: state[key]
                for key in (
                    "enabled", "mode", "gateway_url", "pid", "merchant_key",
                    "notify_url", "return_url", "channels", "default_channel",
                    "min_amount_cents", "amount_options_cents", "sign_type", "updated_at",
                )
            }
            self._write_state(payload)
            return self.public_settings()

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

    # -------------------------------------------------------------- checkout
    def create_payment_url(self, order: object) -> str:
        """Build a v1 ``submit.php`` URL (GET) for a pending recharge order.

        No network call happens here.  The order's price must already be a
        server-side integer number of cents; a stale settings change simply
        means the builder rejects the request instead of guessing.
        """
        state, _ = self._effective_state()
        if not self._is_enabled_state(state):
            raise EpayDisabledError("易支付未启用或配置不完整")
        data = self._order_mapping(order)

        out_trade_no = _clean(
            data.get("out_trade_no") or data.get("provider_order") or data.get("id")
        )
        if not _ORDER_NO_RE.fullmatch(out_trade_no):
            raise EpayError("订单号格式无效（仅允许字母、数字、下划线和连字符）")
        try:
            amount_cents = int(data.get("amount_cents"))
        except (TypeError, ValueError):
            raise EpayError("订单金额无效") from None
        if amount_cents <= 0:
            raise EpayError("订单金额必须大于 0")
        if amount_cents < int(state.get("min_amount_cents") or 0):
            raise EpayError("支付金额低于最低限额")
        channel = _clean(data.get("pay_type") or data.get("channel") or data.get("type")).lower()
        if not channel:
            channel = str(state.get("default_channel") or "")
        if channel not in state.get("channels", []):
            raise EpayError("不支持的支付方式")
        name = _clean(
            data.get("name") or data.get("title") or data.get("plan_name")
        ) or "账户充值"
        name = _truncate_utf8(name, 120)

        params: dict[str, str] = {
            "pid": str(state["pid"]),
            "type": channel,
            "out_trade_no": out_trade_no,
            "notify_url": str(state["notify_url"]),
            "name": name,
            "money": cents_to_money(amount_cents),
        }
        if state.get("return_url"):
            params["return_url"] = str(state["return_url"])
        params["sign"] = sign_params(params, str(state["merchant_key"]))
        params["sign_type"] = "MD5"
        base = str(state["gateway_url"]).rstrip("/") + "/submit.php"
        return base + "?" + urlencode(params)

    @staticmethod
    def _order_mapping(order: object) -> dict[str, Any]:
        if isinstance(order, Mapping):
            return dict(order)
        if hasattr(order, "__dict__"):
            return {
                key: getattr(order, key)
                for key in (
                    "id", "out_trade_no", "provider_order", "amount_cents",
                    "pay_url", "provider", "status", "name", "title",
                    "pay_type", "channel", "type",
                )
                if hasattr(order, key)
            }
        raise EpayError("订单数据无效")

    # -------------------------------------------------------------- lookup / notify
    @staticmethod
    def _order_view(order: UserRechargeOrderModel) -> dict[str, Any]:
        return {
            "id": order.id,
            "user_id": order.user_id,
            "kind": order.kind,
            "plan_id": order.plan_id,
            "amount_cents": int(order.amount_cents or 0),
            "status": order.status or "",
            "provider": order.provider or "",
            "provider_order": order.provider_order or "",
            "provider_trade_no": order.provider_trade_no or "",
        }

    def find_recharge_order(self, out_trade_no: object) -> dict[str, Any] | None:
        value = _clean(out_trade_no)
        if not value:
            return None
        with self.Session() as session:
            order = session.get(UserRechargeOrderModel, value)
            if order is None:
                order = session.execute(
                    select(UserRechargeOrderModel)
                    .where(UserRechargeOrderModel.provider_order == value)
                    .limit(1)
                ).scalars().first()
            return self._order_view(order) if order is not None else None

    def verify_notify(
        self,
        params: Mapping[str, object],
        *,
        order: object | None = None,
    ) -> dict[str, Any]:
        """Verify a signed epay notification and match it to a local order.

        Returns a dict (never raises for bad input): ``ok`` plus a short
        ``reason``.  The caller must only act on ``ok is True``.  The order is
        looked up only after the signature, pid and status checks pass.
        """
        result: dict[str, Any] = {
            "ok": False,
            "reason": "",
            "order": None,
            "order_id": "",
            "out_trade_no": "",
            "trade_no": "",
            "pid": "",
            "amount_cents": 0,
            "duplicate": False,
        }
        if not isinstance(params, Mapping):
            result["reason"] = "invalid_params"
            return result
        state, _ = self._effective_state()
        if not state.get("pid") or not state.get("merchant_key"):
            result["reason"] = "not_configured"
            return result

        values = {str(k): v for k, v in params.items()}
        supplied_sign_type = _clean(values.get("sign_type") or "MD5").upper()
        if supplied_sign_type != "MD5":
            result["reason"] = "unsupported_sign_type"
            return result
        if not verify_sign(values, str(state["merchant_key"])):
            result["reason"] = "invalid_signature"
            return result
        if _clean(values.get("pid")) != str(state["pid"]):
            result["reason"] = "pid_mismatch"
            return result
        result["pid"] = str(state["pid"])
        if _clean(values.get("trade_status")) != "TRADE_SUCCESS":
            result["reason"] = "trade_not_success"
            return result

        out_trade_no = _clean(values.get("out_trade_no"))
        trade_no = _clean(values.get("trade_no"))
        result["out_trade_no"] = out_trade_no
        result["trade_no"] = trade_no
        if not out_trade_no:
            result["reason"] = "missing_out_trade_no"
            return result
        if not trade_no:
            result["reason"] = "missing_trade_no"
            return result
        if len(trade_no) > 128:
            result["reason"] = "invalid_trade_no"
            return result
        if not _ORDER_NO_RE.fullmatch(out_trade_no):
            result["reason"] = "invalid_out_trade_no"
            return result

        # Signature is valid from here on; only now may gateway values be used
        # to read local state.
        if order is None:
            found = self.find_recharge_order(out_trade_no)
        else:
            found = self._order_mapping(order) if not isinstance(order, Mapping) else dict(order)
        if not found:
            result["reason"] = "order_not_found"
            return result
        local = dict(found)
        result["order"] = local
        order_id = _clean(local.get("id"))
        provider_order = _clean(local.get("provider_order"))
        result["order_id"] = order_id
        if out_trade_no not in {order_id, provider_order}:
            result["reason"] = "order_mismatch"
            return result

        amount_cents = int(local.get("amount_cents") or 0)
        result["amount_cents"] = amount_cents
        paid_cents = money_to_cents(values.get("money"))
        if amount_cents <= 0 or paid_cents is None:
            result["reason"] = "invalid_amount"
            return result
        if paid_cents != amount_cents:
            result["reason"] = "amount_mismatch"
            return result

        status = _clean(local.get("status"))
        if status == "paid":
            existing_trade_no = _clean(local.get("provider_trade_no"))
            if existing_trade_no and existing_trade_no != trade_no:
                result["reason"] = "trade_no_conflict"
                return result
            result["ok"] = True
            result["reason"] = "ok"
            result["duplicate"] = True
            return result
        if status != "pending":
            result["reason"] = "order_not_pending"
            return result

        result["ok"] = True
        result["reason"] = "ok"
        return result

    # --------------------------------------------------------- payment events
    def record_payment_event(self, event_key: str, payload: Mapping[str, Any] | None = None) -> bool:
        """Insert a unique provider event.  ``False`` means it already existed."""
        key = _clean(event_key)
        if not key:
            raise EpayError("payment event key 不能为空")
        if len(key) > 200:
            key = key[:200]
        body = json.dumps(dict(payload or {}), ensure_ascii=False, separators=(",", ":"), default=str)
        with self.Session() as session:
            existing = session.execute(
                select(UserPaymentEventModel.id).where(UserPaymentEventModel.event_key == key)
            ).first()
            if existing is not None:
                return False
            session.add(
                UserPaymentEventModel(
                    provider=EVENT_PROVIDER,
                    event_key=key,
                    payload=body,
                    created_at=beijing_now_str(),
                )
            )
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                return False
            return True

    def get_payment_event(self, event_key: str) -> dict[str, Any] | None:
        key = _clean(event_key)
        if not key:
            return None
        with self.Session() as session:
            row = session.execute(
                select(UserPaymentEventModel).where(UserPaymentEventModel.event_key == key)
            ).scalars().first()
            if row is None:
                return None
            try:
                payload = json.loads(row.payload or "{}")
            except ValueError:
                payload = {}
            if not isinstance(payload, Mapping):
                payload = {}
            return {
                "id": row.id,
                "provider": row.provider,
                "event_key": row.event_key,
                "payload": dict(payload),
                "created_at": row.created_at or "",
            }


def _truncate_utf8(text: str, max_bytes: int) -> str:
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    return encoded[:max_bytes].decode("utf-8", errors="ignore")


# The application singleton, created from the same data dir / DB URL as the
# rest of the app.  Tests can construct their own EpayService and swap this
# global before calling the module-level helpers.
epay_service = EpayService()


def is_enabled() -> bool:
    return epay_service.is_enabled()


def get_settings() -> dict[str, Any]:
    """Public (masked) settings view; the merchant key is never returned."""
    return epay_service.public_settings()


def update_settings(patch: Mapping[str, Any]) -> dict[str, Any]:
    return epay_service.update_settings(patch)


def create_payment_url(order: object) -> str:
    return epay_service.create_payment_url(order)


def verify_notify(
    params: Mapping[str, object], *, order: object | None = None
) -> dict[str, Any]:
    return epay_service.verify_notify(params, order=order)


def find_recharge_order(out_trade_no: object) -> dict[str, Any] | None:
    return epay_service.find_recharge_order(out_trade_no)


def record_payment_event(event_key: str, payload: Mapping[str, Any] | None = None) -> bool:
    return epay_service.record_payment_event(event_key, payload)


def get_payment_event(event_key: str) -> dict[str, Any] | None:
    return epay_service.get_payment_event(event_key)


__all__ = [
    "EPAY_SETTINGS_FILENAME",
    "EVENT_PROVIDER",
    "MASK",
    "EpayError",
    "EpayDisabledError",
    "EpayService",
    "epay_service",
    "money_to_cents",
    "cents_to_money",
    "sign_params",
    "verify_sign",
    "is_enabled",
    "get_settings",
    "update_settings",
    "create_payment_url",
    "verify_notify",
    "find_recharge_order",
    "record_payment_event",
    "get_payment_event",
]
