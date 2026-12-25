"""1.9.80: admin API reference generated from the live OpenAPI schema."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.api_docs as api_docs
from api.app import create_app

HEADERS = {"Authorization": "Bearer test-auth-key"}
_HTTP = {"get", "post", "put", "patch", "delete"}


@pytest.fixture(scope="module")
def reference() -> dict:
    app = create_app()
    payload = api_docs.build_api_reference(app.openapi(), app.version)
    return payload


def _by_id(payload: dict, method: str, path: str) -> dict:
    return next(
        item for item in payload["endpoints"]
        if item["method"] == method and item["path"] == path
    )


def test_reference_covers_every_openapi_operation_and_extra_image_routes(reference: dict) -> None:
    spec = create_app().openapi()
    openapi_ops = {
        (method.upper(), path)
        for path, methods in spec["paths"].items()
        for method in methods
        if method in _HTTP
    }
    documented = {(item["method"], item["path"]) for item in reference["endpoints"]}
    assert openapi_ops <= documented
    assert ("GET", "/images/{image_path}") in documented
    assert ("GET", "/image-thumbnails/{image_path}") in documented
    assert reference["total"] == len(reference["endpoints"])
    assert sum(group["count"] for group in reference["groups"]) == reference["total"]

    for item in reference["endpoints"]:
        assert item["method"] in {"GET", "POST", "PUT", "PATCH", "DELETE"}
        assert item["path"].startswith("/")
        assert item["title"] and item["description"]
        assert item["group"]
        assert isinstance(item["parameters"], list)
        assert isinstance(item["responses"], list)
        assert item["curl"].startswith("curl -X " + item["method"])
        assert item["auth"]["type"] in {"api_key", "admin", "identity", "public", "optional", "conditional"}
        assert item["content_types"] == (item["request_body"] or {}).get("content_types", [])
        if item["content_types"]:
            assert item["request_body"] is not None
            assert item["request_body"]["fields"] or item["request_body"]["example"] is not None


def test_public_request_formats_and_fields(reference: dict) -> None:
    generation = _by_id(reference, "POST", "/v1/images/generations")
    assert generation["auth"]["type"] == "api_key"
    assert generation["content_types"] == ["application/json"]
    field_names = [field["name"] for field in generation["request_body"]["fields"]]
    assert {"prompt", "model", "n", "size"} <= set(field_names)
    assert generation["request_body"]["example"]["prompt"]
    assert "{{API_KEY}}" in generation["curl"]
    assert "{{BASE_URL}}" in generation["curl"]

    edits = _by_id(reference, "POST", "/v1/images/edits")
    assert set(edits["content_types"]) == {"application/json", "multipart/form-data"}
    edit_fields = [field["name"] for field in edits["request_body"]["fields"]]
    assert "prompt" in edit_fields and any("image" in name for name in edit_fields)
    assert '-F "image=@./input.png"' in edits["curl"]

    chat = _by_id(reference, "POST", "/v1/chat/completions")
    assert "application/json" in chat["content_types"]
    assert chat["request_body"]["example"]["messages"][0]["role"] == "user"
    assert any("SSE" in note for note in chat["notes"])

    models = _by_id(reference, "GET", "/v1/models")
    assert models["auth"]["type"] == "api_key"
    assert "{{API_KEY}}" in models["curl"]

    task = _by_id(reference, "POST", "/api/image-tasks/edits")
    task_fields = {field["name"]: field for field in task["request_body"]["fields"]}
    assert task_fields["client_task_id"]["required"] is True
    assert set(task["content_types"]) == {"application/json", "multipart/form-data"}


def test_admin_auth_parameter_order_and_sort_docs(reference: dict) -> None:
    accounts = _by_id(reference, "GET", "/api/accounts")
    assert accounts["auth"]["type"] == "admin"
    parameter_names = [param["name"] for param in accounts["parameters"]]
    assert parameter_names[:4] == ["page", "page_size", "keyword", "search_token"]
    assert "sort" in parameter_names
    assert "authorization" not in parameter_names
    sort_param = next(param for param in accounts["parameters"] if param["name"] == "sort")
    assert "quota_asc" in sort_param["description"]
    assert "sort=quota_asc" in accounts["curl"]
    assert accounts["request_body"] is None
    assert any("sort 取值" in note for note in accounts["notes"])


def test_public_and_conditional_auth_semantics(reference: dict) -> None:
    assert _by_id(reference, "GET", "/version")["auth"]["type"] == "public"
    assert _by_id(reference, "GET", "/files/{file_path}")["auth"]["type"] == "public"
    assert _by_id(reference, "GET", "/auth/config")["auth"]["type"] == "public"
    assert _by_id(reference, "POST", "/auth/login")["auth"]["type"] == "conditional"
    assert "{{ADMIN_TOKEN}}" not in _by_id(reference, "POST", "/auth/login")["curl"]
    assert _by_id(reference, "GET", "/auth/status")["auth"]["type"] == "optional"
    assert _by_id(reference, "GET", "/metrics")["auth"]["type"] == "admin"
    messages = _by_id(reference, "POST", "/v1/messages")
    assert "x-api-key" in messages["auth"]["label"]
    assert all(param["name"] not in {"authorization", "x-api-key"} for param in messages["parameters"])
    assert _by_id(reference, "POST", "/api/image-tasks/edits")["auth"]["type"] == "identity"
    assert _by_id(reference, "GET", "/api/prompts")["auth"]["type"] == "identity"


def test_api_docs_endpoint_requires_admin_and_is_cached() -> None:
    app = FastAPI()
    app.include_router(api_docs.create_router())

    @app.get("/ping")
    def ping():
        return {"ok": True}

    with TestClient(app) as client:
        assert client.get("/api/api-docs").status_code == 401
        first = client.get("/api/api-docs", headers=HEADERS)
        assert first.status_code == 200, first.text
        payload = first.json()
        ids = {(item["method"], item["path"]) for item in payload["endpoints"]}
        assert ("GET", "/ping") in ids
        assert ("GET", "/api/api-docs") in ids
        second = client.get("/api/api-docs", headers=HEADERS)
        assert second.status_code == 200
        assert second.json()["generated_at"] == payload["generated_at"]
