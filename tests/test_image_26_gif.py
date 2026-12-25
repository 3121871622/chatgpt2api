import base64
import io

from PIL import Image

from services.config import config
from services.image_storage_service import image_storage_service
from services.image_upscale_service import upscale_image_if_needed
from services.protocol.conversation import build_image_prompt, format_image_result
from utils.image_tokens import image_extension_for_mime, image_mime_type
from utils.helper import is_supported_image_model, split_image_model


def _gif_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("P", (2, 2), color=0).save(buffer, format="GIF")
    return buffer.getvalue()


def test_images_26_models_are_supported():
    for model in ("gpt-image-2.6", "gpt-image-2.6-flare", "gpt-image-2.6-sunburst"):
        assert is_supported_image_model(model)
        assert split_image_model(model) == (None, model)


def test_gif_prompt_adds_direct_generation_directive():
    prompt = build_image_prompt("做一个红色圆球上下跳动的 GIF 动图", "512x512", "low")
    assert "GIF 动图请求" in prompt
    assert "不要向用户提问" in prompt
    assert "ImagegenAskUserInput" in prompt
    assert "输出图片尺寸为 512x512。" in prompt


def test_static_prompt_does_not_add_gif_directive():
    prompt = build_image_prompt("一只坐在窗台上的橘猫，写实摄影", "1024x1024", "low")
    assert "GIF 动图请求" not in prompt
    assert "ImagegenAskUserInput" not in prompt


def test_image_mime_detection_and_extension():
    gif = _gif_bytes()
    assert image_mime_type(gif) == "image/gif"
    assert image_extension_for_mime("image/gif") == "gif"
    png = io.BytesIO()
    Image.new("RGB", (2, 2), color="white").save(png, format="PNG")
    assert image_mime_type(png.getvalue()) == "image/png"
    assert image_extension_for_mime("image/png") == "png"


def test_gif_storage_path_uses_gif_extension():
    assert image_storage_service.make_relative_path(_gif_bytes()).endswith(".gif")


def test_gif_is_not_upscaled(monkeypatch):
    gif = _gif_bytes()
    monkeypatch.setattr(
        type(config),
        "image_upscale_enabled",
        property(lambda self: True),
    )
    assert upscale_image_if_needed(gif, "2048x2048") == gif


def test_format_image_result_reports_gif_mime(monkeypatch):
    gif = _gif_bytes()
    monkeypatch.setattr("services.protocol.conversation.upscale_image_if_needed", lambda data, size: data)
    monkeypatch.setattr(
        "services.protocol.conversation.save_image_bytes",
        lambda data, base_url=None, deadline_monotonic=None: "https://example.test/image.gif",
    )
    result = format_image_result(
        [{"b64_json": base64.b64encode(gif).decode("ascii")}],
        "gif test",
        "b64_json",
    )
    asset = result["data"][0]
    assert asset["mime_type"] == "image/gif"
    assert base64.b64decode(asset["b64_json"]) == gif


def test_format_image_result_keeps_gif_when_still_format_requested(monkeypatch):
    """1.9.45 regression: the 1.9.44 default output_format=jpeg flattened 动图.

    The still-raster default must never re-encode an animated GIF, otherwise
    Images 2.6 GIF turns come back as a single-frame JPEG.
    """

    gif = _gif_bytes()
    monkeypatch.setattr("services.protocol.conversation.upscale_image_if_needed", lambda data, size: data)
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


def test_gif_cover_png_is_not_returned_or_saved(monkeypatch):
    gif = _gif_bytes()
    png_buffer = io.BytesIO()
    Image.new("RGB", (4, 4), color="white").save(png_buffer, format="PNG")
    png = png_buffer.getvalue()
    saved: list[bytes] = []

    def fake_save(data, base_url=None, deadline_monotonic=None):
        saved.append(data)
        return f"https://example.test/{len(saved)}.gif"

    monkeypatch.setattr("services.protocol.conversation.upscale_image_if_needed", lambda data, size: data)
    monkeypatch.setattr("services.protocol.conversation.save_image_bytes", fake_save)
    result = format_image_result(
        [
            {"b64_json": base64.b64encode(gif).decode("ascii")},
            {"b64_json": base64.b64encode(png).decode("ascii")},
        ],
        "gif with cover",
        "b64_json",
    )
    assert len(result["data"]) == 1
    assert result["data"][0]["mime_type"] == "image/gif"
    assert saved == [gif]
