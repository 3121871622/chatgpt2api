from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from pathlib import Path
from threading import Lock

from services.config import DATA_DIR


_KEY_FILENAME = "user_key_secrets.key"
_KEY_BYTES = 32
_NONCE_BYTES = 16
_TAG_BYTES = 32
_VERSION_PREFIX = "v1:"
_lock = Lock()
_cached: tuple[Path, bytes] | None = None


def _key_path() -> Path:
    return Path(DATA_DIR) / _KEY_FILENAME


def _load_master_key() -> bytes:
    """Load the install-local secret used to encrypt recoverable user keys.

    Keeping this in a 0600 file next to the app data (rather than in the
    auth-key record) protects database-only backups from plaintext disclosure.
    It is not a substitute for host-level access control: anyone who can read
    the whole data directory can decrypt just as the admin can.
    """
    global _cached
    path = _key_path()
    with _lock:
        if _cached is not None and _cached[0] == path:
            return _cached[1]
        try:
            existing = path.read_bytes()
            if len(existing) == _KEY_BYTES:
                _cached = (path, existing)
                return existing
        except FileNotFoundError:
            pass
        path.parent.mkdir(parents=True, exist_ok=True)
        master = secrets.token_bytes(_KEY_BYTES)
        try:
            fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            existing = path.read_bytes()
            if len(existing) == _KEY_BYTES:
                master = existing
            else:
                master = secrets.token_bytes(_KEY_BYTES)
                path.write_bytes(master)
        else:
            try:
                os.write(fd, master)
                os.fsync(fd)
            finally:
                os.close(fd)
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
        _cached = (path, master)
        return master


def _subkeys(master: bytes) -> tuple[bytes, bytes]:
    enc_key = hmac.new(master, b"qingmeng-user-key-enc:v1", hashlib.sha256).digest()
    mac_key = hmac.new(master, b"qingmeng-user-key-mac:v1", hashlib.sha256).digest()
    return enc_key, mac_key


def _xor_keystream(enc_key: bytes, nonce: bytes, data: bytes) -> bytes:
    out = bytearray(len(data))
    offset = 0
    counter = 0
    while offset < len(data):
        block = hmac.new(enc_key, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest()
        chunk = data[offset:offset + len(block)]
        for index, byte in enumerate(chunk):
            out[offset + index] = byte ^ block[index]
        offset += len(chunk)
        counter += 1
    return bytes(out)


def seal_user_key(raw_key: str) -> str:
    plaintext = str(raw_key or "").encode("utf-8")
    if not plaintext:
        return ""
    enc_key, mac_key = _subkeys(_load_master_key())
    nonce = secrets.token_bytes(_NONCE_BYTES)
    ciphertext = _xor_keystream(enc_key, nonce, plaintext)
    tag = hmac.new(mac_key, nonce + ciphertext, hashlib.sha256).digest()
    return _VERSION_PREFIX + base64.urlsafe_b64encode(nonce + ciphertext + tag).decode("ascii")


def unseal_user_key(sealed: str) -> str | None:
    value = str(sealed or "")
    if not value.startswith(_VERSION_PREFIX):
        return None
    try:
        blob = base64.urlsafe_b64decode(value[len(_VERSION_PREFIX):].encode("ascii"))
    except (ValueError, TypeError):
        return None
    if len(blob) < _NONCE_BYTES + _TAG_BYTES:
        return None
    nonce = blob[:_NONCE_BYTES]
    ciphertext = blob[_NONCE_BYTES:-_TAG_BYTES]
    tag = blob[-_TAG_BYTES:]
    enc_key, mac_key = _subkeys(_load_master_key())
    expected = hmac.new(mac_key, nonce + ciphertext, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        return None
    try:
        return _xor_keystream(enc_key, nonce, ciphertext).decode("utf-8")
    except UnicodeDecodeError:
        return None
