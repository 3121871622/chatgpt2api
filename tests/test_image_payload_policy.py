"""Tests for the default image payload-size policy (1.9.44)."""

from io import BytesIO

from PIL import Image

from utils.image_payload_policy import (
    compress_edit_inputs,
    default_output_compression,
    default_output_format,
    resolve_output_defaults,
)
from utils.image_tokens import is_animated_image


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


def test_resolve_defaults_are_off_by_default(monkeypatch) -> None:
    """1.9.48: no output conversion unless the operator opts in."""

    for name in (
        "IMAGE_DEFAULT_OUTPUT_FORMAT",
        "IMAGE_DEFAULT_OUTPUT_COMPRESSION",
        "IMAGE_EDIT_INPUT_MAX_BYTES",
    ):
        monkeypatch.delenv(name, raising=False)
    assert default_output_format() == ""
    assert resolve_output_defaults({"prompt": "x"}) == ("", None)
    # Edit inputs are uploaded untouched by default (8K renders keep quality).
    source = _noise_png(512)
    assert compress_edit_inputs([(source, "shot.png", "image/png")]) == [
        (source, "shot.png", "image/png")
    ]


def test_resolve_defaults_can_be_enabled(monkeypatch) -> None:
    monkeypatch.setenv("IMAGE_DEFAULT_OUTPUT_FORMAT", "jpeg")
    monkeypatch.setenv("IMAGE_DEFAULT_OUTPUT_COMPRESSION", "88")
    assert resolve_output_defaults({}) == ("jpeg", 88)


def test_explicit_call_values_win(monkeypatch) -> None:
    monkeypatch.setenv("IMAGE_DEFAULT_OUTPUT_FORMAT", "jpeg")
    assert resolve_output_defaults({"output_format": "png"}) == ("png", None)
    assert resolve_output_defaults(
        {"output_format": "webp", "output_compression": 70}
    ) == ("webp", 70)
    # An empty explicit format is treated as "not chosen".
    assert resolve_output_defaults({"output_format": ""})[0] == "jpeg"


def test_invalid_default_format_falls_back_to_no_conversion(monkeypatch) -> None:
    monkeypatch.setenv("IMAGE_DEFAULT_OUTPUT_FORMAT", "avif")
    assert resolve_output_defaults({})[0] == ""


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


def _animated_gif(size: int = 32) -> bytes:
    frames = [
        Image.new("P", (size, size), color=index) for index in (0, 1, 2)
    ]
    buffer = BytesIO()
    frames[0].save(
        buffer,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=100,
        loop=0,
    )
    return buffer.getvalue()


def test_is_animated_image_detects_gif_and_static_png() -> None:
    animated = _animated_gif()
    assert is_animated_image(animated) is True
    assert is_animated_image(_small_png()) is False
    assert is_animated_image(b"") is False


def test_compress_edit_inputs_preserves_animated_gif(monkeypatch) -> None:
    """Animated uploads must never be flattened into a still JPEG."""

    monkeypatch.setenv("IMAGE_EDIT_INPUT_MAX_BYTES", "100")
    gif = _animated_gif(size=128)
    assert len(gif) > 100
    assert compress_edit_inputs([(gif, "anim.gif", "image/gif")]) == [
        (gif, "anim.gif", "image/gif")
    ]


def test_format_image_result_keeps_gif_despite_still_format_default(monkeypatch) -> None:
    """1.9.45 regression: the JPEG output default flattened Images 2.6 动图.

    The result must stay image/gif (animation intact) even when a still
    format is requested, while static images still get the compressed default.
    """

    import base64

    from services.protocol.conversation import format_image_result

    gif = _animated_gif()
    monkeypatch.setattr(
        "services.protocol.conversation.upscale_image_if_needed",
        lambda data, size: data,
    )
    monkeypatch.setattr(
        "services.protocol.conversation.save_image_bytes",
        lambda data, base_url=None, deadline_monotonic=None: "https://example.test/image.gif",
    )
    result = format_image_result(
        [{"b64_json": base64.b64encode(gif).decode("ascii")}],
        "gif test",
        "b64_json",
        output_format="jpeg",
        output_compression=88,
    )
    asset = result["data"][0]
    assert asset["mime_type"] == "image/gif"
    assert base64.b64decode(asset["b64_json"]) == gif
