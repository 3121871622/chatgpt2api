from __future__ import annotations

from io import BytesIO
from typing import Any, Iterator

from PIL import Image

from services.image_failure import image_failure
from services.protocol.conversation import (
    ConversationRequest,
    ImageGenerationError,
    collect_image_outputs,
    count_text_tokens,
    encode_images,
    stream_image_chunks,
    stream_image_outputs_with_pool,
)
from utils.image_payload_policy import compress_edit_inputs, resolve_output_defaults
from utils.image_tokens import count_image_inputs_tokens, count_image_output_items_tokens, image_usage


def _validate_image_bytes(
    items: list[tuple[bytes, str, str]],
    *,
    field: str,
) -> None:
    """Reject undecodable inputs before an account is selected.

    A corrupt upload used to fail inside the upstream upload step, so the
    request retried several accounts and surfaced as HTTP 500.  This is a
    client input error and must stay a 400 without switching accounts.
    """
    for item in items:
        data = item[0] if isinstance(item, tuple) and item else b""
        try:
            with Image.open(BytesIO(data)) as image:
                image.verify()
        except Exception as exc:
            # Pillow raises plugin-specific types for broken payloads: OSError
            # for truncated files, ValueError for bad modes, but a corrupt PNG
            # chunk checksum arrives as SyntaxError("broken PNG file ...").
            # Catching only the first group let that one escape as a 500, so
            # keep the catch-all: every decode failure here is client input.
            raise ImageGenerationError(
                f"{field} is not a supported image file",
                failure=image_failure(
                    "invalid_image_input",
                    raw_detail=f"{field} cannot be decoded: {exc}",
                ),
            ) from exc


def _composite_mask(
    images: list[tuple[bytes, str, str]],
    masks: list[tuple[bytes, str, str]],
) -> list[tuple[bytes, str, str]]:
    """将 mask 的 alpha 通道合成到图片中，标识需要编辑的区域。
    
    mask 的透明区域（低 alpha）= 需要编辑的区域，
    mask 的不透明区域（高 alpha）= 保留的区域。
    如果无 mask 则返回原图。
    """
    if not masks:
        return images
    result: list[tuple[bytes, str, str]] = []
    for i, (data, filename, mime_type) in enumerate(images):
        mask_data = masks[i][0] if i < len(masks) else masks[-1][0]
        try:
            img = Image.open(BytesIO(data)).convert("RGBA")
            mask_img = Image.open(BytesIO(mask_data))
            if mask_img.mode == "RGBA":
                alpha = mask_img.split()[3]
            elif mask_img.mode == "L":
                alpha = mask_img
            else:
                alpha = mask_img.convert("L")
            alpha = alpha.resize(img.size, Image.LANCZOS)
            img.putalpha(alpha)
            buf = BytesIO()
            img.save(buf, format="PNG")
        except Exception as exc:
            # ``verify()`` is a shallow container check for several plugins, so
            # a payload that survives validation can still explode here while
            # the pixels are decoded.  Keep it a client error instead of a 500.
            raise ImageGenerationError(
                "image or mask is not a supported image file",
                failure=image_failure(
                    "invalid_image_input",
                    raw_detail=f"cannot decode image/mask: {exc}",
                ),
            ) from exc
        result.append((buf.getvalue(), filename, "image/png"))
    return result


def handle(body: dict[str, Any]) -> dict[str, Any] | Iterator[dict[str, Any]]:
    prompt = str(body.get("prompt") or "")
    images = body.get("images") or []
    masks = body.get("mask") or []
    if not images:
        raise ImageGenerationError(
            "image is required",
            failure=image_failure("invalid_image_input"),
        )
    _validate_image_bytes(images, field="image")
    if masks:
        _validate_image_bytes(masks, field="mask")
    images = _composite_mask(images, masks)
    # Oversized inputs are downscaled/re-encoded before the upstream upload:
    # the production host's egress to the US proxies runs at ~1.4 Mbps, so a
    # multi-MB edit body stalled until the 120 s upstream stream timeout.
    images = compress_edit_inputs(images)
    model = str(body.get("model") or "gpt-image-2")
    n = int(body.get("n") or 1)
    size = body.get("size")
    quality = str(body.get("quality") or "auto")
    response_format = str(body.get("response_format") or "b64_json")
    # Same compressed-raster default as /v1/images/generations; an explicit
    # caller format/quality always wins.
    output_format, output_compression = resolve_output_defaults(body)
    base_url = str(body.get("base_url") or "") or None
    progress_callback = body.get("progress_callback")
    encoded_images = encode_images(images)
    if not encoded_images:
        raise ImageGenerationError(
            "image is required",
            failure=image_failure("invalid_image_input"),
        )
    outputs = stream_image_outputs_with_pool(ConversationRequest(
        prompt=prompt,
        model=model,
        n=n,
        size=size,
        quality=quality,
        response_format=response_format,
        output_format=output_format,
        output_compression=output_compression,
        base_url=base_url,
        images=encoded_images,
        message_as_error=True,
        progress_callback=progress_callback,
        call_id=str(body.get("_call_id") or ""),
        trace_image_perf=bool(body.get("_trace_image_perf")),
    ))
    if body.get("stream"):
        input_text_tokens = count_text_tokens(prompt, model)
        input_image_tokens = count_image_inputs_tokens(images, model)
        return stream_image_chunks(
            outputs,
            event_prefix="image_edit",
            partial_images=body.get("partial_images"),
            usage_builder=lambda data: image_usage(
                input_text_tokens=input_text_tokens,
                input_image_tokens=input_image_tokens,
                output_tokens=count_image_output_items_tokens(data, size, quality),
            ),
        )
    result = collect_image_outputs(outputs, result_callback=body.get("_image_result_callback"))
    result["usage"] = image_usage(
        input_text_tokens=count_text_tokens(prompt, model),
        input_image_tokens=count_image_inputs_tokens(images, model),
        output_tokens=count_image_output_items_tokens(result.get("data"), size, quality),
    )
    return result
