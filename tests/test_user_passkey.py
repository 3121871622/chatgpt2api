"""Passkey/WebAuthn (ES256) service tests with a tiny local authenticator (1.9.92)."""
from __future__ import annotations

import base64
import hashlib
import json
import secrets

import pytest

import services.user_portal_service as portal_module
from services.user_passkey_service import (
    _G,
    _N,
    b64url,
    b64url_decode,
)
from services.user_passkey_service import UserPasskeyService, _point_mul
from services.user_portal_service import UserPortalService


def _portal(tmp_path, monkeypatch):
    service = UserPortalService(
        data_dir=tmp_path,
        database_url=f"sqlite:///{(tmp_path / 'passkey.db').as_posix()}",
        password_iterations=10_000,
    )
    monkeypatch.setattr(portal_module, "user_portal_service", service)
    return service


def _head(major: int, value: int) -> bytes:
    if value < 24:
        return bytes([(major << 5) | value])
    if value < 256:
        return bytes([(major << 5) | 24, value])
    if value < 65536:
        return bytes([(major << 5) | 25]) + value.to_bytes(2, "big")
    return bytes([(major << 5) | 26]) + value.to_bytes(4, "big")


def cbor_encode(value):
    if isinstance(value, bool):
        return b"\xf5" if value else b"\xf4"
    if isinstance(value, int):
        if value >= 0:
            return _head(0, value)
        return _head(1, -1 - value)
    if isinstance(value, bytes):
        return _head(2, len(value)) + value
    if isinstance(value, str):
        raw = value.encode("utf-8")
        return _head(3, len(raw)) + raw
    if isinstance(value, list):
        return _head(4, len(value)) + b"".join(cbor_encode(item) for item in value)
    if isinstance(value, dict):
        return _head(5, len(value)) + b"".join(
            cbor_encode(key) + cbor_encode(item) for key, item in value.items()
        )
    raise TypeError(type(value))


def _sign(d: int, message: bytes) -> bytes:
    z = int.from_bytes(hashlib.sha256(message).digest(), "big")
    while True:
        k = secrets.randbelow(_N - 1) + 1
        point = _point_mul(k, _G)
        r = point[0] % _N
        if r == 0:
            continue
        s = pow(k, -1, _N) * (z + r * d) % _N
        if not s:
            continue

        def der_int(value: int) -> bytes:
            raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
            if raw[0] & 0x80:
                raw = b"\x00" + raw
            return b"\x02" + bytes([len(raw)]) + raw

        body = der_int(r) + der_int(s)
        return b"\x30" + bytes([len(body)]) + body


def _credential_for(challenge: str, origin: str, rp_id: str, *, credential_id: bytes, public_key: bytes):
    client_data = b64url(json.dumps({
        "type": "webauthn.create",
        "challenge": challenge,
        "origin": origin,
        "crossOrigin": False,
    }).encode())
    auth_data = (
        hashlib.sha256(rp_id.encode()).digest()
        + bytes([0x41])
        + (0).to_bytes(4, "big")
        + b"\x00" * 16
        + len(credential_id).to_bytes(2, "big")
        + credential_id
        + public_key
    )
    attestation = cbor_encode({"fmt": "none", "attStmt": {}, "authData": auth_data})
    return {
        "id": b64url(credential_id),
        "rawId": b64url(credential_id),
        "type": "public-key",
        "transports": ["internal"],
        "response": {
            "clientDataJSON": client_data,
            "attestationObject": b64url(attestation),
        },
    }


def test_passkey_registration_and_assertion_roundtrip(tmp_path, monkeypatch):
    _portal(tmp_path, monkeypatch)
    # Use the monkeypatched portal implementation for the credential flow.
    portal = portal_module.user_portal_service
    user, pending = portal.register_user("passkey@example.test", "secret-123")
    assert not pending
    user_id = user["id"]

    origin, rp_id = "https://example.test", "example.test"
    d = secrets.randbelow(_N - 1) + 1
    x, y = _point_mul(d, _G)
    public_key = cbor_encode({
        1: 2, 3: -7, -1: 1,
        -2: x.to_bytes(32, "big"),
        -3: y.to_bytes(32, "big"),
    })

    options = UserPasskeyService().registration_options(
        user_id, email=user["email"], display_name="Passkey User",
        origin=origin, host=rp_id,
    )
    credential_id = secrets.token_bytes(32)
    cred = _credential_for(options["challenge"], origin, rp_id, credential_id=credential_id, public_key=public_key)
    saved = UserPasskeyService().verify_registration(
        user_id, token=options["challenge_token"], credential=cred, label="测试设备"
    )
    assert saved["label"] == "测试设备"
    assert saved["transports"] == ["internal"]

    # A fresh assertion login succeeds and binds to this user.
    login_options = UserPasskeyService().assertion_options(email=user["email"], origin=origin, host=rp_id)
    assert [item["id"] for item in login_options["allow_credentials"]] == [b64url(credential_id)]
    client_data = b64url(json.dumps({
        "type": "webauthn.get",
        "challenge": login_options["challenge"],
        "origin": origin,
        "crossOrigin": False,
    }).encode())
    auth_data = hashlib.sha256(rp_id.encode()).digest() + bytes([0x01]) + (1).to_bytes(4, "big")
    signature = _sign(d, auth_data + hashlib.sha256(b64url_decode(client_data)).digest())
    assertion = {
        "id": b64url(credential_id),
        "rawId": b64url(credential_id),
        "type": "public-key",
        "response": {
            "clientDataJSON": client_data,
            "authenticatorData": b64url(auth_data),
            "signature": b64url(signature),
        },
    }
    verified = UserPasskeyService().verify_assertion(
        token=login_options["challenge_token"], credential=assertion
    )
    assert verified["user"]["id"] == user_id

    # The login challenge is single-use.
    with pytest.raises(Exception):
        UserPasskeyService().verify_assertion(token=login_options["challenge_token"], credential=assertion)

    # Tampering the signature fails.
    bad_options = UserPasskeyService().assertion_options(email=user["email"], origin=origin, host=rp_id)
    bad_client = b64url(json.dumps({
        "type": "webauthn.get",
        "challenge": bad_options["challenge"],
        "origin": origin,
        "crossOrigin": False,
    }).encode())
    bad_auth = hashlib.sha256(rp_id.encode()).digest() + bytes([0x01]) + (2).to_bytes(4, "big")
    bad_sig = bytearray(_sign(d, bad_auth + hashlib.sha256(b64url_decode(bad_client)).digest()))
    bad_sig[-1] ^= 0x01
    bad_assertion = {
        "id": b64url(credential_id),
        "rawId": b64url(credential_id),
        "type": "public-key",
        "response": {
            "clientDataJSON": bad_client,
            "authenticatorData": b64url(bad_auth),
            "signature": b64url(bytes(bad_sig)),
        },
    }
    with pytest.raises(Exception):
        UserPasskeyService().verify_assertion(
            token=bad_options["challenge_token"], credential=bad_assertion
        )
