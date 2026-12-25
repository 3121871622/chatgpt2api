"""Regression tests for the async call-record persistence path.

``LoggedCall.run`` used to call ``self.log`` (which commits the SQLite row)
directly from the event loop.  A slow or locked database therefore stalled
every other request, and a logging exception replaced an already successful
non-streaming response with a 500.  These tests pin the fixed contract:

* non-streaming logging runs off the event loop and is awaited before the
  response is returned;
* a log-write failure never changes a successful response and never masks a
  handler exception;
* the streaming path still logs exactly once with the same payload shape.
"""

from __future__ import annotations

import asyncio
import time

import pytest
from fastapi import HTTPException
from fastapi.responses import StreamingResponse

from services import log_service as log_service_module
from services.admission import admission_gate
from services.application_database import dispose_database_engine
from services.call_record_service import CallRecordService
from services.log_service import LoggedCall, log_service
from services.storage.call_record_repository import CallRecordRepository


def _call(**overrides) -> LoggedCall:
    values = {
        "identity": {"id": "key-1", "name": "test-key", "role": "user"},
        "endpoint": "/v1/chat/completions",
        "model": "text-model",
        "summary": "文本生成",
        "request_text": "hello log",
    }
    values.update(overrides)
    return LoggedCall(**values)


def _success_payload() -> dict:
    return {
        "id": "chatcmpl-1",
        "_call_status": "success",
        "_account_email": "acc@example.com",
        "_conversation_id": "conv-1",
        "choices": [{"message": {"content": "ok"}}],
    }


def test_slow_log_write_does_not_block_event_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    call = _call()
    captured: list[tuple] = []
    window: dict[str, float] = {}

    def slow_add(*args, **kwargs) -> None:
        window["started"] = time.perf_counter()
        time.sleep(0.25)
        captured.append((args, kwargs))
        window["finished"] = time.perf_counter()

    monkeypatch.setattr(log_service, "add", slow_add)

    async def scenario():
        ticks: list[float] = []
        stop = asyncio.Event()

        async def heartbeat() -> None:
            while not stop.is_set():
                ticks.append(time.perf_counter())
                await asyncio.sleep(0.01)

        heartbeat_task = asyncio.create_task(heartbeat())
        await asyncio.sleep(0.03)  # let the heartbeat establish its baseline
        gate = admission_gate()
        inflight_before = gate.stats()["inflight"]
        result = await call.run(lambda payload: _success_payload(), {})
        inflight_after = gate.stats()["inflight"]
        completed_before_return = len(captured)
        stop.set()
        await heartbeat_task
        return result, ticks, inflight_before, inflight_after, completed_before_return

    result, ticks, inflight_before, inflight_after, completed_before_return = asyncio.run(scenario())

    # The response contract is unchanged, internal marker fields are stripped.
    assert result == {"id": "chatcmpl-1", "choices": [{"message": {"content": "ok"}}]}
    assert inflight_after == inflight_before

    # Persistence was awaited before run() returned, not scheduled fire-and-forget.
    assert completed_before_return == 1
    assert len(captured) == 1
    args, _kwargs = captured[0]
    assert args[0] == "call"
    assert args[1] == "文本生成调用完成"
    detail = args[2]
    assert detail["status"] == "success"
    assert detail["call_id"] == call.call_id
    assert detail["endpoint"] == "/v1/chat/completions"
    assert detail["model"] == "text-model"
    assert detail["account_email"] == "acc@example.com"
    assert detail["conversation_id"] == "conv-1"

    # While the 250 ms log write was in flight, the event loop kept ticking.
    # The old inline call returned zero heartbeat ticks inside that window.
    inside = [tick for tick in ticks if window["started"] <= tick <= window["finished"]]
    assert len(inside) >= 3, "event loop made no progress while the log write was in flight"


def test_log_write_failure_does_not_fail_successful_response(monkeypatch: pytest.MonkeyPatch) -> None:
    warnings: list[object] = []

    def broken_add(*args, **kwargs) -> None:
        raise RuntimeError("database is locked")

    monkeypatch.setattr(log_service, "add", broken_add)
    monkeypatch.setattr(log_service_module.logger, "warning", warnings.append)
    call = _call()
    gate = admission_gate()
    inflight_before = gate.stats()["inflight"]

    async def scenario():
        return await call.run(lambda payload: _success_payload(), {})

    result = asyncio.run(scenario())

    assert result == {"id": "chatcmpl-1", "choices": [{"message": {"content": "ok"}}]}
    # The admission slot must be released even when logging fails.
    assert gate.stats()["inflight"] == inflight_before

    failures = [
        item
        for item in warnings
        if isinstance(item, dict) and item.get("event") == "call_record_persist_failed"
    ]
    assert len(failures) == 1
    failure = failures[0]
    assert failure["call_id"] == call.call_id
    assert failure["endpoint"] == "/v1/chat/completions"
    assert failure["error_type"] == "RuntimeError"
    assert "database is locked" in str(failure["error"])
    # Bounded diagnostics only: no request text / credentials are copied in.
    assert "hello log" not in str(failure)


