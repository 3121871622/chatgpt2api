import base64
import json
import time
from datetime import datetime, timezone

from services.account_service import AccountService, classify_account_for_index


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


def test_index_unknown_quota_remains_candidate_for_remote_check() -> None:
    image_ready, text_ready, _plan, _source = classify_account_for_index(
        _account(quota=0, image_quota_unknown=True)
    )
    assert image_ready is True
    assert text_ready is True


def test_index_unknown_quota_profile_is_still_unlimited() -> None:
    image_ready, _text_ready, _plan, _source = classify_account_for_index(
        _account(type="pro", quota=0, image_quota_unknown=True)
    )
    assert image_ready is True


def test_normalized_confirmed_zero_quota_is_image_disabled_but_text_ready() -> None:
    service = AccountService.__new__(AccountService)
    normalized = service._normalize_account(_account(
        quota=0,
        image_quota_unknown=True,
        limits_progress=[
            {"feature_name": "image_gen", "remaining": 0, "reset_after": "2027-01-01T00:00:00+00:00"}
        ],
    ))
    assert normalized["quota"] == 0
    assert normalized["image_quota_unknown"] is False
    image_ready, text_ready, _plan, _source = classify_account_for_index(normalized)
    assert image_ready is False
    assert text_ready is True


def test_fresh_remote_check_does_not_trust_unknown_quota() -> None:
    now = datetime.now(timezone.utc).isoformat()
    account = _account(
        quota=0,
        image_quota_unknown=True,
        last_remote_check_result="ok",
        last_remote_checked_at=now,
    )
    assert AccountService._remote_check_fresh(account) is False
    account["quota"] = 10
    account["image_quota_unknown"] = False
    assert AccountService._remote_check_fresh(account) is True


def test_gateway_trust_local_screen_rejects_unknown_quota() -> None:
    account = _account(
        quota=0,
        image_quota_unknown=True,
        last_remote_check_result="ok",
        last_remote_checked_at=datetime.now(timezone.utc).isoformat(),
    )
    service = AccountService.__new__(AccountService)
    service.get_account = lambda _token: account
    assert service._local_candidate_usable("token", None, None, None) is False
