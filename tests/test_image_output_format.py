from io import BytesIO

import pytest
from PIL import Image

from utils.image_tokens import (
    convert_image_output,
    image_mime_type,
    normalize_output_compression,
    normalize_output_format,
)


def _png(color=(37, 99, 235, 255)) -> bytes:
    image = Image.new("RGBA", (8, 8), color)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_normalize_output_format() -> None:
    assert normalize_output_format(None) == ""
    assert normalize_output_format("JPG") == "jpeg"
    assert normalize_output_format("webp") == "webp"
    with pytest.raises(ValueError):
        normalize_output_format("svg")


def test_normalize_output_compression() -> None:
    assert normalize_output_compression(None) is None
    assert normalize_output_compression("80") == 80
    with pytest.raises(ValueError):
        normalize_output_compression(101)


def test_convert_png_to_jpeg_and_webp() -> None:
    source = _png()
    jpeg = convert_image_output(source, "jpeg", 70)
    assert image_mime_type(jpeg) == "image/jpeg"
    webp = convert_image_output(source, "webp", 70)
    assert image_mime_type(webp) == "image/webp"


def test_no_output_format_preserves_original_bytes() -> None:
    source = _png()
    assert convert_image_output(source, "") == source
