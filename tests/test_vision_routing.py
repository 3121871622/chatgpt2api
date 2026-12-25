from __future__ import annotations

from utils.helper import chat_has_image_input, is_image_chat_request

IMAGE_DATA = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="


def _vision_body(model: str = "gpt-6", modalities=None) -> dict:
    body = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "What is in this image?"},
                    {"type": "image_url", "image_url": {"url": IMAGE_DATA}},
                ],
            }
        ],
    }
    if modalities is not None:
        body["modalities"] = modalities
    return body


def test_vision_with_modalities_is_not_image_generation() -> None:
    body = _vision_body(modalities=["text", "image"])
    assert chat_has_image_input(body) is True
    assert is_image_chat_request(body) is False


def test_modalities_image_without_input_still_generates() -> None:
    body = {
        "model": "auto",
        "modalities": ["text", "image"],
        "messages": [{"role": "user", "content": "draw a red square"}],
    }
    assert chat_has_image_input(body) is False
    assert is_image_chat_request(body) is True


def test_image_model_with_image_input_still_edits() -> None:
    body = _vision_body(model="gpt-image-2")
    assert is_image_chat_request(body) is True


def test_text_model_without_modalities_is_text() -> None:
    body = _vision_body()
    assert is_image_chat_request(body) is False


def test_string_content_has_no_image_input() -> None:
    body = {"model": "gpt-6", "messages": [{"role": "user", "content": "hello"}]}
    assert chat_has_image_input(body) is False
    assert is_image_chat_request(body) is False
