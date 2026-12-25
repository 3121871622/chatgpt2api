import base64
import io

from PIL import Image

from services.openai_backend_api import OpenAIBackendAPI


def _png_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (64, 64), color="white").save(buffer, format="PNG")
    return buffer.getvalue()


def test_short_base64_png_is_not_treated_as_a_path() -> None:
    raw = _png_bytes()
    encoded = base64.b64encode(raw).decode("ascii")
    assert len(encoded) < 512
    backend = object.__new__(OpenAIBackendAPI)
    assert backend._decode_image_base64(encoded) == raw


def test_local_image_path_still_supported(tmp_path) -> None:
    raw = _png_bytes()
    path = tmp_path / "input.png"
    path.write_bytes(raw)
    backend = object.__new__(OpenAIBackendAPI)
    assert backend._decode_image_base64(str(path)) == raw
