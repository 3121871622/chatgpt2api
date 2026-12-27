"""S-11: a bounded JSON body limit for login/registration/creative endpoints."""
from __future__ import annotations

import json

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from api.app import create_app
from api.security_hardening import RequestBodyLimitMiddleware, small_json_body_limit


def _limited_client() -> TestClient:
    app = FastAPI()
    app.add_middleware(RequestBodyLimitMiddleware)

    @app.post("/api/user/auth/login")
    async def login(request: Request):
        return {"bytes": len(await request.body())}

    @app.post("/api/user/workshop/assistant")
    async def assistant(request: Request):
        return {"bytes": len(await request.body())}

    @app.post("/api/user/workshop/edit")
    async def workshop_edit(request: Request):
        return {"bytes": len(await request.body())}

    @app.post("/api/public/echo")
    async def echo(request: Request):
        return {"bytes": len(await request.body())}

    return TestClient(app)


def test_small_json_limit_defaults_to_two_megabytes(monkeypatch):
    monkeypatch.delenv("QINGMENG_SMALL_JSON_BODY_LIMIT_BYTES", raising=False)
    assert small_json_body_limit() == 2 * 1024 * 1024


def test_small_json_limit_env_override(monkeypatch):
    monkeypatch.setenv("QINGMENG_SMALL_JSON_BODY_LIMIT_BYTES", "12345")
    assert small_json_body_limit() == 12345
    monkeypatch.setenv("QINGMENG_SMALL_JSON_BODY_LIMIT_BYTES", "not-a-number")
    assert small_json_body_limit() == 2 * 1024 * 1024
    monkeypatch.setenv("QINGMENG_SMALL_JSON_BODY_LIMIT_BYTES", "0")
    assert small_json_body_limit() == 2 * 1024 * 1024


def test_auth_login_json_over_limit_is_rejected(monkeypatch):
    monkeypatch.setenv("QINGMENG_SMALL_JSON_BODY_LIMIT_BYTES", "100")
    client = _limited_client()
    body = json.dumps({"email": "a" * 200, "password": "x"}).encode()
    response = client.post(
        "/api/user/auth/login",
        content=body,
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 413
    payload = response.json()
    assert payload["detail"]["code"] == "request_too_large"
    assert "2MB" in payload["detail"]["error"]


def test_creative_json_over_limit_is_rejected(monkeypatch):
    monkeypatch.setenv("QINGMENG_SMALL_JSON_BODY_LIMIT_BYTES", "100")
    client = _limited_client()
    response = client.post(
        "/api/user/workshop/assistant",
        content=b"x" * 150,
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 413


def test_body_at_limit_is_allowed(monkeypatch):
    monkeypatch.setenv("QINGMENG_SMALL_JSON_BODY_LIMIT_BYTES", "100")
    client = _limited_client()
    response = client.post(
        "/api/user/auth/login",
        content=b"x" * 100,
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 200
    assert response.json() == {"bytes": 100}


def test_chunked_body_without_content_length_is_still_capped(monkeypatch):
    monkeypatch.setenv("QINGMENG_SMALL_JSON_BODY_LIMIT_BYTES", "100")
    client = _limited_client()
    chunks = iter([b"x" * 60, b"y" * 60])
    response = client.post(
        "/api/user/workshop/assistant",
        content=chunks,
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 413


def test_chunked_body_under_limit_is_replayed_intact(monkeypatch):
    monkeypatch.setenv("QINGMENG_SMALL_JSON_BODY_LIMIT_BYTES", "100")
    client = _limited_client()
    chunks = iter([b"x" * 30, b"y" * 30])
    response = client.post(
        "/api/user/auth/login",
        content=chunks,
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 200
    assert response.json() == {"bytes": 60}


def test_multipart_upload_is_exempt(monkeypatch):
    monkeypatch.setenv("QINGMENG_SMALL_JSON_BODY_LIMIT_BYTES", "10")
    client = _limited_client()
    boundary = "----testboundary"
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="prompt"\r\n\r\n'
        + "p" * 200
        + f"\r\n--{boundary}--\r\n"
    ).encode()
    response = client.post(
        "/api/user/workshop/assistant",
        content=body,
        headers={"content-type": f"multipart/form-data; boundary={boundary}"},
    )
    assert response.status_code == 200
    assert response.json()["bytes"] == len(body)


def test_image_edit_json_is_exempt(monkeypatch):
    """workshop/edit accepts 50 MB data: URLs, so it must not get the 2 MB cap."""
    monkeypatch.setenv("QINGMENG_SMALL_JSON_BODY_LIMIT_BYTES", "10")
    client = _limited_client()
    response = client.post(
        "/api/user/workshop/edit",
        content=b"z" * 200,
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 200
    assert response.json() == {"bytes": 200}


def test_unrelated_json_endpoint_is_not_limited_here(monkeypatch):
    monkeypatch.setenv("QINGMENG_SMALL_JSON_BODY_LIMIT_BYTES", "10")
    client = _limited_client()
    response = client.post(
        "/api/public/echo",
        content=b"z" * 200,
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 200
    assert response.json() == {"bytes": 200}


def test_real_app_rejects_oversized_login_body(monkeypatch):
    monkeypatch.delenv("QINGMENG_SMALL_JSON_BODY_LIMIT_BYTES", raising=False)
    app = create_app()
    client = TestClient(app)
    big = b'{"email":"' + b"a" * (2 * 1024 * 1024) + b'","password":"x"}'
    response = client.post(
        "/api/user/auth/login",
        content=big,
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "request_too_large"
