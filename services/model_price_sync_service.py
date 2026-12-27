"""Model price / description sync — LiteLLM + models.dev (admin preview first).

MVP contract
============
* ``preview`` is strictly read-only.  It fetches a public source (with a short
  in-process TTL cache), normalises the rows, matches them to the models the
  site already knows, and returns candidate suggestions.  Nothing is written.
* ``apply`` only writes models that were explicitly selected from a preview
  run, requires ``confirm=True`` and never runs implicitly.  Existing local
  prices / model profiles are treated as manual-locked: they are skipped
  unless the request carries ``override_manual=True``.
* USD -> CNY conversion is explicit: the effective ``fx_rate`` (CNY per USD)
  and ``markup_bp`` (10000 = no markup) are echoed in every preview.  They
  come from the request, else from ``MODEL_PRICE_SYNC_USD_CNY`` /
  ``MODEL_PRICE_SYNC_MARKUP_BP``, else from the documented defaults below.
* No API allows the caller to choose a fetch URL; source URLs are constants /
  environment configuration only.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Iterable, Mapping
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from typing import Any
from urllib.parse import urlsplit

from utils.log import logger
from utils.timezone import beijing_now_str

LITELLM_SOURCE = "litellm"
MODELS_DEV_SOURCE = "models.dev"
SUPPORTED_SOURCES = (LITELLM_SOURCE, MODELS_DEV_SOURCE)

DEFAULT_LITELLM_URL = (
    "https://raw.githubusercontent.com/BerriAI/litellm/main/"
    "model_prices_and_context_window.json"
)
DEFAULT_MODELS_DEV_URL = "https://models.dev/api.json"

# Documented, transparent defaults.  The 7.3 rate mirrors the reference
# deployment's usd_exchange_rate snapshot; it is only a default, the preview
# echoes the rate and the UI can pass its own before applying.
DEFAULT_USD_CNY_RATE = 7.3
DEFAULT_MARKUP_BP = 10000
DEFAULT_TIMEOUT_SECONDS = 25.0
DEFAULT_MAX_BYTES = 20 * 1024 * 1024
DEFAULT_CACHE_TTL_SECONDS = 300
DEFAULT_RUN_TTL_SECONDS = 1800
DEFAULT_MAX_RUNS = 20

MAX_FX_RATE = 100.0
MAX_MARKUP_BP = 100_000
MAX_DESCRIPTION_CHARS = 10000

_TIER_KEY_MARKERS = (
    "_above_",
    "_batches",
    "_batch",
    "_priority",
    "_flex",
    "_ultrafast",
    "_decisions",
    "_balanced",
)
_DEPRECATION_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ModelPriceSyncError(ValueError):
    """A validation / fetch / preview error whose text is safe to show an admin."""


def _env_text(name: str, default: str) -> str:
    raw = os.environ.get(name)
    return raw.strip() if raw is not None and raw.strip() else default


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if math.isfinite(value) and value > 0 else default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value >= 0 else default


def _json_dict(raw: object) -> dict[str, Any]:
    if isinstance(raw, Mapping):
        return dict(raw)
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            return {}
        return dict(parsed) if isinstance(parsed, Mapping) else {}
    return {}


def _load_aliases() -> dict[str, str]:
    """Manual ``{local_model: source_model_id}`` aliases from the environment."""
    raw = _json_dict(os.environ.get("MODEL_PRICE_SYNC_ALIASES", ""))
    out: dict[str, str] = {}
    for local, source in raw.items():
        local_key = str(local or "").strip()
        source_key = str(source or "").strip()
        if local_key and source_key:
            out[local_key] = source_key
    return out


def _now() -> str:
    return beijing_now_str()


def _positive_number(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number < 0:
        return None
    return number


def _ceil_cents(value: Decimal) -> int:
    return int(value.to_integral_value(rounding=ROUND_CEILING))


def convert_usd_to_cents(
    usd_per_unit: float, unit: str, fx_rate: float, markup_bp: int = DEFAULT_MARKUP_BP
) -> int:
    """Convert a source USD price into our integer CNY-cent price.

    ``usd_per_unit`` is expressed in the same unit as our ``unit``:
    token = USD per 1M tokens, image = USD per delivered image,
    video = USD per video, video_second = USD per second.
    The conversion is rounded UP (never undercharge).
    """
    if unit not in ("token", "image", "video", "video_second"):
        raise ModelPriceSyncError(f"不支持的计价单位：{unit}")
    if not math.isfinite(fx_rate) or fx_rate <= 0:
        raise ModelPriceSyncError("汇率必须是大于 0 的数字")
    if markup_bp < 0 or markup_bp > MAX_MARKUP_BP:
        raise ModelPriceSyncError("加价率超出范围")
    try:
        usd = Decimal(str(usd_per_unit))
        fx = Decimal(str(fx_rate))
        mark = Decimal(int(markup_bp)) / Decimal(10000)
    except (InvalidOperation, ValueError) as exc:
        raise ModelPriceSyncError("价格换算参数无效") from exc
    if usd < 0:
        raise ModelPriceSyncError("USD 价格不能为负数")
    return _ceil_cents(usd * fx * mark * Decimal(100))


def _unit_label(unit: str) -> str:
    return {
        "token": "1M tokens",
        "image": "张",
        "video": "个视频",
        "video_second": "秒",
    }.get(unit, unit)


def _usd_label(usd: float, basis: str) -> str:
    if basis == "usd_per_1m_input":
        return f"input ${usd:g}/1M tokens"
    if basis == "usd_per_image":
        return f"${usd:g}/张"
    if basis == "usd_per_second":
        return f"${usd:g}/秒"
    if basis == "usd_per_video":
        return f"${usd:g}/个视频"
    return f"${usd:g}"


# ---------------------------------------------------------------------------
# HTTP fetch (small, dependency-free; testable through an injected fetcher)
# ---------------------------------------------------------------------------

def http_fetch_bytes(
    url: str, *, timeout: float, max_bytes: int
) -> tuple[bytes, dict[str, str]]:
    """GET a JSON source with timeout and a hard response-size limit."""
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ModelPriceSyncError("数据源地址必须是 http(s) 完整 URL")
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "qingmeng-model-price-sync/1.0",
            "Accept": "application/json,text/plain,*/*",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            headers = {str(k).lower(): str(v) for k, v in response.headers.items()}
            length = headers.get("content-length")
            if length and length.isdigit() and int(length) > max_bytes:
                raise ModelPriceSyncError(
                    f"数据源响应过大（Content-Length={length}，上限 {max_bytes} 字节）"
                )
            data = response.read(max_bytes + 1)
    except ModelPriceSyncError:
        raise
    except urllib.error.HTTPError as exc:
        raise ModelPriceSyncError(f"拉取失败：HTTP {exc.code}") from exc
    except (TimeoutError, socket.timeout) as exc:
        raise ModelPriceSyncError(f"拉取超时（{timeout:g} 秒）") from exc
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, (TimeoutError, socket.timeout)):
            raise ModelPriceSyncError(f"拉取超时（{timeout:g} 秒）") from exc
        raise ModelPriceSyncError(f"拉取失败：{reason}") from exc
    except OSError as exc:  # connection reset / refused
        raise ModelPriceSyncError(f"拉取失败：{exc}") from exc
    if len(data) > max_bytes:
        raise ModelPriceSyncError(
            f"数据源响应过大（超过 {max_bytes} 字节上限）"
        )
    return bytes(data), headers


# ---------------------------------------------------------------------------
# source parsers
# ---------------------------------------------------------------------------

def _kind_from_litellm_mode(mode: str, key: str) -> str:
    mode = (mode or "").lower()
    if "image" in mode:
        return "image"
    if "video" in mode:
        return "video"
    if "embedding" in mode:
        return "embedding"
    if "audio" in mode:
        return "audio"
    if "rerank" in mode:
        return "other"
    return "chat"


def _litellm_entry(key: str, raw: Mapping[str, Any]) -> dict[str, Any] | None:
    """Turn one LiteLLM row into a normalised price candidate (no price -> None)."""
    input_token = _positive_number(raw.get("input_cost_per_token"))
    output_token = _positive_number(raw.get("output_cost_per_token"))
    per_image = _positive_number(raw.get("output_cost_per_image"))
    per_second = _positive_number(raw.get("output_cost_per_second"))
    per_video = _positive_number(
        raw.get("output_cost_per_video") or raw.get("output_cost_per_video_clip")
    )
    mode = str(raw.get("mode") or "").lower()

    unit: str | None = None
    usd: float | None = None
    basis = ""
    if "image" in mode or per_image is not None:
        if per_image is not None:
            unit, usd, basis = "image", per_image, "usd_per_image"
        elif input_token is not None:
            unit, usd, basis = "token", input_token * 1_000_000, "usd_per_1m_input"
    if unit is None and "video" in mode:
        if per_second is not None:
            unit, usd, basis = "video_second", per_second, "usd_per_second"
        elif per_video is not None:
            unit, usd, basis = "video", per_video, "usd_per_video"
    if unit is None and input_token is not None:
        unit, usd, basis = "token", input_token * 1_000_000, "usd_per_1m_input"
    if unit is None and output_token is not None:
        unit, usd, basis = "token", output_token * 1_000_000, "usd_per_1m_input"
    if unit is None or usd is None:
        return None

    deprecation_date = str(raw.get("deprecation_date") or "").strip()
    deprecated = bool(
        _DEPRECATION_RE.match(deprecation_date) and deprecation_date < date.today().isoformat()
    )
    tiered = any(any(marker in str(name) for marker in _TIER_KEY_MARKERS) for name in raw)
    free = bool(usd == 0)
    warnings: list[str] = []
    if tiered:
        warnings.append("检测到阶梯/批量价字段；建议采用基础档，请人工核对。")
    if free:
        warnings.append("来源价为 $0（免费/促销），请确认不是短期活动价。")
    if deprecated:
        warnings.append(f"来源标记已废弃（deprecation_date={deprecation_date}）。")
    if not str(raw.get("source") or "").strip():
        warnings.append("来源缺少官方 source 链接。")
    if unit == "token" and output_token is not None and input_token is not None and output_token != input_token:
        warnings.append(
            f"输出价 ${output_token * 1_000_000:g}/1M（为输入的 {output_token / input_token:.4g}×）；"
            "本系统 unit=token 是单一定价，建议价按输入价计算，未折算输出价。"
        )

    context = raw.get("max_input_tokens") or raw.get("max_tokens")
    max_output_raw = raw.get("max_output_tokens")
    capabilities: dict[str, Any] = {}
    for field in (
        "supports_function_calling",
        "supports_vision",
        "supports_reasoning",
        "supports_tool_choice",
        "supports_prompt_caching",
    ):
        if field in raw and isinstance(raw.get(field), bool):
            capabilities[field] = raw[field]

    return {
        "source_model_id": key,
        "provider": str(raw.get("litellm_provider") or ""),
        "mode": mode,
        "unit": unit,
        "usd": usd,
        "basis": basis,
        "input_usd_per_1m": input_token * 1_000_000 if input_token is not None else None,
        "output_usd_per_1m": output_token * 1_000_000 if output_token is not None else None,
        "output_cost_per_image": per_image,
        "output_cost_per_second": per_second,
        "output_cost_per_video": per_video,
        "context_length": (
            int(context)
            if isinstance(context, (int, float)) and not isinstance(context, bool)
            else None
        ),
        "max_output_tokens": (
            int(max_output_raw)
            if isinstance(max_output_raw, (int, float)) and not isinstance(max_output_raw, bool)
            else None
        ),
        "source_url": str(raw.get("source") or "").strip(),
        "deprecation_date": deprecation_date,
        "deprecated": deprecated,
        "tiered": tiered,
        "free": free,
        "warnings": warnings,
        "capabilities": capabilities,
        "kind": _kind_from_litellm_mode(mode, key),
    }


def parse_litellm(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Parse the top-level LiteLLM map (``sample_spec`` is skipped)."""
    if not isinstance(payload, Mapping):
        raise ModelPriceSyncError("LiteLLM 数据格式异常：顶层不是 JSON 对象")
    entries: list[dict[str, Any]] = []
    for key, raw in payload.items():
        if key == "sample_spec" or not isinstance(raw, Mapping):
            continue
        entry = _litellm_entry(str(key), raw)
        if entry is not None:
            entries.append(entry)
    return entries


