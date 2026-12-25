"""Optional payload-size policy for image responses and edit inputs.

The production host sits behind a narrow international egress path: local
speedtests reach ~940 Mbps down / ~35-45 Mbps up, but a real upload to the
US-based egress proxies runs at ~1.4 Mbps, which made multi-MB edit uploads
stall until the 120 s upstream stream timeout fired.

1.9.44 defaulted every response to JPEG q88 to fit that path, but 8K renders
came back as a few hundred KB and lost quality, so 1.9.48 leaves both knobs
**off by default**: upstream bytes are returned untouched and edit inputs are
uploaded as received.  Operators who prefer the bandwidth saving can opt in
through the environment:

* IMAGE_DEFAULT_OUTPUT_FORMAT=jpeg|webp|png turns on the still-raster
  default (JPEG q88 drops a 1024x1024 photo from ~2.3 MB to ~180-300 KB;
  webp to ~80 KB).  Animated payloads are always returned as-is.
* IMAGE_EDIT_INPUT_MAX_BYTES=<bytes> turns on the oversized-edit-input
  downscale (JPEG, long edge <= IMAGE_EDIT_INPUT_MAX_EDGE).

Environment knobs:
  IMAGE_DEFAULT_OUTPUT_FORMAT       "" (default, no conversion) | jpeg | webp | png
  IMAGE_DEFAULT_OUTPUT_COMPRESSION  1-100, default 88 (only with a format)
  IMAGE_EDIT_INPUT_MAX_BYTES        default 0 (disabled)
  IMAGE_EDIT_INPUT_MAX_EDGE         default 2048
  IMAGE_EDIT_INPUT_QUALITY          default 90
"""

from __future__ import annotations

import os
from io import BytesIO
from typing import Any

from PIL import Image

from utils.image_tokens import is_animated_image

_OUTPUT_FORMATS = {"png", "jpeg", "webp"}
_DISABLED_VALUES = {"", "0", "off", "none", "false", "disabled"}


def _env_text(name: str, default: str) -> str:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return str(raw).strip()


def _env_int(name: str, default: int) -> int:
    raw = _env_text(name, "")
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def default_output_format() -> str:
    """Return the raster format applied when the caller omits one.

    Defaults to "" (no conversion): the upstream PNG/WebP bytes are returned
    untouched so large renders (8K) keep full quality.  Operators who prefer
    the bandwidth-saving default can set IMAGE_DEFAULT_OUTPUT_FORMAT=jpeg.
    """

    raw = _env_text("IMAGE_DEFAULT_OUTPUT_FORMAT", "").lower()
    if raw in _DISABLED_VALUES:
        return ""
    if raw == "jpg":
        raw = "jpeg"
    if raw not in _OUTPUT_FORMATS:
        # A broken override must not reject requests; fall back to no
        # conversion (the pre-1.9.44 behaviour) instead of failing the call.
        return ""
    return raw


def default_output_compression() -> int | None:
    """Return the quality applied together with the default format.

    Only consulted when IMAGE_DEFAULT_OUTPUT_FORMAT enables a still format;
    with the default (no conversion) this stays unused.
    """

    value = _env_int("IMAGE_DEFAULT_OUTPUT_COMPRESSION", 88)
    if value <= 0:
        return None
    return max(1, min(100, value))


def resolve_output_defaults(body: dict[str, Any]) -> tuple[str, Any]:
    """Fill the response format/quality defaults for one image request.

    Explicit caller values always win, including the legacy PNG behaviour
    (``output_format="png"`` keeps the original bytes).  Only an absent
    format is defaulted, so clients that already pass a format keep the
    exact behaviour they had before 1.9.44.
    """

    output_format = str(body.get("output_format") or "")
    output_compression = body.get("output_compression")
    if output_format:
        return output_format, output_compression
    fallback = default_output_format()
    if not fallback:
        return "", output_compression
    if output_compression is None and fallback in {"jpeg", "webp"}:
        output_compression = default_output_compression()
    return fallback, output_compression


def _to_rgb(image: Image.Image) -> Image.Image:
    if image.mode in {"RGBA", "LA"} or (
        image.mode == "P" and "transparency" in image.info
    ):
        rgba = image.convert("RGBA")
        canvas = Image.new("RGB", rgba.size, (255, 255, 255))
        canvas.paste(rgba, mask=rgba.getchannel("A"))
        return canvas
    return image.convert("RGB")


def compress_edit_inputs(
    images: list[tuple[bytes, str, str]],
) -> list[tuple[bytes, str, str]]:
    """Downscale/re-encode edit inputs that would be expensive to upload.

    Returns the same tuples for small images (identity) and a JPEG variant
    for oversized ones.  Any decode/encode failure keeps the original bytes
    so a client upload can never fail because of this optimisation.
    """

    limit = _env_int("IMAGE_EDIT_INPUT_MAX_BYTES", 0)
    if limit <= 0 or not images:
        return images
    max_edge = max(64, _env_int("IMAGE_EDIT_INPUT_MAX_EDGE", 2048))
    quality = _env_int("IMAGE_EDIT_INPUT_QUALITY", 90)
    quality = max(1, min(100, quality))

    result: list[tuple[bytes, str, str]] = []
    for data, filename, mime_type in images:
        # Animated inputs are left untouched: flattening a GIF to JPEG would
        # destroy the frames the caller asked the model to animate.
        if len(data) <= limit or is_animated_image(data):
            result.append((data, filename, mime_type))
            continue
        try:
            with Image.open(BytesIO(data)) as image:
                image.seek(0)
                rgb = _to_rgb(image)
                if max(rgb.size) > max_edge:
                    rgb.thumbnail((max_edge, max_edge), Image.LANCZOS)
                buffer = BytesIO()
                rgb.save(buffer, format="JPEG", quality=quality, optimize=True)
                encoded = buffer.getvalue()
        except Exception:
            result.append((data, filename, mime_type))
            continue
        if len(encoded) >= len(data):
            result.append((data, filename, mime_type))
            continue
        stem = (filename or "image").rsplit(".", 1)[0]
        result.append((encoded, f"{stem}.jpg", "image/jpeg"))
    return result
