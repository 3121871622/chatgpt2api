import struct
from io import BytesIO

import pytest
from PIL import Image

from services.image_failure import ImageFailure
from services.protocol.conversation import ImageGenerationError
from services.protocol.openai_v1_image_edit import handle


def _valid_png() -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (64, 64), (200, 30, 30)).save(buffer, format="PNG")
    return buffer.getvalue()


def _png_with_broken_idat_crc() -> bytes:
    """Return a PNG that opens fine but whose first IDAT chunk checksum is bad.

    Pillow reports this as ``SyntaxError("broken PNG file (bad header checksum
    in b'IDAT')")`` from ``verify()`` - a type the old validation did not catch,
    so the request surfaced as HTTP 500 / internal_error instead of a 400.
    """
    payload = bytearray(_valid_png())
    position = 8
    while position < len(payload):
        length = struct.unpack(">I", payload[position:position + 4])[0]
        chunk_type = payload[position + 4:position + 8]
        if chunk_type == b"IDAT":
            payload[position + 8 + length] ^= 0xFF  # corrupt the chunk CRC
            return bytes(payload)
        position += 12 + length
    raise AssertionError("generated PNG has no IDAT chunk")


def test_invalid_image_is_rejected_before_account_selection():
    with pytest.raises(ImageGenerationError) as error:
        handle({"prompt": "edit this", "images": [(b"not-an-image", "x.png", "image/png")]})
    failure = error.value.failure
    assert isinstance(failure, ImageFailure)
    assert failure.code == "invalid_image_input"
    assert failure.status_code == 400


def test_invalid_mask_is_rejected_before_account_selection():
    with pytest.raises(ImageGenerationError) as error:
        handle({
            "prompt": "edit this",
            "images": [(b"not-an-image", "x.png", "image/png")],
            "mask": [(b"also-not-an-image", "mask.png", "image/png")],
        })
    assert error.value.failure.code == "invalid_image_input"


def test_corrupt_png_checksum_stays_a_client_error():
    with pytest.raises(ImageGenerationError) as error:
        handle({
            "prompt": "edit this",
            "images": [(_png_with_broken_idat_crc(), "broken.png", "image/png")],
        })
    failure = error.value.failure
    assert failure.code == "invalid_image_input"
    assert failure.status_code == 400


def test_corrupt_mask_checksum_stays_a_client_error():
    with pytest.raises(ImageGenerationError) as error:
        handle({
            "prompt": "edit this",
            "images": [(_valid_png(), "ok.png", "image/png")],
            "mask": [(_png_with_broken_idat_crc(), "broken-mask.png", "image/png")],
        })
    failure = error.value.failure
    assert failure.code == "invalid_image_input"
    assert failure.status_code == 400
