"""Public epay (易支付 v1) notification and browser-return endpoints.

``notify`` is the only path that can fulfil a recharge order.  It verifies the
MD5 signature, pid, trade status, order and amount first, then records the
provider event (unique by gateway trade_no) and calls
``user_billing_service.mark_recharge_order_paid``.  The billing service owns
the money movement and is itself idempotent for an already-paid order.

``return`` is a browser convenience only.  It never mutates state; the caller
must not treat the query parameters as proof of payment.
"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse

from services import epay_service
from utils.log import logger

try:  # The billing module is implemented in parallel; missing it is fatal only when notify runs.
    from services import user_billing_service  # type: ignore[assignment]
except Exception:  # pragma: no cover - exercised only by partial deployments
    user_billing_service = None  # type: ignore[assignment]


_ACK_SUCCESS = "success"
_ACK_FAIL = "fail"
_MAX_FORM_BYTES = 32_768
_MAX_PARAMS = 64
_SAFE_ORDER_RE = r"^[A-Za-z0-9_-]{1,64}$"
_NO_STORE_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
}


def _text(body: str, status_code: int = 200) -> PlainTextResponse:
    return PlainTextResponse(
        content=body,
        status_code=status_code,
        media_type="text/plain",
        headers=_NO_STORE_HEADERS,
    )


def _safe_value(value: object, limit: int = 80) -> str:
    return str(value or "").replace("\r", " ").replace("\n", " ")[:limit]


async def _collect_params(request: Request) -> tuple[dict[str, str] | None, str]:
    """Collect query + form parameters, rejecting duplicates and oversized bodies."""
    items: list[tuple[str, object]] = list(request.query_params.multi_items())
    content_type = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    if request.method == "POST":
        declared = (request.headers.get("content-length") or "").strip()
        if declared:
            try:
                if int(declared) > _MAX_FORM_BYTES:
                    return None, "payload_too_large"
            except ValueError:
                pass
        if content_type in {"application/x-www-form-urlencoded", "multipart/form-data"}:
            try:
                form = await request.form()
            except Exception:
                return None, "invalid_form"
            items.extend(form.multi_items())
        elif not content_type:
            # Some gateways POST a form body without a Content-Type header.
            try:
                raw_body = await request.body()
            except Exception:
                return None, "invalid_body"
            try:
                items.extend(parse_qsl(raw_body.decode("utf-8"), keep_blank_values=True))
            except (UnicodeDecodeError, ValueError):
                return None, "invalid_body"

    if len(items) > _MAX_PARAMS:
        return None, "too_many_parameters"
    params: dict[str, str] = {}
    budget = 0
    for key, value in items:
        if not isinstance(key, str) or not isinstance(value, str):
            return None, "invalid_parameter_type"
        if not key:
            return None, "empty_parameter_name"
        if key in params:
            return None, "duplicate_parameter"
        budget += len(key) + len(value)
        if budget > _MAX_FORM_BYTES:
            return None, "payload_too_large"
        params[key] = value
    if not params:
        return None, "empty_params"
    return params, ""


def _append_out_trade_no(target: str, out_trade_no: str) -> str:
    parts = urlsplit(target)
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    if out_trade_no and not any(key == "out_trade_no" for key, _ in pairs):
        pairs.append(("out_trade_no", out_trade_no))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(pairs), parts.fragment))


def _notification_payload(result: dict[str, Any], request: Request) -> dict[str, Any]:
    """Minimum, non-secret evidence kept in portal_user_payment_events."""
    forwarded = (request.headers.get("x-real-ip") or "").split(",", 1)[0].strip()
    return {
        "pid": _safe_value(result.get("pid"), 32),
        "trade_no": _safe_value(result.get("trade_no"), 128),
        "out_trade_no": _safe_value(result.get("out_trade_no"), 64),
        "amount_cents": int(result.get("amount_cents") or 0),
        "provider": "epay",
        "remote_ip": _safe_value(forwarded or (request.client.host if request.client else ""), 64),
    }


def _mark_paid(order_id: str, trade_no: str) -> Any:
    """Call the billing owner's idempotent pending -> paid transition."""
    if user_billing_service is None:
        raise RuntimeError("user_billing_service is not available")
    return user_billing_service.mark_recharge_order_paid(
        order_id,
        provider="epay",
        provider_trade_no=trade_no,
    )