def test_log_write_failure_does_not_mask_handler_http_exception(monkeypatch: pytest.MonkeyPatch) -> None:
    warnings: list[object] = []
    monkeypatch.setattr(
        log_service,
        "add",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("disk full")),
    )
    monkeypatch.setattr(log_service_module.logger, "warning", warnings.append)
    call = _call()
    gate = admission_gate()
    inflight_before = gate.stats()["inflight"]

    def failing_handler(payload):
        raise HTTPException(status_code=503, detail="upstream unavailable")

    async def scenario():
        with pytest.raises(HTTPException) as excinfo:
            await call.run(failing_handler, {})
        return excinfo.value

    exc = asyncio.run(scenario())

    # The business exception survives; the logging error never replaces it.
    assert exc.status_code == 503
    assert exc.detail == "upstream unavailable"
    assert gate.stats()["inflight"] == inflight_before
    assert any(
        isinstance(item, dict) and item.get("event") == "call_record_persist_failed"
        for item in warnings
    )


def test_log_write_failure_keeps_generic_handler_502_response(monkeypatch: pytest.MonkeyPatch) -> None:
    warnings: list[object] = []
    monkeypatch.setattr(
        log_service,
        "add",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("disk full")),
    )
    monkeypatch.setattr(log_service_module.logger, "warning", warnings.append)
    call = _call()

    def failing_handler(payload):
        raise ValueError("handler exploded")

    async def scenario():
        return await call.run(failing_handler, {})

    response = asyncio.run(scenario())

    assert response.status_code == 502
    assert any(
        isinstance(item, dict) and item.get("event") == "call_record_persist_failed"
        for item in warnings
    )


def test_handler_exception_is_logged_before_it_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[tuple] = []
    monkeypatch.setattr(log_service, "add", lambda *args, **kwargs: captured.append((args, kwargs)))
    call = _call()

    def failing_handler(payload):
        raise HTTPException(status_code=400, detail="bad request")

    async def scenario():
        with pytest.raises(HTTPException):
            await call.run(failing_handler, {})
        return len(captured)

    logged_before_raise = asyncio.run(scenario())

    assert logged_before_raise == 1
    args, _kwargs = captured[0]
    assert args[1] == "文本生成调用失败"
    detail = args[2]
    assert detail["status"] == "failed"
    assert detail["error"] == "bad request"
    assert detail["call_id"] == call.call_id


def test_successful_call_record_is_committed_before_run_returns(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database_url = f"sqlite:///{(tmp_path / 'async-log.db').as_posix()}"
    service = CallRecordService(CallRecordRepository(database_url))
    monkeypatch.setattr(log_service_module, "log_service", service)
    call = _call()
    try:
        async def scenario():
            return await call.run(lambda payload: _success_payload(), {})

        result = asyncio.run(scenario())
        assert result["id"] == "chatcmpl-1"

        items = service.list(type="call", limit=20)
        assert len(items) == 1
        item = items[0]
        assert item["type"] == "call"
        assert item["summary"] == "文本生成调用完成"
        detail = item["detail"]
        assert detail["call_id"] == call.call_id
        assert detail["status"] == "success"
        assert detail["account_email"] == "acc@example.com"
        assert detail["conversation_id"] == "conv-1"
    finally:
        dispose_database_engine(database_url)


def test_streaming_path_still_logs_once_after_body_is_consumed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[tuple] = []
    monkeypatch.setattr(log_service, "add", lambda *args, **kwargs: captured.append((args, kwargs)))
    call = _call()
    chunks = iter([
        {"id": "chunk-1", "choices": [{"delta": {"content": "hi"}}], "_call_status": "success"},
        {"id": "chunk-2", "choices": [], "urls": ["https://example.test/a.png"]},
    ])

    async def scenario():
        response = await call.run(lambda payload: chunks, {})
        body: list[str] = []
        async for part in response.body_iterator:
            body.append(part if isinstance(part, str) else part.decode("utf-8"))
        return response, "".join(body)

    response, body = asyncio.run(scenario())

    assert isinstance(response, StreamingResponse)
    assert "chunk-1" in body and "data: [DONE]" in body
    assert "_call_status" not in body  # internal marker stripped from the wire
    assert len(captured) == 1
    args, _kwargs = captured[0]
    assert args[0] == "call"
    assert args[1] == "文本生成流式调用结束"
    detail = args[2]
    assert detail["status"] == "success"
    assert detail["call_id"] == call.call_id
    assert detail["urls"] == ["https://example.test/a.png"]


def test_empty_stream_logs_off_the_event_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    call = _call()
    captured: list[tuple] = []
    window: dict[str, float] = {}

    def slow_add(*args, **kwargs) -> None:
        window["started"] = time.perf_counter()
        time.sleep(0.2)
        captured.append((args, kwargs))
        window["finished"] = time.perf_counter()

    monkeypatch.setattr(log_service, "add", slow_add)

    async def scenario():
        ticks: list[float] = []
        stop = asyncio.Event()

        async def heartbeat() -> None:
            while not stop.is_set():
                ticks.append(time.perf_counter())
                await asyncio.sleep(0.01)

        heartbeat_task = asyncio.create_task(heartbeat())
        await asyncio.sleep(0.03)
        response = await call.run(lambda payload: iter(()), {})
        body = [part async for part in response.body_iterator]
        stop.set()
        await heartbeat_task
        return response, ticks, body

    response, ticks, body = asyncio.run(scenario())

    assert isinstance(response, StreamingResponse)
    assert "".join(body)
    assert len(captured) == 1
    assert captured[0][0][1] == "文本生成流式调用结束"
    inside = [tick for tick in ticks if window["started"] <= tick <= window["finished"]]
    assert len(inside) >= 2, "event loop made no progress while the empty stream log was being written"
