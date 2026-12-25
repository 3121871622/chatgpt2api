import base64
import json
import time

from services.account_service import classify_account_for_index


def _jwt() -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
    payload = base64.urlsafe_b64encode(
        json.dumps({"exp": int(time.time()) + 3600}).encode()
    ).decode().rstrip("=")
    return f"{header}.{payload}.signature"


def _account(**overrides) -> dict:
    account = {
        "access_token": _jwt(),
        "refresh_token": "refresh-token",
        "status": "正常",
        "type": "free",
        "quota": 1,
    }
    account.update(overrides)
    return account


def test_index_excludes_known_zero_quota() -> None:
    image_ready, _text_ready, _plan, _source = classify_account_for_index(
        _account(quota=0)
    )
    assert image_ready is False


def test_index_keeps_positive_quota() -> None:
    image_ready, _text_ready, _plan, _source = classify_account_for_index(
        _account(quota=5)
    )
    assert image_ready is True


def test_index_keeps_unknown_quota() -> None:
    image_ready, _text_ready, _plan, _source = classify_account_for_index(
        _account(quota=0, image_quota_unknown=True)
    )
    assert image_ready is True