def create_router() -> APIRouter:
    router = APIRouter()

    @router.api_route(
        "/api/payment/epay/notify",
        methods=["GET", "POST"],
        include_in_schema=False,
    )
    async def epay_notify(request: Request):
        params, parse_error = await _collect_params(request)
        if params is None:
            logger.warning(
                {"event": "epay_notify_rejected", "reason": parse_error or "invalid_params"}
            )
            return _text(_ACK_FAIL)

        try:
            result = epay_service.verify_notify(params)
        except Exception as exc:  # DB down etc. -> retryable
            logger.error(
                {
                    "event": "epay_notify_verify_error",
                    "error": f"{type(exc).__name__}: {_safe_value(exc, 180)}",
                }
            )
            return _text(_ACK_FAIL, 500)

        if not result.get("ok"):
            logger.warning(
                {
                    "event": "epay_notify_rejected",
                    "reason": result.get("reason") or "unknown",
                    "out_trade_no": _safe_value(result.get("out_trade_no"), 64),
                    "trade_no": _safe_value(result.get("trade_no"), 64),
                }
            )
            return _text(_ACK_FAIL)

        order_id = _safe_value(result.get("order_id"), 64)
        out_trade_no = _safe_value(result.get("out_trade_no"), 64)
        trade_no = _safe_value(result.get("trade_no"), 128)
        event_key = f"epay:{trade_no}"
        payload = _notification_payload(result, request)

        try:
            newly_recorded = epay_service.record_payment_event(event_key, payload)
        except Exception as exc:
            logger.error(
                {
                    "event": "epay_payment_event_error",
                    "out_trade_no": out_trade_no,
                    "trade_no": trade_no,
                    "error": f"{type(exc).__name__}: {_safe_value(exc, 180)}",
                }
            )
            return _text(_ACK_FAIL, 500)

        if not newly_recorded:
            existing = None
            try:
                existing = epay_service.get_payment_event(event_key)
            except Exception:
                existing = None
            existing_order = ""
            if existing is not None:
                existing_order = _safe_value(
                    (existing.get("payload") or {}).get("out_trade_no"), 64
                )
            if existing_order and existing_order != out_trade_no:
                # The same provider transaction number cannot pay a different
                # local order.  Refuse instead of crediting an unrelated order.
                logger.warning(
                    {
                        "event": "epay_notify_event_conflict",
                        "out_trade_no": out_trade_no,
                        "trade_no": trade_no,
                    }
                )
                return _text(_ACK_FAIL)

        # Order already marked paid + event already recorded -> pure duplicate
        # notification.  ACK it so the gateway stops retrying, but do not call
        # the billing service a second time.
        if bool(result.get("duplicate")) and not newly_recorded:
            logger.info(
                {
                    "event": "epay_notify_duplicate",
                    "out_trade_no": out_trade_no,
                    "trade_no": trade_no,
                }
            )
            return _text(_ACK_SUCCESS)

        try:
            marked = _mark_paid(order_id, trade_no)
        except ValueError as exc:
            # BillingError is a ValueError: e.g. the order was canceled or
            # expired between verification and the state transition.
            logger.warning(
                {
                    "event": "epay_notify_mark_rejected",
                    "out_trade_no": out_trade_no,
                    "trade_no": trade_no,
                    "error": _safe_value(exc, 180),
                }
            )
            return _text(_ACK_FAIL)
        except Exception as exc:
            logger.error(
                {
                    "event": "epay_notify_mark_error",
                    "out_trade_no": out_trade_no,
                    "trade_no": trade_no,
                    "error": f"{type(exc).__name__}: {_safe_value(exc, 180)}",
                }
            )
            return _text(_ACK_FAIL, 500)

        if marked is None:
            # Should be unreachable after verify_notify found the row, but do
            # not claim success for an order the billing service does not know.
            logger.error(
                {
                    "event": "epay_notify_order_missing",
                    "out_trade_no": out_trade_no,
                    "trade_no": trade_no,
                }
            )
            return _text(_ACK_FAIL)

        logger.info(
            {
                "event": "epay_notify_accepted",
                "out_trade_no": out_trade_no,
                "trade_no": trade_no,
                "amount_cents": int(result.get("amount_cents") or 0),
            }
        )
        return _text(_ACK_SUCCESS)

    @router.get("/api/payment/epay/return", include_in_schema=False)
    def epay_return(request: Request):
        """Browser return page: redirect to the configured result URL or JSON.

        This handler never verifies or mutates an order.  It forwards only a
        whitelisted order number; all fulfilment happens on the signed notify.
        """
        raw_out = (request.query_params.get("out_trade_no") or "").strip()
        safe_out = raw_out if _is_safe_order_no(raw_out) else ""
        try:
            settings = epay_service.get_settings()
        except Exception:
            settings = {}
        target = str(settings.get("return_url") or "").strip() if settings else ""
        if target:
            try:
                parts = urlsplit(target)
                scheme_ok = parts.scheme.lower() in {"http", "https"} and bool(parts.netloc)
            except ValueError:
                scheme_ok = False
            same_path = parts.path.rstrip("/") == request.url.path.rstrip("/") if scheme_ok else False
            if scheme_ok and not same_path:
                redirect_url = _append_out_trade_no(target, safe_out)
                return RedirectResponse(
                    url=redirect_url,
                    status_code=302,
                    headers=_NO_STORE_HEADERS,
                )
        return JSONResponse(
            content={
                "ok": True,
                "out_trade_no": safe_out,
                "message": "支付结果以服务端异步通知为准，请返回用户中心查看订单状态。",
            },
            headers=_NO_STORE_HEADERS,
        )

    return router


def _is_safe_order_no(value: str) -> bool:
    return bool(re.fullmatch(_SAFE_ORDER_RE, value or ""))