def _models_dev_kind(model: Mapping[str, Any]) -> str:
    modalities = model.get("modalities") if isinstance(model.get("modalities"), Mapping) else {}
    outputs = modalities.get("output") if isinstance(modalities, Mapping) else None
    outputs = outputs if isinstance(outputs, list) else []
    lowered = {str(item).lower() for item in outputs}
    if "video" in lowered:
        return "video"
    if "image" in lowered:
        return "image"
    if "audio" in lowered:
        return "audio"
    model_type = str(model.get("type") or "").lower()
    if "embedding" in model_type:
        return "embedding"
    return "chat"


def parse_models_dev(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Flatten models.dev's ``{provider: {models: {...}}}`` map."""
    if not isinstance(payload, Mapping):
        raise ModelPriceSyncError("models.dev 数据格式异常：顶层不是 JSON 对象")
    entries: list[dict[str, Any]] = []
    for provider_id, provider in payload.items():
        if not isinstance(provider, Mapping):
            continue
        models = provider.get("models")
        if not isinstance(models, Mapping):
            continue
        for model_id, model in models.items():
            if not isinstance(model, Mapping):
                continue
            limit = model.get("limit") if isinstance(model.get("limit"), Mapping) else {}
            context = limit.get("context")
            if not isinstance(context, (int, float)) or isinstance(context, bool):
                context = None
            description = str(model.get("description") or "").strip()
            entries.append(
                {
                    "provider_id": str(provider_id),
                    "provider_name": str(provider.get("name") or provider_id),
                    "source_model_id": f"{provider_id}/{model_id}",
                    "model_id": str(model.get("id") or model_id),
                    "canonical_model_id": str(model.get("canonical_model_id") or ""),
                    "name": str(model.get("name") or model.get("id") or model_id),
                    "description": description[:MAX_DESCRIPTION_CHARS],
                    "context_length": int(context) if context is not None else None,
                    "kind": _models_dev_kind(model),
                    "last_updated": str(model.get("last_updated") or ""),
                    "doc": str(provider.get("doc") or model.get("doc") or ""),
                }
            )
    return entries


# ---------------------------------------------------------------------------
# matching
# ---------------------------------------------------------------------------

def _best_litellm_candidate(candidates: list[dict[str, Any]]) -> dict[str, Any]:
    def sort_key(entry: Mapping[str, Any]) -> tuple:
        return (
            1 if entry.get("deprecated") else 0,
            1 if entry.get("tiered") else 0,
            len(str(entry.get("source_model_id") or "")),
            str(entry.get("source_model_id") or "").lower(),
        )

    return sorted(candidates, key=sort_key)[0]


def _best_models_dev_candidate(candidates: list[dict[str, Any]]) -> dict[str, Any]:
    def sort_key(entry: Mapping[str, Any]) -> tuple:
        desc = str(entry.get("description") or "")
        return (
            0 if desc else 1,
            -len(desc),
            0 if entry.get("context_length") else 1,
            0 if str(entry.get("last_updated") or "") else 1,
            str(entry.get("provider_id") or "").lower(),
        )

    return sorted(candidates, key=sort_key)[0]


def _confidence(match_type: str, flags: Mapping[str, bool]) -> str:
    if flags.get("deprecated") or flags.get("tiered"):
        return "low"
    if match_type == "normalized" or flags.get("free"):
        return "medium"
    return "high"


# ---------------------------------------------------------------------------
# the service
# ---------------------------------------------------------------------------

class ModelPriceSyncService:
    """In-process preview store + DB write path for the sync MVP."""

    def __init__(
        self,
        *,
        billing_service: Any = None,
        profile_service: Any = None,
        local_models_provider: Callable[[], Iterable[str]] | None = None,
        fetcher: Callable[[str], tuple[bytes, Mapping[str, str]]] | None = None,
        aliases: Mapping[str, str] | None = None,
        timeout_seconds: float | None = None,
        max_bytes: int | None = None,
        cache_ttl_seconds: int | None = None,
        run_ttl_seconds: int | None = None,
        max_runs: int = DEFAULT_MAX_RUNS,
    ) -> None:
        self._billing_service = billing_service
        self._profile_service = profile_service
        self._local_models_provider = local_models_provider
        self._fetcher = fetcher
        self._aliases = dict(aliases) if aliases is not None else _load_aliases()
        self._timeout_seconds = float(
            timeout_seconds
            if timeout_seconds is not None
            else _env_float("MODEL_PRICE_SYNC_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS)
        )
        self._max_bytes = int(
            max_bytes
            if max_bytes is not None
            else _env_int("MODEL_PRICE_SYNC_MAX_BYTES", DEFAULT_MAX_BYTES)
        )
        self._cache_ttl_seconds = int(
            cache_ttl_seconds
            if cache_ttl_seconds is not None
            else _env_int("MODEL_PRICE_SYNC_CACHE_TTL", DEFAULT_CACHE_TTL_SECONDS)
        )
        self._run_ttl_seconds = int(
            run_ttl_seconds
            if run_ttl_seconds is not None
            else _env_int("MODEL_PRICE_SYNC_RUN_TTL", DEFAULT_RUN_TTL_SECONDS)
        )
        self._max_runs = max(1, int(max_runs))
        self._cache: dict[str, dict[str, Any]] = {}
        self._runs: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()

    # ----------------------------------------------------------- dependencies
    def _billing(self) -> Any:
        if self._billing_service is not None:
            return self._billing_service
        from services.user_billing_service import user_billing_service
        return user_billing_service

    def _profiles(self) -> Any:
        if self._profile_service is not None:
            return self._profile_service
        from services.model_profile_service import model_profile_service
        return model_profile_service

    def _local_models(self) -> list[str]:
        if self._local_models_provider is not None:
            return sorted({str(name).strip() for name in self._local_models_provider() if str(name).strip()})
        return _default_local_models()

    # --------------------------------------------------------------- settings
    def _source_url(self, source: str) -> str:
        if source == LITELLM_SOURCE:
            return _env_text("MODEL_PRICE_SYNC_LITELLM_URL", DEFAULT_LITELLM_URL)
        if source == MODELS_DEV_SOURCE:
            return _env_text("MODEL_PRICE_SYNC_MODELS_DEV_URL", DEFAULT_MODELS_DEV_URL)
        raise ModelPriceSyncError(f"不支持的数据源：{source}（可选 {', '.join(SUPPORTED_SOURCES)}）")

    def _resolve_params(self, fx_rate: float | None, markup_bp: int | None) -> tuple[float, int, str, str]:
        fx_source = "request"
        if fx_rate is None:
            env = os.environ.get("MODEL_PRICE_SYNC_USD_CNY")
            if env and env.strip():
                try:
                    fx_rate = float(env)
                    fx_source = "env"
                except ValueError:
                    fx_rate = None
            if fx_rate is None:
                fx_rate = DEFAULT_USD_CNY_RATE
                fx_source = "default"
        try:
            fx_value = float(fx_rate)
        except (TypeError, ValueError):
            raise ModelPriceSyncError("fx_rate 必须是数字") from None
        if not math.isfinite(fx_value) or fx_value <= 0 or fx_value > MAX_FX_RATE:
            raise ModelPriceSyncError(f"fx_rate 必须在 0 到 {MAX_FX_RATE:g} 之间")

        mark_source = "request"
        if markup_bp is None:
            env = os.environ.get("MODEL_PRICE_SYNC_MARKUP_BP")
            if env and env.strip():
                try:
                    markup_bp = int(env)
                    mark_source = "env"
                except ValueError:
                    markup_bp = None
            if markup_bp is None:
                markup_bp = DEFAULT_MARKUP_BP
                mark_source = "default"
        try:
            mark_value = int(markup_bp)
        except (TypeError, ValueError):
            raise ModelPriceSyncError("markup_bp 必须是整数") from None
        if mark_value < 0 or mark_value > MAX_MARKUP_BP:
            raise ModelPriceSyncError(f"markup_bp 必须在 0 到 {MAX_MARKUP_BP} 之间")
        return fx_value, mark_value, fx_source, mark_source

    def get_settings(self) -> dict[str, Any]:
        fx_value, mark_value, fx_source, mark_source = self._resolve_params(None, None)
        return {
            "fx_rate": fx_value,
            "fx_rate_source": fx_source,
            "markup_bp": mark_value,
            "markup_bp_source": mark_source,
            "sources": {
                LITELLM_SOURCE: {
                    "url": self._source_url(LITELLM_SOURCE),
                    "note": "价格源（USD；token=USD/1M、image=USD/张、video_second=USD/秒）",
                },
                MODELS_DEV_SOURCE: {
                    "url": self._source_url(MODELS_DEV_SOURCE),
                    "note": "模型介绍/上下文/类型（描述默认只填空；不改价格）",
                },
            },
            "timeout_seconds": self._timeout_seconds,
            "max_bytes": self._max_bytes,
            "cache_ttl_seconds": self._cache_ttl_seconds,
            "run_ttl_seconds": self._run_ttl_seconds,
            "aliases": dict(self._aliases),
        }

    # ------------------------------------------------------------------ fetch
    def _load_source(self, source: str, *, refresh: bool) -> dict[str, Any]:
        url = self._source_url(source)
        now = time.monotonic()
        with self._lock:
            cached = self._cache.get(source)
            if cached and not refresh and (now - cached["_monotonic"]) < self._cache_ttl_seconds:
                return {**cached, "stale": False}

        try:
            if self._fetcher is not None:
                fetched = self._fetcher(url)
            else:
                fetched = http_fetch_bytes(url, timeout=self._timeout_seconds, max_bytes=self._max_bytes)
        except ModelPriceSyncError:
            raise
        except (TimeoutError, socket.timeout) as exc:
            raise ModelPriceSyncError(f"拉取 {source} 超时（{self._timeout_seconds:g} 秒）") from exc
        except Exception as exc:  # noqa: BLE001 - report a clear admin-facing error
            raise ModelPriceSyncError(f"拉取 {source} 失败：{exc}") from exc

        if not isinstance(fetched, (tuple, list)) or len(fetched) != 2:
            raise ModelPriceSyncError("抓取器返回值格式无效")
        data_raw, headers_raw = fetched
        if not isinstance(data_raw, (bytes, bytearray)):
            raise ModelPriceSyncError("抓取器返回的数据不是 bytes")
        data = bytes(data_raw)
        if len(data) > self._max_bytes:
            raise ModelPriceSyncError(
                f"{source} 返回数据过大（{len(data)} 字节，上限 {self._max_bytes}）"
            )
        headers = {str(k).lower(): str(v) for k, v in dict(headers_raw or {}).items()}
        try:
            payload = json.loads(data.decode("utf-8-sig"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise ModelPriceSyncError(f"{source} 返回不是有效 JSON") from exc
        if not isinstance(payload, Mapping):
            raise ModelPriceSyncError(f"{source} 数据格式异常：顶层应为 JSON 对象")
        fetched_at = _now()
        header_updated_at = str(headers.get("last-modified") or "").strip()
        cached = {
            "source": source,
            "url": url,
            "data": data,
            "payload": payload,
            "sha256": hashlib.sha256(data).hexdigest(),
            "headers": headers,
            "fetched_at": fetched_at,
            # Fall back to the fetch time; the extra flag keeps that honest.
            "source_updated_at": header_updated_at or fetched_at,
            "source_updated_at_estimated": not bool(header_updated_at),
            "stale": False,
            "_monotonic": now,
        }
        with self._lock:
            self._cache[source] = cached
        return cached

    # --------------------------------------------------------------- previews
    def preview(
        self,
        source: str = LITELLM_SOURCE,
        *,
        refresh: bool = False,
        fx_rate: float | None = None,
        markup_bp: int | None = None,
    ) -> dict[str, Any]:
        source = str(source or LITELLM_SOURCE).strip().lower()
        if source not in SUPPORTED_SOURCES:
            raise ModelPriceSyncError(
                f"不支持的数据源：{source}（可选 {', '.join(SUPPORTED_SOURCES)}）"
            )
        fx_value, mark_value, fx_source, mark_source = self._resolve_params(fx_rate, markup_bp)
        cached = self._load_source(source, refresh=refresh)
        payload = cached["payload"]
        local_models = self._local_models()
        if source == LITELLM_SOURCE:
            items, unmatched = self._preview_litellm(
                payload, local_models, fx_value=fx_value, markup_bp=mark_value
            )
            summary = self._summarise(items, unmatched, source)
            result = {
                "source": source,
                "source_url": cached["url"],
                "source_sha256": cached["sha256"],
                "source_updated_at": cached["source_updated_at"],
                "source_updated_at_estimated": bool(cached.get("source_updated_at_estimated")),
                "fetched_at": cached["fetched_at"],
                "fx_rate": fx_value,
                "markup_bp": mark_value,
                "fx_rate_source": fx_source,
                "markup_bp_source": mark_source,
                "summary": summary,
                "items": items,
                "unmatched_local": unmatched,
            }
        else:
            items, unmatched = self._preview_models_dev(payload, local_models)
            summary = self._summarise_profile(items, unmatched)
            result = {
                "source": source,
                "source_url": cached["url"],
                "source_sha256": cached["sha256"],
                "source_updated_at": cached["source_updated_at"],
                "source_updated_at_estimated": bool(cached.get("source_updated_at_estimated")),
                "fetched_at": cached["fetched_at"],
                "fx_rate": fx_value,
                "markup_bp": mark_value,
                "fx_rate_source": fx_source,
                "markup_bp_source": mark_source,
                "summary": summary,
                "items": items,
                "unmatched_local": unmatched,
            }

        run_id = self._store_run(result)
        result["run_id"] = run_id
        logger.info(
            {
                "event": "model_price_sync_preview",
                "source": source,
                "matched": summary.get("matched", 0),
                "run_id": run_id,
            }
        )
        return result

    def _preview_litellm(
        self,
        payload: Mapping[str, Any],
        local_models: list[str],
        *,
        fx_value: float,
        markup_bp: int,
    ) -> tuple[list[dict[str, Any]], list[str]]:
        entries = parse_litellm(payload)
        if not entries:
            raise ModelPriceSyncError("LiteLLM 数据里没有可用的模型价格条目")
        by_exact: dict[str, list[dict[str, Any]]] = {}
        by_tail: dict[str, list[dict[str, Any]]] = {}
        for entry in entries:
            sid = str(entry["source_model_id"]).lower()
            by_exact.setdefault(sid, []).append(entry)
            tail = sid.rsplit("/", 1)[-1]
            by_tail.setdefault(tail, []).append(entry)

        current_rows: dict[str, dict[str, Any]] = {}
        try:
            for row in self._billing().list_prices():
                model = str(row.get("model") or "")
                if model:
                    current_rows[model] = dict(row)
        except Exception as exc:  # noqa: BLE001
            # Without the current rows we cannot tell a manual price from an
            # empty slot, so refuse the preview rather than suggest overwrites.
            raise ModelPriceSyncError(f"读取现有模型价格失败：{exc}") from exc

        items: list[dict[str, Any]] = []
        unmatched: list[str] = []
        for local in local_models:
            matched: list[dict[str, Any]] | None = None
            match_type = "exact"
            alias = self._aliases.get(local)
            if alias:
                candidates = by_exact.get(str(alias).lower())
                if candidates is None:
                    candidates = by_tail.get(str(alias).lower().rsplit("/", 1)[-1])
                if candidates:
                    matched, match_type = candidates, "alias"
            if matched is None:
                candidates = by_exact.get(local.lower())
                if candidates:
                    matched, match_type = candidates, "exact"
            if matched is None:
                candidates = by_tail.get(local.lower())
                if candidates:
                    matched, match_type = candidates, "normalized"
            if not matched:
                unmatched.append(local)
                continue
            entry = _best_litellm_candidate(matched)
            unit = entry["unit"]
            usd = float(entry["usd"])
            try:
                price_cents = convert_usd_to_cents(usd, unit, fx_value, markup_bp)
            except ModelPriceSyncError:
                unmatched.append(local)
                continue
            current_row = current_rows.get(local)
            flags = {
                "free": bool(entry.get("free")),
                "tiered": bool(entry.get("tiered")),
                "deprecated": bool(entry.get("deprecated")),
            }
            warnings = list(entry.get("warnings") or [])
            if current_row is not None and (
                str(current_row.get("unit") or "") != str(unit)
                or int(current_row.get("price_cents") or 0) != price_cents
            ):
                conflict = True
            else:
                conflict = False
            reason = self._price_reason(entry, usd, unit, price_cents, fx_value, markup_bp)
            alternatives = sorted(
                str(item.get("source_model_id"))
                for item in matched
                if item is not entry
            )
            items.append(
                {
                    "model": local,
                    "source": LITELLM_SOURCE,
                    "source_model_id": entry["source_model_id"],
                    "match_type": match_type,
                    "confidence": _confidence(match_type, flags),
                    "manual_locked": current_row is not None,
                    "manual_price_conflict": conflict,
                    "current": (
                        {
                            "exists": True,
                            "unit": str(current_row.get("unit") or ""),
                            "price_cents": int(current_row.get("price_cents") or 0),
                            "enabled": bool(current_row.get("enabled")),
                            "updated_at": str(current_row.get("updated_at") or ""),
                        }
                        if current_row is not None
                        else {"exists": False}
                    ),
                    "suggested": {
                        "unit": unit,
                        "price_cents": price_cents,
                        "usd": usd,
                        "usd_basis": entry["basis"],
                        "description": "",
                        "input_usd_per_1m": entry.get("input_usd_per_1m"),
                        "output_usd_per_1m": entry.get("output_usd_per_1m"),
                        "context_length": entry.get("context_length"),
                        "capabilities": entry.get("capabilities") or {},
                    },
                    "reason": reason,
                    "warnings": warnings,
                    "flags": flags,
                    "source_url": entry.get("source_url") or "",
                    "deprecation_date": entry.get("deprecation_date") or "",
                    "provider": entry.get("provider") or "",
                    "mode": entry.get("mode") or "",
                    "alternatives": alternatives,
                }
            )
        items.sort(key=lambda item: str(item["model"]).lower())
        unmatched.sort()
        return items, unmatched

    def _preview_models_dev(
        self, payload: Mapping[str, Any], local_models: list[str]
    ) -> tuple[list[dict[str, Any]], list[str]]:
        entries = parse_models_dev(payload)
        if not entries:
            raise ModelPriceSyncError("models.dev 数据里没有可用的模型条目")
        by_id: dict[str, list[dict[str, Any]]] = {}
        by_canonical: dict[str, list[dict[str, Any]]] = {}
        for entry in entries:
            by_id.setdefault(str(entry["model_id"]).lower(), []).append(entry)
            canonical = str(entry.get("canonical_model_id") or "").lower()
            if canonical:
                by_canonical.setdefault(canonical, []).append(entry)
                by_canonical.setdefault(canonical.rsplit("/", 1)[-1], []).append(entry)

        overrides: set[str] = set()
        try:
            overrides = {str(row.get("model") or "") for row in self._profiles().list_overrides()}
        except Exception as exc:  # noqa: BLE001
            raise ModelPriceSyncError(f"读取现有模型资料失败：{exc}") from exc

        items: list[dict[str, Any]] = []
        unmatched: list[str] = []
        for local in local_models:
            matched: list[dict[str, Any]] | None = None
            match_type = "exact"
            alias = self._aliases.get(local)
            if alias:
                alias_key = str(alias).lower()
                candidates = by_id.get(alias_key) or by_id.get(alias_key.rsplit("/", 1)[-1])
                if candidates:
                    matched, match_type = candidates, "alias"
            if matched is None:
                candidates = by_id.get(local.lower())
                if candidates:
                    matched, match_type = candidates, "exact"
            if matched is None:
                candidates = by_canonical.get(local.lower())
                if candidates:
                    matched, match_type = candidates, "normalized"
            if not matched:
                unmatched.append(local)
                continue
            entry = _best_models_dev_candidate(matched)
            suggested: dict[str, Any] = {}
            if entry.get("description"):
                suggested["description"] = str(entry["description"])[:MAX_DESCRIPTION_CHARS]
            if entry.get("context_length") is not None:
                suggested["context_length"] = str(entry["context_length"])
            if entry.get("kind"):
                suggested["kind"] = str(entry["kind"])
            if not suggested:
                unmatched.append(local)
                continue

            current: dict[str, Any] = {"exists": False, "has_profile": local in overrides}
            try:
                detail = self._profiles().get_detail(local) or {}
                current = {
                    "exists": bool(detail.get("has_profile")) or local in overrides,
                    "has_profile": bool(detail.get("has_profile")) or local in overrides,
                    "description": str(detail.get("description") or ""),
                    "context_length": str(detail.get("context_length") or ""),
                    "kind": str(detail.get("kind") or ""),
                    "updated_at": str(detail.get("updated_at") or ""),
                }
            except Exception:  # noqa: BLE001
                pass
            manual_locked = bool(current.get("has_profile") or current.get("exists"))
            conflict_fields = [
                field
                for field in ("description", "context_length", "kind")
                if field in suggested and str(current.get(field) or "") != str(suggested[field])
            ]
            flags = {
                "free": False,
                "tiered": False,
                "deprecated": False,
            }
            warnings = []
            if not entry.get("description"):
                warnings.append("models.dev 该条目没有 description。")
            if not entry.get("context_length"):
                warnings.append("models.dev 该条目没有 context 长度。")
            items.append(
                {
                    "model": local,
                    "source": MODELS_DEV_SOURCE,
                    "source_model_id": entry["model_id"],
                    "source_provider": entry["provider_name"],
                    "match_type": match_type,
                    "confidence": "high" if match_type in ("exact", "alias") else "medium",
                    "manual_locked": manual_locked,
                    "manual_profile_conflict": bool(manual_locked and conflict_fields),
                    "conflict_fields": conflict_fields,
                    "current": current,
                    "suggested": suggested,
                    "reason": (
                        f"models.dev: {entry['provider_name']} / {entry['model_id']}，"
                        f"last_updated={entry.get('last_updated') or '-'}"
                    ),
                    "warnings": warnings,
                    "flags": flags,
                    "source_url": entry.get("doc") or "https://models.dev",
                    "source_updated_at": entry.get("last_updated") or "",
                    "provider": entry.get("provider_name") or entry.get("provider_id") or "",
                    "alternatives": sorted(
                        str(item.get("source_model_id"))
                        for item in matched
                        if item is not entry
                    ),
                }
            )
        items.sort(key=lambda item: str(item["model"]).lower())
        unmatched.sort()
        return items, unmatched

    @staticmethod
    def _summarise(items: list[dict[str, Any]], unmatched: list[str], source: str) -> dict[str, Any]:
        return {
            "local_models": len(items) + len(unmatched),
            "matched": len(items),
            "unmatched_local": len(unmatched),
            "manual_locked": sum(1 for item in items if item.get("manual_locked")),
            "manual_conflicts": sum(1 for item in items if item.get("manual_price_conflict")),
            "tiered": sum(1 for item in items if (item.get("flags") or {}).get("tiered")),
            "free": sum(1 for item in items if (item.get("flags") or {}).get("free")),
            "deprecated": sum(1 for item in items if (item.get("flags") or {}).get("deprecated")),
            "source": source,
        }

    @staticmethod
    def _summarise_profile(items: list[dict[str, Any]], unmatched: list[str]) -> dict[str, Any]:
        return {
            "local_models": len(items) + len(unmatched),
            "matched": len(items),
            "unmatched_local": len(unmatched),
            "with_description": sum(1 for item in items if (item.get("suggested") or {}).get("description")),
            "with_context_length": sum(1 for item in items if (item.get("suggested") or {}).get("context_length")),
            "manual_locked": sum(1 for item in items if item.get("manual_locked")),
            "manual_conflicts": sum(1 for item in items if item.get("manual_profile_conflict")),
        }

    @staticmethod
    def _price_reason(
        entry: Mapping[str, Any],
        usd: float,
        unit: str,
        price_cents: int,
        fx_rate: float,
        markup_bp: int,
    ) -> str:
        basis = str(entry.get("basis") or "")
        markup_pct = (markup_bp - 10000) / 100
        return (
            f"{_usd_label(usd, basis)} × 汇率 {fx_rate:g} × (1{markup_pct:+.2f}%) "
            f"→ ¥{price_cents / 100:.2f}（{price_cents} 分 / {_unit_label(unit)}）"
        )

    # ------------------------------------------------------------------- runs
    def _store_run(self, preview: dict[str, Any]) -> str:
        run_id = uuid.uuid4().hex
        now = time.monotonic()
        run = {
            "run_id": run_id,
            "source": preview["source"],
            "created_monotonic": now,
            "fx_rate": preview.get("fx_rate"),
            "markup_bp": preview.get("markup_bp"),
            "fetched_at": preview.get("fetched_at", ""),
            "source_sha256": preview.get("source_sha256", ""),
            "source_updated_at": preview.get("source_updated_at", ""),
            "source_url": preview.get("source_url", ""),
            "items": {str(item["model"]): item for item in preview.get("items", [])},
            "applied": set(),
            "created_at": _now(),
        }
        with self._lock:
            self._prune_runs(now)
            self._runs[run_id] = run
        return run_id

    def _prune_runs(self, now: float) -> None:
        expired = [
            key
            for key, run in self._runs.items()
            if self._run_ttl_seconds >= 0 and (now - float(run["created_monotonic"])) > self._run_ttl_seconds
        ]
        for key in expired:
            self._runs.pop(key, None)
        while len(self._runs) > self._max_runs:
            oldest = min(self._runs, key=lambda key: float(self._runs[key]["created_monotonic"]))
            self._runs.pop(oldest, None)

    def _run(self, run_id: str) -> dict[str, Any]:
        if not run_id or not str(run_id).strip():
            raise ModelPriceSyncError("缺少 run_id（请先 POST /preview 获取）")
        with self._lock:
            self._prune_runs(time.monotonic())
            run = self._runs.get(str(run_id).strip())
        if run is None:
            raise ModelPriceSyncError("预览不存在或已过期，请重新 preview 后再 apply")
        return run

    # ------------------------------------------------------------------ apply
    def apply(
        self,
        run_id: str,
        models: Iterable[str] | None,
        *,
        confirm: bool = False,
        override_manual: bool = False,
        actor: str = "",
    ) -> dict[str, Any]:
        if confirm is not True:
            raise ModelPriceSyncError("必须显式传 confirm=true 才会写入价格/资料")
        if models is None:
            raise ModelPriceSyncError("必须显式选择要应用的模型（models 不能为空）")
        if isinstance(models, str) or not isinstance(models, (list, tuple, set)):
            raise ModelPriceSyncError("models 必须是模型名数组")
        names: list[str] = []
        for raw in models:
            name = str(raw or "").strip()
            if name and name not in names:
                names.append(name)
        if not names:
            raise ModelPriceSyncError("必须显式选择要应用的模型（models 不能为空）")
        if len(names) > 500:
            raise ModelPriceSyncError("一次最多应用 500 个模型")

        run = self._run(run_id)
        source = str(run["source"])
        unknown = [name for name in names if name not in run["items"]]
        if unknown:
            raise ModelPriceSyncError(
                "以下模型不在本次预览结果中：" + "、".join(unknown[:20])
            )

        # Re-read the live locks at apply time.  A price/profile created after
        # the preview must still count as manual and must not be overwritten;
        # a preview snapshot alone is not enough to prove the slot is empty.
        live_price_rows: dict[str, dict[str, Any]] = {}
        live_profile_models: set[str] = set()
        try:
            if source == LITELLM_SOURCE:
                live_price_rows = {
                    str(row.get("model") or ""): dict(row)
                    for row in self._billing().list_prices()
                    if str(row.get("model") or "")
                }
            else:
                live_profile_models = {
                    str(row.get("model") or "")
                    for row in self._profiles().list_overrides()
                    if str(row.get("model") or "")
                }
        except Exception as exc:  # noqa: BLE001
            raise ModelPriceSyncError(f"读取现有价格/资料失败：{exc}") from exc

        applied: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        already: list[str] = []
        failed: list[dict[str, Any]] = []
        for name in names:
            item = run["items"][name]
            if name in run["applied"]:
                already.append(name)
                continue
            if source == LITELLM_SOURCE:
                if (item.get("manual_locked") or name in live_price_rows) and not override_manual:
                    skipped.append({"model": name, "reason": "manual_price_locked"})
                    continue
                suggested = item.get("suggested") or {}
                unit = str(suggested.get("unit") or "")
                price_cents = suggested.get("price_cents")
                if not unit or not isinstance(price_cents, int):
                    skipped.append({"model": name, "reason": "no_price_suggestion"})
                    continue
                current = item.get("current") or {}
                live_row = live_price_rows.get(name)
                if live_row is not None:
                    enabled = bool(live_row.get("enabled", True))
                else:
                    enabled = bool(current.get("enabled", True)) if current.get("exists") else True
                note = (
                    f"同步 LiteLLM · 汇率 {float(run.get('fx_rate') or 0):g} · "
                    f"加价 {int(run.get('markup_bp') or 10000)}bp"
                )[:240]
                try:
                    after = self._billing().upsert_price(
                        name,
                        unit=unit,
                        price_cents=int(price_cents),
                        enabled=enabled,
                        note=note,
                    )
                except Exception as exc:  # noqa: BLE001
                    failed.append({"model": name, "error": str(exc)[:240]})
                    continue
                run["applied"].add(name)
                applied.append(
                    {
                        "model": name,
                        "before": item.get("current") or {"exists": False},
                        "after": after,
                    }
                )
            else:
                if (item.get("manual_locked") or name in live_profile_models) and not override_manual:
                    skipped.append({"model": name, "reason": "manual_profile_locked"})
                    continue
                suggested = item.get("suggested") or {}
                current = item.get("current") or {}
                payload: dict[str, Any] = {}
                for field in ("description", "context_length", "kind"):
                    if field not in suggested:
                        continue
                    if not override_manual and current.get(field) not in (None, "", False):
                        # A profile row exists -> manual_locked handles it; this
                        # guard avoids writing when the field already has text.
                        continue
                    if str(suggested[field]) == str(current.get(field) or ""):
                        continue
                    payload[field] = suggested[field]
                if not payload:
                    skipped.append({"model": name, "reason": "no_profile_change"})
                    continue
                try:
                    after = self._profiles().save_profile(name, payload)
                except Exception as exc:  # noqa: BLE001
                    failed.append({"model": name, "error": str(exc)[:240]})
                    continue
                run["applied"].add(name)
                applied.append({"model": name, "before": current, "after": after})

        result = {
            "run_id": str(run_id),
            "source": source,
            "fx_rate": run.get("fx_rate"),
            "markup_bp": run.get("markup_bp"),
            "applied": applied,
            "applied_count": len(applied),
            "skipped": skipped,
            "skipped_count": len(skipped),
            "already_applied": already,
            "already_applied_count": len(already),
            "failed": failed,
            "failed_count": len(failed),
            "actor": str(actor or ""),
            "message": (
                f"已应用 {len(applied)} 项；跳过 {len(skipped)}；已应用过 {len(already)}；失败 {len(failed)}"
            ),
        }
        logger.info(
            {
                "event": "model_price_sync_apply",
                "source": source,
                "run_id": str(run_id),
                "applied": len(applied),
                "skipped": len(skipped),
                "failed": len(failed),
                "actor": str(actor or ""),
            }
        )
        return result

    # ---------------------------------------------------------------- cleanup
    def clear_cache(self) -> None:
        with self._lock:
            self._cache.clear()

    def clear_runs(self) -> None:
        with self._lock:
            self._runs.clear()


def _default_local_models() -> list[str]:
    names: set[str] = set()
    try:
        from services.user_billing_service import user_billing_service

        names.update(str(row.get("model") or "") for row in user_billing_service.list_prices())
    except Exception as exc:  # noqa: BLE001
        logger.warning({"event": "model_price_sync_local_price_read_failed", "error": str(exc)[:200]})
    try:
        from services.model_catalog_service import get_model_catalog

        catalog = get_model_catalog()
        names.update(str(name) for name in catalog.all_models)
    except Exception as exc:  # noqa: BLE001
        logger.warning({"event": "model_price_sync_local_catalog_read_failed", "error": str(exc)[:200]})
    try:
        from services.model_detail_service import all_model_details

        names.update(str(name) for name in all_model_details())
    except Exception:  # noqa: BLE001
        pass
    try:
        from services.model_profile_service import model_profile_service

        names.update(str(row.get("model") or "") for row in model_profile_service.list_overrides())
    except Exception as exc:  # noqa: BLE001
        logger.warning({"event": "model_price_sync_local_profile_read_failed", "error": str(exc)[:200]})
    try:
        from services.model_channel_service import model_channel_service

        for channel in model_channel_service.list_channels():
            for name in channel.get("models") or []:
                names.add(str(name))
    except Exception as exc:  # noqa: BLE001
        logger.warning({"event": "model_price_sync_local_channel_read_failed", "error": str(exc)[:200]})
    return sorted(name for name in names if name)


# ---------------------------------------------------------------------------
# module-level singleton + wrappers (mirror the other user-center services)
# ---------------------------------------------------------------------------

model_price_sync_service = ModelPriceSyncService()


def get_settings() -> dict[str, Any]:
    return model_price_sync_service.get_settings()


def preview(
    source: str = LITELLM_SOURCE,
    *,
    refresh: bool = False,
    fx_rate: float | None = None,
    markup_bp: int | None = None,
) -> dict[str, Any]:
    return model_price_sync_service.preview(
        source, refresh=refresh, fx_rate=fx_rate, markup_bp=markup_bp
    )


def apply(
    run_id: str,
    models: Iterable[str] | None,
    *,
    confirm: bool = False,
    override_manual: bool = False,
    actor: str = "",
) -> dict[str, Any]:
    return model_price_sync_service.apply(
        run_id,
        models,
        confirm=confirm,
        override_manual=override_manual,
        actor=actor,
    )


__all__ = [
    "LITELLM_SOURCE",
    "MODELS_DEV_SOURCE",
    "SUPPORTED_SOURCES",
    "DEFAULT_USD_CNY_RATE",
    "DEFAULT_MARKUP_BP",
    "ModelPriceSyncError",
    "ModelPriceSyncService",
    "model_price_sync_service",
    "convert_usd_to_cents",
    "parse_litellm",
    "parse_models_dev",
    "get_settings",
    "preview",
    "apply",
]
