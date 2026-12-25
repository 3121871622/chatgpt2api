"""Static, CMS-free model detail metadata for the user pricing page (1.9.91).

The values mirror the information new-api's pricing page exposes: vendor,
description, tags, supported endpoint types and context window.  They are
presentation metadata only; billing still comes from portal_model_prices.
"""
from __future__ import annotations

from typing import Any


def _detail(
    display_name: str,
    vendor: str,
    description: str,
    *,
    tags: list[str],
    endpoints: list[str],
    context: str = "",
    kind: str = "chat",
) -> dict[str, Any]:
    return {
        "display_name": display_name,
        "vendor": vendor,
        "description": description,
        "tags": tags,
        "endpoint_types": endpoints,
        "context_length": context,
        "kind": kind,
    }


_IMAGE_TAGS = ["图像生成", "图生图", "多轮编辑", "参考图"]
_IMAGE_ENDPOINTS = ["openai-image"]
_DEFAULTS: dict[str, dict[str, Any]] = {
    "auto": _detail(
        "自动路由",
        "DeepSeek Harness",
        "按可用渠道与健康状态自动选择模型，适合不想指定具体模型时使用。",
        tags=["自动", "路由", "均衡"],
        endpoints=["openai-chat"],
    ),
    "gpt-6": _detail(
        "GPT-6",
        "OpenAI",
        "通用对话模型，适合聊天、写作、代码和复杂任务推理。",
        tags=["对话", "推理", "代码", "工具调用"],
        endpoints=["openai-chat"],
        context="272K",
    ),
    "codex-gpt-image-2": _detail(
        "Codex GPT Image 2",
        "OpenAI",
        "面向 Codex 场景的 GPT Image 2 图像生成与编辑模型。",
        tags=_IMAGE_TAGS,
        endpoints=_IMAGE_ENDPOINTS,
        context="参考图",
        kind="image",
    ),
    "plus-codex-gpt-image-2": _detail(
        "Plus Codex GPT Image 2",
        "OpenAI",
        "Plus 渠道的 Codex GPT Image 2 图像模型，支持高质量图像生成与编辑。",
        tags=_IMAGE_TAGS,
        endpoints=_IMAGE_ENDPOINTS,
        context="参考图",
        kind="image",
    ),
    "gpt-image-2": _detail(
        "GPT Image 2",
        "OpenAI",
        "经典图像生成与编辑模型，支持文生图、参考图生成和局部遮罩编辑。",
        tags=_IMAGE_TAGS,
        endpoints=_IMAGE_ENDPOINTS,
        context="参考图",
        kind="image",
    ),
    "gpt-image-2.5": _detail(
        "GPT Image 2.5",
        "OpenAI",
        "2.5 版图像模型，适合高质量插画、产品图和视觉设计。",
        tags=_IMAGE_TAGS + ["高画质"],
        endpoints=_IMAGE_ENDPOINTS,
        context="参考图",
        kind="image",
    ),
    "gpt-image-2.5-flare": _detail(
        "GPT Image 2.5 Flare",
        "OpenAI",
        "GPT Image 2.5 的 Flare 版本，面向更快的图像生成与编辑。",
        tags=_IMAGE_TAGS + ["快速"],
        endpoints=_IMAGE_ENDPOINTS,
        context="参考图",
        kind="image",
    ),
    "gpt-image-2.5-sunburst": _detail(
        "GPT Image 2.5 Sunburst",
        "OpenAI",
        "GPT Image 2.5 的 Sunburst 版本，适合海报、视觉创意和风格化图片。",
        tags=_IMAGE_TAGS + ["风格化"],
        endpoints=_IMAGE_ENDPOINTS,
        context="参考图",
        kind="image",
    ),
    "gpt-image-2.6": _detail(
        "GPT Image 2.6",
        "OpenAI",
        "2.6 版图像模型，支持更精细的提示词理解和图像编辑。",
        tags=_IMAGE_TAGS + ["高画质"],
        endpoints=_IMAGE_ENDPOINTS,
        context="参考图",
        kind="image",
    ),
    "gpt-image-2.6-flare": _detail(
        "GPT Image 2.6 Flare",
        "OpenAI",
        "GPT Image 2.6 的 Flare 版本，速度优先，适合批量创意出图。",
        tags=_IMAGE_TAGS + ["快速"],
        endpoints=_IMAGE_ENDPOINTS,
        context="参考图",
        kind="image",
    ),
    "gpt-image-2.6-sunburst": _detail(
        "GPT Image 2.6 Sunburst",
        "OpenAI",
        "GPT Image 2.6 的 Sunburst 版本，适合高表现力的摄影和设计风格图片。",
        tags=_IMAGE_TAGS + ["风格化"],
        endpoints=_IMAGE_ENDPOINTS,
        context="参考图",
        kind="image",
    ),
}


def model_detail(model: object) -> dict[str, Any]:
    key = str(model or "").strip()
    found = _DEFAULTS.get(key.lower()) or _DEFAULTS.get(key)
    if found:
        return {**found, "tags": list(found["tags"]), "endpoint_types": list(found["endpoint_types"])}
    is_image = any(word in key.lower() for word in ("image", "dall", "flux", "imagen", "seedream"))
    return _detail(
        key or "未知模型",
        "站点模型",
        "该模型由站点提供，具体能力与计费说明以模型价格和调用账单为准。",
        tags=["图像模型"] if is_image else ["通用模型"],
        endpoints=["openai-image"] if is_image else ["openai-chat"],
        kind="image" if is_image else "chat",
    )


def all_model_details() -> dict[str, dict[str, Any]]:
    return {model: model_detail(model) for model in _DEFAULTS}
