"""Admin-managed behaviour verification (GeeTest v3/v4 + Cloudflare Turnstile).

Official references used for the two-step verification contract:
- GeeTest v4: https://docs.geetest.com/gt4/quick_integration_guide
  POST https://gcaptcha4.geetest.com/validate?captcha_id=...
  sign_token = hex(HMAC_SHA256(captcha_key, lot_number))
- GeeTest v3: https://docs.geetest.com/sensebot/apirefer/api/server
  /register.php at https://api.geetest.com, /validate.php with seccode+challenge
- Cloudflare Turnstile: https://developers.cloudflare.com/turnstile/get-started/server-side-validation/
The front-end receives only the public site/captcha id.  Secrets never leave
the server, and every protected action calls verify() before proceeding.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from services.application_database import DEFAULT_DATA_DIR
from utils.log import logger
from utils.timezone import beijing_now_str

FILENAME = "verification_settings.json"
PROVIDERS = ("geetest4", "geetest3", "turnstile")
MODES = ("float", "popup", "bind")
_SCENES = {"register": "protect_register", "login": "protect_login", "email_code": "protect_email_code"}
_MASK = "***"
_SECRET_FIELDS = (
    "geetest4_captcha_key",
    "geetest3_captcha_key",
    "turnstile_secret_key",
)
_TEXT_FIELDS = (
    "geetest4_captcha_id",
    "geetest3_captcha_id",
    "turnstile_site_key",
)


class VerificationError(ValueError):
    pass


class VerificationConfigError(VerificationError):
    pass


def _clean(value: object) -> str:
    return str(value or "").strip()


def _default_state() -> dict[str, Any]:
    return {
        "enabled": False,
        "provider": "geetest4",
        "mode": "float",
        "geetest4_captcha_id": "",
        "geetest4_captcha_key": "",
        "geetest3_captcha_id": "",
        "geetest3_captcha_key": "",
        "turnstile_site_key": "",
        "turnstile_secret_key": "",
        "protect_register": True,
        "protect_login": True,
        "protect_email_code": True,
        "updated_at": "",
    }


def _post(url: str, data: Mapping[str, object], *, timeout: float = 5.0) -> Any:
    body = urllib.parse.urlencode({k: str(v) for k, v in data.items()}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as response:
        raw = response.read()
    return json.loads(raw)


class BehaviorVerificationService:
    def __init__(self, data_dir: Path | str | None = None) -> None:
        self._data_dir = Path(data_dir) if data_dir is not None else Path(DEFAULT_DATA_DIR)
        self._path = self._data_dir / FILENAME
        self._lock = threading.RLock()

    def _load(self) -> dict[str, Any]:
        state = _default_state()
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            raw = None
        if isinstance(raw, Mapping):
            for field in ("enabled", "protect_register", "protect_login", "protect_email_code"):
                if field in raw:
                    state[field] = bool(raw.get(field))
            if raw.get("provider") in PROVIDERS:
                state["provider"] = str(raw.get("provider"))
            if raw.get("mode") in MODES:
                state["mode"] = str(raw.get("mode"))
            for field in (*_TEXT_FIELDS, *_SECRET_FIELDS, "updated_at"):
                if field in raw:
                    state[field] = _clean(raw.get(field))
        return state

    def internal_settings(self) -> dict[str, Any]:
        with self._lock:
            return self._load()

    def admin_view(self) -> dict[str, Any]:
        state = self.internal_settings()
        out = {k: v for k, v in state.items() if k not in _SECRET_FIELDS}
        out["has_geetest4_key"] = bool(state.get("geetest4_captcha_key"))
        out["has_geetest3_key"] = bool(state.get("geetest3_captcha_key"))
        out["has_turnstile_secret"] = bool(state.get("turnstile_secret_key"))
        out["providers"] = list(PROVIDERS)
        out["modes"] = list(MODES)
        return out

    def public_config(self) -> dict[str, Any]:
        state = self.internal_settings()
        provider = state.get("provider") or "geetest4"
        out: dict[str, Any] = {
            "enabled": bool(state.get("enabled")),
            "provider": provider,
            "mode": state.get("mode") or "float",
            "protect_register": bool(state.get("protect_register", True)),
            "protect_login": bool(state.get("protect_login", True)),
            "protect_email_code": bool(state.get("protect_email_code", True)),
        }
        if provider == "geetest4":
            out["captcha_id"] = str(state.get("geetest4_captcha_id") or "")
        elif provider == "geetest3":
            out["captcha_id"] = str(state.get("geetest3_captcha_id") or "")
        elif provider == "turnstile":
            out["site_key"] = str(state.get("turnstile_site_key") or "")
        return out

    def _validate_ready(self, state: Mapping[str, Any]) -> str:
        provider = str(state.get("provider") or "")
        if provider == "geetest4":
            if not state.get("geetest4_captcha_id") or not state.get("geetest4_captcha_key"):
                return "启用极验4前请填写 captcha_id 与 captcha_key"
        elif provider == "geetest3":
            if not state.get("geetest3_captcha_id") or not state.get("geetest3_captcha_key"):
                return "启用极验3前请填写 gt 与 private key"
        elif provider == "turnstile":
            if not state.get("turnstile_site_key") or not state.get("turnstile_secret_key"):
                return "启用 Turnstile 前请填写站点密钥与密钥"
        else:
            return "请选择有效的验证服务商"
        return ""

    def update_settings(self, patch: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(patch, Mapping):
            raise VerificationConfigError("验证设置必须是 JSON 对象")
        with self._lock:
            state = self._load()
            if "provider" in patch and patch["provider"] is not None:
                provider = _clean(patch["provider"]).lower()
                if provider == "none":
                    state["enabled"] = False
                elif provider in PROVIDERS:
                    state["provider"] = provider
                else:
                    raise VerificationConfigError("不支持的验证服务商")
            if "mode" in patch and patch["mode"] is not None:
                mode = _clean(patch["mode"]).lower()
                if mode not in MODES:
                    raise VerificationConfigError("验证方式只能是 float / popup / bind")
                state["mode"] = mode
            for field in ("enabled", "protect_register", "protect_login", "protect_email_code"):
                if field in patch and patch[field] is not None:
                    state[field] = bool(patch[field])
            for field in _TEXT_FIELDS:
                if field in patch and patch[field] is not None:
                    value = _clean(patch[field])
                    if len(value) > 256:
                        raise VerificationConfigError("验证参数过长")
                    state[field] = value
            for field in _SECRET_FIELDS:
                if field in patch and patch[field] is not None:
                    value = _clean(patch[field])
                    if value in {"", _MASK, "•••"}:
                        continue
                    if len(value) > 512:
                        raise VerificationConfigError("验证密钥过长")
                    state[field] = value
            for field in _SECRET_FIELDS:
                if patch.get(f"clear_{field}") is True:
                    state[field] = ""
            error = self._validate_ready(state)
            if state.get("enabled") and error:
                raise VerificationConfigError(error)
            state["updated_at"] = beijing_now_str()
            self._data_dir.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp, self._path)
            return self.admin_view()

    def is_required(self, scene: str) -> bool:
        state = self.internal_settings()
        field = _SCENES.get(str(scene or ""), "")
        if not field:
            return False
        return bool(state.get("enabled") and state.get(field, True))

    def _require_payload(self, captcha: object) -> dict[str, Any]:
        if not isinstance(captcha, Mapping) or not captcha:
            raise VerificationError("请先完成行为验证")
        return {str(k): v for k, v in captcha.items()}

    def verify(self, scene: str, captcha: object, *, remote_ip: str = "") -> None:
        """Raise VerificationError when a required challenge is missing/invalid."""
        if not self.is_required(scene):
            return
        state = self.internal_settings()
        if self._validate_ready(state):
            raise VerificationError("行为验证服务尚未配置完成，请联系站点管理员")
        payload = self._require_payload(captcha)
        provider = str(state.get("provider") or "")
        try:
            if provider == "geetest4":
                self._verify_geetest4(state, payload)
            elif provider == "geetest3":
                self._verify_geetest3(state, payload)
            elif provider == "turnstile":
                self._verify_turnstile(state, payload, remote_ip)
            else:
                raise VerificationError("行为验证服务未配置")
        except VerificationError:
            raise
        except Exception as exc:
            logger.warning(
                {"event": "behavior_verification_error", "provider": provider, "error": str(exc)[:200]}
            )
            raise VerificationError("行为验证服务暂时不可用，请稍后再试") from exc

    def _verify_geetest4(self, state: Mapping[str, Any], payload: Mapping[str, Any]) -> None:
        lot_number = _clean(payload.get("lot_number"))
        captcha_output = _clean(payload.get("captcha_output"))
        pass_token = _clean(payload.get("pass_token"))
        gen_time = _clean(payload.get("gen_time"))
        if not all((lot_number, captcha_output, pass_token, gen_time)) or not gen_time.isdigit():
            raise VerificationError("行为验证参数不完整，请重新验证")
        key = str(state.get("geetest4_captcha_key") or "")
        sign_token = hmac.new(key.encode("utf-8"), lot_number.encode("utf-8"), hashlib.sha256).hexdigest()
        url = (
            "https://gcaptcha4.geetest.com/validate?captcha_id="
            + urllib.parse.quote(str(state.get("geetest4_captcha_id") or ""), safe="")
        )
        message = _post(
            url,
            {
                "lot_number": lot_number,
                "captcha_output": captcha_output,
                "pass_token": pass_token,
                "gen_time": gen_time,
                "sign_token": sign_token,
            },
        )
        if not isinstance(message, Mapping):
            raise VerificationError("行为验证服务返回异常，请重试")
        if message.get("status") == "success" and message.get("result") == "success":
            # GeeTest may actively let a challenge through and mark
            # ``reason=bypass status``.  It is still a server-side success;
            # the vendor leaves the final risk decision to the business.
            # Rejecting it made every successful client challenge loop with
            # "请先完成行为验证" when the GeeTest app was in bypass mode.
            if message.get("reason") == "bypass status":
                logger.warning({"event": "geetest4_bypass_allowed"})
            return
        if message.get("status") == "success" and message.get("result") == "fail":
            raise VerificationError("行为验证未通过，请重新验证")
        if message.get("status") == "error":
            raise VerificationError("行为验证参数无效，请刷新后重试")
        raise VerificationError("行为验证未通过，请重新验证")

    def geetest3_challenge(self, *, remote_ip: str = "", client_type: str = "web") -> dict[str, Any]:
        """Return the official /register.php challenge, md5(challenge + key)."""
        state = self.internal_settings()
        if state.get("provider") != "geetest3":
            raise VerificationConfigError("当前未选择极验3")
        gt = str(state.get("geetest3_captcha_id") or "")
        key = str(state.get("geetest3_captcha_key") or "")
        if not gt or not key:
            raise VerificationConfigError("极验3未配置")
        url = "https://api.geetest.com/register.php?" + urllib.parse.urlencode(
            {
                "gt": gt,
                "sdk": "python-flask:3.1.1",
                "json_format": "1",
                "digestmod": "md5",
                "client_type": "h5" if client_type == "h5" else "web",
                "ip_address": remote_ip or "",
                "user_id": "",
            }
        )
        try:
            with urllib.request.urlopen(url, timeout=5) as response:
                data = json.loads(response.read())
            original = _clean(data.get("challenge")) if isinstance(data, Mapping) else ""
        except Exception as exc:
            logger.warning({"event": "geetest3_register_failed", "error": str(exc)[:200]})
            original = ""
        if not original or original == "0":
            # Official SDK enters fail-closed when the first GeeTest call fails.
            raise VerificationError("极验3验证服务暂不可用，请稍后重试")
        challenge = hashlib.md5((original + key).encode("utf-8")).hexdigest()
        return {"success": 1, "gt": gt, "challenge": challenge, "new_captcha": True}

    def _verify_geetest3(self, state: Mapping[str, Any], payload: Mapping[str, Any]) -> None:
        challenge = _clean(payload.get("geetest_challenge") or payload.get("challenge"))
        validate = _clean(payload.get("geetest_validate") or payload.get("validate"))
        seccode = _clean(payload.get("geetest_seccode") or payload.get("seccode"))
        if not all((challenge, validate, seccode)):
            raise VerificationError("行为验证参数不完整，请重新验证")
        if len(validate) != 32:
            raise VerificationError("行为验证未通过，请重新验证")
        message = _post(
            "https://api.geetest.com/validate.php",
            {
                "seccode": seccode,
                "json_format": "1",
                "challenge": challenge,
                "sdk": "python-flask:3.1.1",
                "captchaid": str(state.get("geetest3_captcha_id") or ""),
            },
        )
        returned = _clean(message.get("seccode")) if isinstance(message, Mapping) else ""
        if not returned or returned == "false":
            raise VerificationError("行为验证未通过，请重新验证")

    def _verify_turnstile(
        self, state: Mapping[str, Any], payload: Mapping[str, Any], remote_ip: str = ""
    ) -> None:
        token = _clean(payload.get("token") or payload.get("response"))
        if not token:
            raise VerificationError("请先完成行为验证")
        body = {
            "secret": str(state.get("turnstile_secret_key") or ""),
            "response": token,
        }
        if remote_ip:
            body["remoteip"] = remote_ip
        message = _post(
            "https://challenges.cloudflare.com/turnstile/v0/siteverify", body, timeout=5.0
        )
        if not isinstance(message, Mapping) or message.get("success") is not True:
            raise VerificationError("行为验证未通过，请重新验证")


behavior_verification_service = BehaviorVerificationService()
