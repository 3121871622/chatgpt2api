"""Passwordless Passkey (WebAuthn) support, stdlib-only (1.9.92).

Implements the ES256 (P-256) WebAuthn registration/assertion verification path
needed for this portal. Attestation certificates are deliberately not pinned:
registration is an authenticated action and the credential public key is
stored only after its challenge/origin/rpIdHash all verify.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select

from services import user_portal_service as portal
from services.storage.user_center_models import (
    UserAccountModel,
    UserPasskeyChallengeModel,
    UserPasskeyModel,
)
from utils.timezone import beijing_now, beijing_now_str

# NIST P-256 (secp256r1)
_P = 0xFFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF
_A = _P - 3
_B = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
_N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
_G = (
    0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
    0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5,
)
_STEP = 60
_CHALLENGE_TTL_SECONDS = 300


class PasskeyError(ValueError):
    pass


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def b64url_decode(value: object) -> bytes:
    raw = str(value or "").strip()
    if not raw:
        return b""
    try:
        return base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    except Exception:
        raise PasskeyError("Passkey 数据编码无效") from None


def _token_hash(value: object) -> str:
    return hashlib.sha256(str(value or "").encode("utf-8")).hexdigest()


def _future(value: object) -> bool:
    from utils.timezone import parse_to_beijing_naive

    parsed = parse_to_beijing_naive(value)
    return parsed is not None and parsed > beijing_now().replace(tzinfo=None)


# ------------------------------------------------------------------ CBOR reader
def _cbor_int(data: bytes, offset: int, ai: int) -> tuple[int, int]:
    if ai < 24:
        return ai, offset
    if ai == 24:
        if offset + 1 > len(data):
            raise PasskeyError("CBOR 数据不完整")
        return data[offset], offset + 1
    if ai == 25:
        if offset + 2 > len(data):
            raise PasskeyError("CBOR 数据不完整")
        return int.from_bytes(data[offset:offset + 2], "big"), offset + 2
    if ai == 26:
        if offset + 4 > len(data):
            raise PasskeyError("CBOR 数据不完整")
        return int.from_bytes(data[offset:offset + 4], "big"), offset + 4
    if ai == 27:
        if offset + 8 > len(data):
            raise PasskeyError("CBOR 数据不完整")
        return int.from_bytes(data[offset:offset + 8], "big"), offset + 8
    raise PasskeyError("不支持的 CBOR 数据")


def _cbor_load(data: bytes, offset: int = 0) -> tuple[Any, int]:
    if offset >= len(data):
        raise PasskeyError("CBOR 数据为空")
    initial = data[offset]
    offset += 1
    major = initial >> 5
    ai = initial & 0x1F
    if major in (0, 1):
        value, offset = _cbor_int(data, offset, ai)
        return (value if major == 0 else -1 - value), offset
    if major in (2, 3):
        length, offset = _cbor_int(data, offset, ai)
        end = offset + int(length)
        if end > len(data):
            raise PasskeyError("CBOR 数据不完整")
        raw = data[offset:end]
        return (raw if major == 2 else raw.decode("utf-8", errors="strict")), end
    if major == 4:
        length, offset = _cbor_int(data, offset, ai)
        items = []
        for _ in range(int(length)):
            item, offset = _cbor_load(data, offset)
            items.append(item)
        return items, offset
    if major == 5:
        length, offset = _cbor_int(data, offset, ai)
        mapping: dict[Any, Any] = {}
        for _ in range(int(length)):
            key, offset = _cbor_load(data, offset)
            value, offset = _cbor_load(data, offset)
            mapping[key] = value
        return mapping, offset
    if major == 7:
        if ai == 20:
            return False, offset
        if ai == 21:
            return True, offset
        if ai in (22, 23):
            return None, offset
        if ai < 24:
            return ai, offset
        value, offset = _cbor_int(data, offset, ai)
        return value, offset
    raise PasskeyError("不支持的 CBOR 数据")


# ------------------------------------------------------------------ P-256 ECDSA
def _point_add(p: tuple[int, int] | None, q: tuple[int, int] | None) -> tuple[int, int] | None:
    if p is None:
        return q
    if q is None:
        return p
    x1, y1 = p
    x2, y2 = q
    if x1 == x2:
        if (y1 + y2) % _P == 0:
            return None
        slope = (3 * x1 * x1 + _A) * pow(2 * y1, _P - 2, _P) % _P
    else:
        slope = (y2 - y1) * pow((x2 - x1) % _P, _P - 2, _P) % _P
    x3 = (slope * slope - x1 - x2) % _P
    y3 = (slope * (x1 - x3) - y1) % _P
    return x3, y3


def _point_mul(k: int, p: tuple[int, int]) -> tuple[int, int] | None:
    result: tuple[int, int] | None = None
    addend: tuple[int, int] | None = p
    while k:
        if k & 1:
            result = _point_add(result, addend)
        addend = _point_add(addend, addend)
        k >>= 1
    return result


def _der_signature(raw: bytes) -> tuple[int, int]:
    if len(raw) < 8 or raw[0] != 0x30:
        raise PasskeyError("签名格式无效")
    pos = 1
    total = raw[pos]
    pos += 1
    if total & 0x80:
        extra = total & 0x7F
        if extra > 2 or pos + extra > len(raw):
            raise PasskeyError("签名格式无效")
        total = int.from_bytes(raw[pos:pos + extra], "big")
        pos += extra
    if pos + total > len(raw):
        raise PasskeyError("签名格式无效")
    end = pos + total
    values: list[int] = []
    while pos < end and len(values) < 2:
        if raw[pos] != 0x02:
            raise PasskeyError("签名格式无效")
        length = raw[pos + 1]
        pos += 2
        if length == 0 or pos + length > end:
            raise PasskeyError("签名格式无效")
        values.append(int.from_bytes(raw[pos:pos + length], "big"))
        pos += length
    if len(values) != 2:
        raise PasskeyError("签名格式无效")
    return values[0], values[1]


def verify_es256(public_key: bytes, message: bytes, signature: bytes) -> bool:
    try:
        cose, _ = _cbor_load(public_key)
        if not isinstance(cose, dict):
            return False
        if int(cose.get(1) or 0) != 2 or int(cose.get(3) or 0) != -7:
            return False
        if int(cose.get(-1) or 0) != 1:
            return False
        x = int.from_bytes(cose.get(-2) or b"", "big")
        y = int.from_bytes(cose.get(-3) or b"", "big")
        if not (0 <= x < _P and 0 <= y < _P):
            return False
        if (y * y - (x * x * x + _A * x + _B)) % _P != 0:
            return False
        r, s = _der_signature(signature)
        if not (0 < r < _N and 0 < s < _N):
            return False
        z = int.from_bytes(hashlib.sha256(message).digest(), "big")
        w = pow(s, _N - 2, _N)
        u1 = z * w % _N
        u2 = r * w % _N
        point = _point_add(_point_mul(u1, _G), _point_mul(u2, (x, y)))
        return bool(point is not None and point[0] % _N == r)
    except Exception:
        return False


# ------------------------------------------------------------------- helpers
def _normalise_transports(value: object) -> list[str]:
    if isinstance(value, str):
        raw = value.split(",")
    elif isinstance(value, (list, tuple, set)):
        raw = list(value)
    else:
        raw = []
    allowed = {"internal", "usb", "nfc", "ble", "hybrid"}
    out: list[str] = []
    for item in raw:
        text = str(item or "").strip().lower()
        if text in allowed and text not in out:
            out.append(text)
    return out


def _decode_client_data(response: dict[str, Any]) -> tuple[dict[str, Any], bytes]:
    raw = b64url_decode(response.get("clientDataJSON"))
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        raise PasskeyError("Passkey 客户端数据无效") from None
    if not isinstance(data, dict):
        raise PasskeyError("Passkey 客户端数据无效")
    return data, raw


def _check_client_data(data: dict[str, Any], expected_type: str, challenge: str, origin: str) -> None:
    if data.get("type") != expected_type:
        raise PasskeyError("Passkey 操作类型无效")
    if not hmac.compare_digest(str(data.get("challenge") or ""), str(challenge or "")):
        raise PasskeyError("Passkey 挑战值不匹配，请重试")
    if str(data.get("origin") or "").rstrip("/") != str(origin or "").rstrip("/"):
        raise PasskeyError("Passkey 来源域名不匹配")
    if bool(data.get("crossOrigin")):
        raise PasskeyError("不支持跨站通行密钥请求")


def _parse_auth_data(data: bytes) -> tuple[bytes, int, int]:
    if len(data) < 37:
        raise PasskeyError("Passkey 认证数据无效")
    return data[:32], data[32], int.from_bytes(data[33:37], "big")


def _credential_bytes(response: dict[str, Any]) -> bytes:
    raw = b64url_decode(response.get("rawId") or response.get("id"))
    if not raw:
        raise PasskeyError("Passkey 凭据 id 无效")
    return raw


def _request_origin(origin: object, host: object) -> tuple[str, str]:
    from urllib.parse import urlsplit

    raw_origin = str(origin or "").strip().rstrip("/")
    if not raw_origin:
        raw_origin = f"https://{host}".rstrip("/")
    parsed = urlsplit(raw_origin)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise PasskeyError("无法确定 Passkey 来源域名")
    rp_id = parsed.hostname.lower()
    return raw_origin, rp_id


class UserPasskeyService:
    # --------------------------------------------------------------- listing
    @staticmethod
    def _dict(row: UserPasskeyModel) -> dict[str, Any]:
        return {
            "id": int(row.id or 0),
            "label": str(row.label or "通行密钥"),
            "transports": _normalise_transports(row.transports),
            "created_at": str(row.created_at or ""),
            "last_used_at": str(row.last_used_at or ""),
            "sign_count": int(row.sign_count or 0),
        }

    def list_passkeys(self, user_id: object) -> list[dict[str, Any]]:
        with portal.user_portal_service.Session() as db:
            rows = db.execute(
                select(UserPasskeyModel)
                .where(UserPasskeyModel.user_id == str(user_id or ""))
                .order_by(UserPasskeyModel.id.desc())
            ).scalars().all()
            return [self._dict(row) for row in rows]

    def delete_passkey(self, user_id: object, passkey_id: object) -> bool:
        with portal.user_portal_service.Session() as db:
            row = db.get(UserPasskeyModel, int(passkey_id))
            if row is None or str(row.user_id) != str(user_id or ""):
                return False
            db.delete(row)
            db.commit()
            return True

    # ----------------------------------------------------------- challenges
    def _issue_challenge(
        self,
        db: Any,
        *,
        user_id: str,
        challenge: str,
        purpose: str,
        origin: str,
        rp_id: str,
    ) -> str:
        token = secrets.token_urlsafe(24)
        now = beijing_now()
        db.add(
            UserPasskeyChallengeModel(
                token_hash=_token_hash(token),
                user_id=user_id,
                challenge=challenge,
                purpose=purpose,
                rp_id=rp_id,
                origin=origin,
                expires_at=(now + timedelta(seconds=_CHALLENGE_TTL_SECONDS)).strftime("%Y-%m-%d %H:%M:%S"),
                used_at="",
                created_at=now.strftime("%Y-%m-%d %H:%M:%S"),
            )
        )
        return token

    def _get_challenge(self, db: Any, token: object, *, purpose: str) -> UserPasskeyChallengeModel:
        row = db.get(UserPasskeyChallengeModel, _token_hash(token))
        if (
            row is None
            or str(row.purpose or "") != purpose
            or str(row.used_at or "")
            or not _future(row.expires_at)
        ):
            raise PasskeyError("Passkey 验证已过期，请重新发起")
        return row

    # -------------------------------------------------------- registration
    def registration_options(
        self, user_id: object, *, email: str, display_name: str, origin: str, host: str
    ) -> dict[str, Any]:
        origin, rp_id = _request_origin(origin, host)
        challenge = b64url(os.urandom(32))
        with portal.user_portal_service.Session() as db:
            rows = db.execute(
                select(UserPasskeyModel).where(UserPasskeyModel.user_id == str(user_id))
            ).scalars().all()
            token = self._issue_challenge(
                db, user_id=str(user_id), challenge=challenge,
                purpose="register", origin=origin, rp_id=rp_id,
            )
            db.commit()
            return {
                "challenge_token": token,
                "challenge": challenge,
                "rp_id": rp_id,
                "rp_name": "QingMeng GPT",
                "user_id": b64url(str(user_id).encode("utf-8")),
                "user_name": str(email or ""),
                "user_display_name": str(display_name or email or "用户"),
                "exclude_credentials": [
                    {"id": str(row.credential_id), "transports": _normalise_transports(row.transports)}
                    for row in rows
                ],
                "timeout": 60000,
            }

    def verify_registration(
        self,
        user_id: object,
        *,
        token: object,
        credential: object,
        label: object = "",
    ) -> dict[str, Any]:
        if not isinstance(credential, dict):
            raise PasskeyError("Passkey 凭据数据无效")
        response = credential.get("response")
        if not isinstance(response, dict):
            raise PasskeyError("Passkey 凭据数据无效")
        with portal.user_portal_service.Session() as db:
            challenge = self._get_challenge(db, token, purpose="register")
            if str(challenge.user_id) != str(user_id or ""):
                raise PasskeyError("Passkey 验证用户不匹配")
            client_data, client_bytes = _decode_client_data(response)
            _check_client_data(client_data, "webauthn.create", str(challenge.challenge), str(challenge.origin))
            try:
                attestation, _ = _cbor_load(b64url_decode(response.get("attestationObject")))
                auth_data = bytes(attestation.get("authData") or b"")
            except Exception:
                raise PasskeyError("Passkey 注册数据无效") from None
            rp_hash, flags, sign_count = _parse_auth_data(auth_data)
            if rp_hash != hashlib.sha256(str(challenge.rp_id).encode("utf-8")).digest():
                raise PasskeyError("Passkey 域名校验失败")
            if not (flags & 0x01):
                raise PasskeyError("Passkey 用户验证未完成")
            if not (flags & 0x40) or len(auth_data) < 55:
                raise PasskeyError("Passkey 注册数据缺少凭据")
            credential_length = int.from_bytes(auth_data[53:55], "big")
            cred_start = 55
            cred_end = cred_start + credential_length
            if credential_length <= 0 or cred_end + 2 > len(auth_data):
                raise PasskeyError("Passkey 凭据 id 无效")
            credential_id = auth_data[cred_start:cred_end]
            if not hmac.compare_digest(credential_id, _credential_bytes(credential)):
                raise PasskeyError("Passkey 凭据 id 不匹配")
            public_key, _ = _cbor_load(auth_data, cred_end)
            if not isinstance(public_key, dict):
                raise PasskeyError("Passkey 公钥无效")
            # Normalize the public key back to CBOR bytes by reading its exact slice.
            _, public_end = _cbor_load(auth_data, cred_end)
            public_bytes = auth_data[cred_end:public_end]
            if int(public_key.get(1) or 0) != 2 or int(public_key.get(3) or 0) != -7:
                raise PasskeyError("仅支持 ES256 的 Passkey 凭据")
            existing = db.execute(
                select(UserPasskeyModel).where(
                    UserPasskeyModel.credential_id == b64url(credential_id)
                )
            ).scalar_one_or_none()
            if existing is not None:
                raise PasskeyError("这个 Passkey 已经注册过")
            now = beijing_now_str()
            transports = _normalise_transports(
                credential.get("transports") or response.get("transports")
            )
            row = UserPasskeyModel(
                user_id=str(user_id),
                credential_id=b64url(credential_id),
                public_key=b64url(public_bytes),
                sign_count=sign_count,
                label=str(label or "").strip()[:120] or "通行密钥",
                transports=",".join(transports),
                created_at=now,
                last_used_at="",
                updated_at=now,
            )
            db.add(row)
            challenge.used_at = now
            db.commit()
            db.refresh(row)
            return self._dict(row)

    # ---------------------------------------------------------- login flow
    def assertion_options(self, *, email: object, origin: str, host: str) -> dict[str, Any]:
        normalized_email = str(email or "").strip().lower()
        if not normalized_email:
            raise PasskeyError("请先输入登录邮箱")
        origin, rp_id = _request_origin(origin, host)
        with portal.user_portal_service.Session() as db:
            user = db.execute(
                select(UserAccountModel).where(
                    func.lower(UserAccountModel.email) == normalized_email
                )
            ).scalar_one_or_none()
            if user is None or str(user.status or "") != "active":
                # Same message as "no passkey yet": unauthenticated callers
                # must not learn whether an e-mail address has an account.
                raise PasskeyError("邮箱或通行密钥不可用，请检查后重试")
            rows = db.execute(
                select(UserPasskeyModel).where(UserPasskeyModel.user_id == user.id)
            ).scalars().all()
            if not rows:
                raise PasskeyError("邮箱或通行密钥不可用，请检查后重试")
            challenge = b64url(os.urandom(32))
            token = self._issue_challenge(
                db, user_id=user.id, challenge=challenge,
                purpose="login", origin=origin, rp_id=rp_id,
            )
            db.commit()
            return {
                "challenge_token": token,
                "challenge": challenge,
                "rp_id": rp_id,
                "allow_credentials": [
                    {"id": str(row.credential_id), "transports": _normalise_transports(row.transports)}
                    for row in rows
                ],
                "timeout": 60000,
            }

    def verify_assertion(self, *, token: object, credential: object) -> dict[str, Any]:
        if not isinstance(credential, dict):
            raise PasskeyError("Passkey 凭据数据无效")
        response = credential.get("response")
        if not isinstance(response, dict):
            raise PasskeyError("Passkey 凭据数据无效")
        with portal.user_portal_service.Session() as db:
            challenge = self._get_challenge(db, token, purpose="login")
            credential_id = b64url(_credential_bytes(credential))
            row = db.execute(
                select(UserPasskeyModel).where(
                    UserPasskeyModel.credential_id == credential_id,
                    UserPasskeyModel.user_id == challenge.user_id,
                )
            ).scalar_one_or_none()
            if row is None:
                raise PasskeyError("Passkey 凭据未注册")
            client_data, client_bytes = _decode_client_data(response)
            _check_client_data(client_data, "webauthn.get", str(challenge.challenge), str(challenge.origin))
            auth_data = b64url_decode(response.get("authenticatorData"))
            rp_hash, flags, sign_count = _parse_auth_data(auth_data)
            if rp_hash != hashlib.sha256(str(challenge.rp_id).encode("utf-8")).digest():
                raise PasskeyError("Passkey 域名校验失败")
            if not (flags & 0x01):
                raise PasskeyError("Passkey 用户验证未完成")
            signature = b64url_decode(response.get("signature"))
            signed = auth_data + hashlib.sha256(client_bytes).digest()
            if not verify_es256(b64url_decode(row.public_key), signed, signature):
                raise PasskeyError("Passkey 签名校验失败")
            stored_count = int(row.sign_count or 0)
            if sign_count and stored_count and sign_count <= stored_count:
                raise PasskeyError("Passkey 计数异常，请重新登录")
            now = beijing_now_str()
            if sign_count:
                row.sign_count = sign_count
            row.last_used_at = now
            row.updated_at = now
            challenge.used_at = now
            db.commit()
            user = db.get(UserAccountModel, challenge.user_id)
            return {
                "user": portal.user_portal_service._user_public(user) if hasattr(
                    portal.user_portal_service, "_user_public"
                ) else portal.user_portal_service.get_user(str(challenge.user_id)),
                "passkey": self._dict(row),
            }


user_passkey_service = UserPasskeyService()
