"""Tests for the default image payload-size policy (1.9.44)."""

from io import BytesIO

from PIL import Image

from utils.image_payload_policy import (
    compress_edit_inputs,
    default_output_compression,
    default_output_format,
    resolve_output_defaults,
)


def _noise_png(size: int = 1024) -> bytes:
    # Random pixels defeat PNG compression, mirroring a real screenshot-sized
    # edit upload that is expensive to push through the narrow uplink.
    import os

    image = Image.frombytes("RGB", (size, size), os.urandom(size * size * 3))
    buffer = BytesIO()
    image.save(buffer, format="PNG", compress_level=1)
    return buffer.getvalue()


def _small_png(size: int = 8) -> bytes:
    image = Image.new("RGBA", (size, size), (37, 99, 235, 255))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_resolve_defaults_fills_jpeg(monkeypatch) -> None:
    monkeypatch.setenv("IMAGE_DEFAULT_OUTPUT_FORMAT", "jpeg")
    monkeypatch.setenv("IMAGE_DEFAULT_OUTPUT_COMPRESSION", "88")
    assert resolve_output_defaults({}) == ("jpeg", 88)


def test_resolve_defaults_defaults_to_jpeg_without_env(monkeypatch) -> None:
    monkeypatch.delenv("IMAGE_DEFAULT_OUTPUT_FORMAT", raising=False)
    monkeypatch.delenv("IMAGE_DEFAULT_OUTPUT_COMPRESSION", raising=False)
    assert default_output_format() == "jpeg"
    assert default_output_compression() == 88
    assert resolve_output_defaults({"prompt": "x"}) == ("jpeg", 88)


def test_explicit_call_values_win(monkeypatch) -> None:
    monkeypatch.setenv("IMAGE_DEFAULT_OUTPUT_FORMAT", "jpeg")
    assert resolve_output_defaults({"output_format": "png"}) == ("png", None)
    assert resolve_output_defaults(
        {"output_format": "webp", "output_compression": 70}
    ) == ("webp", 70)
    # An empty explicit format is treated as "not chosen", same as the
    # pre-1.9.44 handlers did.
    assert resolve_output_defaults({"output_format": ""})[0] == "jpeg"


def test_defaults_can_be_disabled(monkeypatch) -> None:
    monkeypatch.setenv("IMAGE_DEFAULT_OUTPUT_FORMAT", "")
    assert resolve_output_defaults({"prompt": "x"}) == ("", None)


def test_invalid_default_format_falls_back_to_jpeg(monkeypatch) -> None:
    monkeypatch.setenv("IMAGE_DEFAULT_OUTPUT_FORMAT", "avif")
    assert resolve_output_defaults({})[0] == "jpeg"


def test_compress_edit_inputs_shrinks_oversized_png(monkeypatch) -> None:
    monkeypatch.setenv("IMAGE_EDIT_INPUT_MAX_BYTES", "500")
    monkeypatch.setenv("IMAGE_EDIT_INPUT_MAX_EDGE", "512")
    source = _noise_png(1024)
    assert len(source) > 500
    [(data, filename, mime_type)] = compress_edit_inputs(
        [(source, "shot.png", "image/png")]
    )
    assert len(data) < len(source)
    assert mime_type == "image/jpeg"
    assert filename == "shot.jpg"
    with Image.open(BytesIO(data)) as image:
        assert max(image.size) <= 512


def test_compress_edit_inputs_keeps_small_bytes(monkeypatch) -> None:
    monkeypatch.setenv("IMAGE_EDIT_INPUT_MAX_BYTES", "900000")
    source = _small_png()
    assert compress_edit_inputs([(source, "a.png", "image/png")]) == [
        (source, "a.png", "image/png")
    ]


def test_compress_edit_inputs_disabled(monkeypatch) -> None:
    monkeypatch.setenv("IMAGE_EDIT_INPUT_MAX_BYTES", "0")
    source = _noise_png(256)
    assert compress_edit_inputs([(source, "b.png", "image/png")]) == [
        (source, "b.png", "image/png")
    ]
