from services.image_failure import (
    classify_image_exception,
    public_image_error_message,
)
from utils.helper import UpstreamHTTPError


def test_conversation_413_is_request_failure_without_account_switch() -> None:
    error = UpstreamHTTPError("/backend-api/f/conversation", 413, "")
    failure = classify_image_exception(error)
    assert failure.code == "image_payload_too_large"
    assert failure.status_code == 413
    assert failure.scope == "request"
    assert failure.verify_account is False
    assert failure.switch_account is False
    assert "过大" in public_image_error_message(failure)


def test_transient_upstream_5xx_still_switches_account() -> None:
    error = UpstreamHTTPError("/backend-api/f/conversation", 502, "")
    failure = classify_image_exception(error)
    assert failure.code == "upstream_unavailable"
    assert failure.switch_account is True
