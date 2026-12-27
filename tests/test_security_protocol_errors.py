"""S-10: non-image /v1 failures must not echo upstream exception bodies."""
from __future__ import annotations

import asyncio
import json

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from api import ai
from api.errors import install_exception_handlers
from services import log_service as log_service_module
from services.log_service import LoggedCall, _protocol_error_response
from services.protocol import openai_v1_models
from services.protocol.error_response import protocol_public_error_fields
from utils.helper import (
    UpstreamHTTPError,
    anthropic_sse_stream,
    sse_json_stream,
)

SECRET = "CUSTOMER_SECRET_UPSTREAM_BODY_9f3a"
ADMIN_TOKEN = "test-auth-key"


def _upstream_error(status: int = 500) -> UpstreamHTTPError:
    return UpstreamHTTPError(
        "/backend-api/conversation",
        status,
        {"detail": f"internal upstream text {SECRET}", "account_email": "leak@example.com"},
    )


def test_public_error_fields_hide_upstream_body_for_http_error():
    message, error_type, code = protocol_public_error_fields(_upstream_error())
    assert SECRET not in message
    assert "leak@example.com" not in message
    assert error_type == "server_error"
    assert code == "upstream_error"


def test_protocol_error_response_openai_is_sanitized():
    response = _protocol_error_response(_upstream_error(), 502, "openai")
    text = response.body.decode("utf-8")
    body = json.loads(text)
    assert response.status_code == 502
    assert SECRET not in text
    assert "leak@example.com" not in text
    assert body["error"]["code"] == "upstream_error"
    assert body["error"]["type"] == "server_error"
    assert body["error"]["message"] == "上游服务暂时不可用，请稍后重试"


def test_protocol_error_response_anthropic_is_sanitized():
    response = _protocol_error_response(_upstream_error(), 502, "anthropic")
    text = response.body.decode("utf-8")
    data = json.loads(text)
    assert response.status_code == 502
    assert SECRET not in text
    assert data["type"] == "error"
    assert data["error"]["type"] == "api_error"
    assert data["error"]["message"] == "上游服务暂时不可用，请稍后重试"


def test_protocol_error_response_maps_rate_limit_without_body():
    message, error_type, code = protocol_public_error_fields(_upstream_error(429))
    assert SECRET not in message
    assert error_type == "rate_limit_error"
    assert code == "upstream_rate_limited"


def test_protocol_error_response_maps_timeout():
    message, error_type, code = protocol_public_error_fields(TimeoutError(SECRET))
    assert SECRET not in message
    assert error_type == "server_error"
    assert code == "upstream_timeout"


def test_protocol_error_response_maps_connection_failure():
    message, error_type, code = protocol_public_error_fields(
        ConnectionError("refused " + SECRET)
    )
    assert SECRET not in message
    assert error_type == "server_error"
    assert code == "upstream_unreachable"


def test_protocol_error_response_keeps_our_own_structured_http_exception():
    exc = HTTPException(
        status_code=503,
        detail={
            "error": {
                "message": "server busy: too many concurrent requests, retry shortly",
                "type": "server_error",
                "code": "server_busy",
            }
        },
    )
    response = _protocol_error_response(exc, 503, "openai")
    data = json.loads(response.body.decode("utf-8"))
    assert response.status_code == 503
    assert data["error"]["code"] == "server_busy"
    assert "server busy" in data["error"]["message"]


def test_logged_call_redacts_response_but_keeps_diagnostic_in_call_record(monkeypatch):
    captured: list[tuple] = []
    monkeypatch.setattr(
        log_service_module.log_service,
        "add",
        lambda *args, **kwargs: captured.append((args, kwargs)),
    )
    call = LoggedCall(
        identity={"id": "key-1", "name": "test-key", "role": "user"},
        endpoint="/v1/chat/completions",
        model="text-model",
        summary="文本生成",
    )

    def failing_handler(payload):
        raise _upstream_error(500)

    response = asyncio.run(call.run(failing_handler, {}))
    assert response.status_code == 502
    body = response.body.decode("utf-8")
    assert SECRET not in body
    assert "leak@example.com" not in body
    assert json.loads(body)["error"]["code"] == "upstream_error"
    # The admin-visible call record still retains the diagnostic detail.
    assert captured, "call record should still be written"
    detail = captured[-1][0][2]
    assert detail["status"] == "failed"
    assert SECRET in str(detail.get("error", ""))


def test_streaming_openai_error_payload_is_sanitized():
    def broken_items():
        yield {"id": "chunk-1", "choices": [{"delta": {"content": "hi"}}]}
        raise _upstream_error(500)

    body = "".join(sse_json_stream(broken_items()))
    assert SECRET not in body
    error_lines = [line for line in body.splitlines() if line.startswith("data: ") and "error" in line]
    assert error_lines, body
    payload = json.loads(error_lines[-1][len("data: "):])
    assert payload["error"]["code"] == "upstream_error"
    assert payload["error"]["message"] == "上游服务暂时不可用，请稍后重试"


def test_streaming_anthropic_error_payload_is_sanitized():
    def broken_items():
        yield {"type": "message_start", "message": {}}
        raise _upstream_error(500)

    body = "".join(anthropic_sse_stream(broken_items()))
    assert SECRET not in body
    error_lines = [line for line in body.splitlines() if line.startswith("data: ") and "error" in line]
    assert error_lines, body
    payload = json.loads(error_lines[-1][len("data: "):])
    assert payload["type"] == "error"
    assert payload["error"]["type"] == "api_error"
    assert payload["error"]["message"] == "上游服务暂时不可用，请稍后重试"


def test_v1_models_error_is_sanitized(monkeypatch):
    def boom(identity):
        raise _upstream_error(500)

    monkeypatch.setattr(openai_v1_models, "list_models", boom)
    app = FastAPI()
    install_exception_handlers(app)
    app.include_router(ai.create_router())
    client = TestClient(app)
    response = client.get(
        "/v1/models", headers={"Authorization": f"Bearer {ADMIN_TOKEN}"}
    )
    assert response.status_code == 502
    assert SECRET not in response.text
    assert "leak@example.com" not in response.text
    payload = response.json()
    assert payload["error"]["code"] == "upstream_error"


@pytest.mark.parametrize("sse", ["openai", "anthropic"])
def test_protocol_error_response_403_does_not_leak(sse):
    response = _protocol_error_response(_upstream_error(403), 502, sse)
    text = response.body.decode("utf-8")
    assert SECRET not in text
    assert "leak@example.com" not in text
