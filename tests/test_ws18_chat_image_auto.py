"""WS18: chat-completions image auto model routing.

``POST /v1/chat/completions`` reuses the ``model`` field for text and image
turns. OpenAI-compatible clients ask for an image with ``auto`` (or a text
model such as ``gpt-6``) plus ``modalities: ["text", "image"]``; the image
branch used to forward that chat model into the image pool and answered
``400 unsupported image model``.

These tests pin the routing contract:

* ``auto`` / text model + modalities image without input images generates with
  the default image model ``gpt-image-2`` (buffered and streaming);
* a request that already carries an ``image_url`` stays on the vision text path
  and never reaches the image pool;
* an explicit image model is never rewritten, including edit requests.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any, Iterator

import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from services.protocol import openai_v1_chat_complete as chat
from services.protocol.chat_completion_cache import chat_completion_cache
from services.protocol.conversation import ConversationRequest, ImageOutput
from utils.helper import is_image_chat_request

TOKEN = "test-auth-key"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}

# 1x1 PNG as a data URL: the vision tests must never fetch a remote image.
IMAGE_DATA = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


class _StubBackend:
    """Minimal text backend: log projection only needs an email."""

    account_email = "ws18@example.com"


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def _isolated_chat_cache() -> Iterator[None]:
    """The text path caches responses; a cache hit would hide the routing."""

    chat_completion_cache.clear()
    yield
    chat_completion_cache.clear()


@pytest.fixture()
def image_pool(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Record the ConversationRequest each image call would send upstream."""

    requests: list[ConversationRequest] = []

    def fake_stream_image_outputs_with_pool(request: ConversationRequest) -> Iterator[ImageOutput]:
        requests.append(request)
        yield ImageOutput(
            kind="result",
            model=request.model,
            index=0,
            total=request.n,
            data=[{"b64_json": "aGVsbG8="}],
        )

    monkeypatch.setattr(chat, "stream_image_outputs_with_pool", fake_stream_image_outputs_with_pool)
    return SimpleNamespace(requests=requests)


@pytest.fixture()
def text_upstream(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Record text turns instead of calling ChatGPT Web."""

    requests: list[ConversationRequest] = []

    def fake_stream_text_deltas(backend: object, request: ConversationRequest) -> Iterator[str]:
        requests.append(request)
        return iter(["vision text reply"])

    monkeypatch.setattr(chat, "stream_text_deltas", fake_stream_text_deltas)
    monkeypatch.setattr(chat, "text_backend", _StubBackend)
    return SimpleNamespace(requests=requests)


def _generation_body(model: str) -> dict[str, Any]:
    return {
        "model": model,
        "modalities": ["text", "image"],
        "messages": [{"role": "user", "content": "draw a red square"}],
    }


def _vision_body(model: str) -> dict[str, Any]:
    return {
        "model": model,
        "modalities": ["text", "image"],
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "what is in this image?"},
                    {"type": "image_url", "image_url": {"url": IMAGE_DATA}},
                ],
            }
        ],
    }


def _sse_payloads(response: Any) -> list[dict[str, Any]]:
    payloads: list[dict[str, Any]] = []
    for block in response.text.split("\n\n"):
        lines = [line for line in block.splitlines() if line.startswith("data: ")]
        if not lines:
            continue
        raw = "\n".join(line[len("data: "):] for line in lines)
        if not raw.strip() or raw.strip() == "[DONE]":
            continue
        payloads.append(json.loads(raw))
    return payloads


def _assert_default_generation(client: TestClient, image_pool: SimpleNamespace, model: str) -> None:
    response = client.post("/v1/chat/completions", headers=HEADERS, json=_generation_body(model))

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["object"] == "chat.completion"
    assert payload["model"] == "gpt-image-2"
    assert payload["choices"][0]["message"]["content"].startswith("![image_1]")
    assert [request.model for request in image_pool.requests] == ["gpt-image-2"]
    assert image_pool.requests[0].n == 1


def test_auto_with_modalities_image_uses_default_image_model(
    client: TestClient, image_pool: SimpleNamespace
) -> None:
    _assert_default_generation(client, image_pool, "auto")


def test_text_model_with_modalities_image_uses_default_image_model(
    client: TestClient, image_pool: SimpleNamespace
) -> None:
    _assert_default_generation(client, image_pool, "gpt-6")


@pytest.mark.parametrize("model", ["auto", "gpt-6"])
def test_streaming_chat_image_uses_default_image_model(
    client: TestClient, image_pool: SimpleNamespace, model: str
) -> None:
    body = {**_generation_body(model), "stream": True}
    response = client.post("/v1/chat/completions", headers=HEADERS, json=body)

    assert response.status_code == 200, response.text
    chunks = _sse_payloads(response)
    assert chunks
    assert {chunk["model"] for chunk in chunks} == {"gpt-image-2"}
    assert chunks[-1]["choices"][0]["finish_reason"] == "stop"
    assert "![image_1]" in chat.collect_chat_content(chunks)
    assert [request.model for request in image_pool.requests] == ["gpt-image-2"]


@pytest.mark.parametrize("model", ["auto", "gpt-6"])
def test_image_url_with_modalities_image_stays_on_vision_text(
    client: TestClient,
    image_pool: SimpleNamespace,
    text_upstream: SimpleNamespace,
    model: str,
) -> None:
    body = _vision_body(model)
    assert is_image_chat_request(body) is False

    response = client.post("/v1/chat/completions", headers=HEADERS, json=body)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["object"] == "chat.completion"
    assert payload["choices"][0]["message"]["content"] == "vision text reply"
    assert image_pool.requests == [], "a request with an input image must not generate"
    assert len(text_upstream.requests) == 1
    sent = text_upstream.requests[0]
    assert sent.model == model
    image_parts = [
        part
        for message in sent.messages or []
        if isinstance(message.get("content"), list)
        for part in message["content"]
        if isinstance(part, dict) and part.get("type") == "image"
    ]
    assert image_parts, "the attached image must reach the vision text path"


@pytest.mark.parametrize("model", ["gpt-image-2", "gpt-image-2.5", "plus-codex-gpt-image-2"])
def test_explicit_image_model_is_not_rewritten(image_pool: SimpleNamespace, model: str) -> None:
    # api/ai.py keeps image models off the chat endpoint; the protocol image
    # branch itself must still preserve an explicit image model.
    response = chat.image_chat_response(_generation_body(model))

    assert [request.model for request in image_pool.requests] == [model]
    assert response["model"] == model


def test_explicit_image_model_with_input_image_keeps_edit_model(
    image_pool: SimpleNamespace,
) -> None:
    response = chat.image_chat_response(_vision_body("gpt-image-2"))

    assert response["model"] == "gpt-image-2"
    assert [request.model for request in image_pool.requests] == ["gpt-image-2"]
    assert image_pool.requests[0].images, "the input image must be forwarded as edit input"
