"""End-to-end URL-mode remote-storage selection regressions.

User-facing contract:
* upload succeeded -> return the remote image-bed / R2 URL;
* upload is still pending or retrying -> URL mode keeps waiting, never returns
  the local origin URL early;
* upload recorded a terminal failure -> return the local fallback URL.
"""

from __future__ import annotations

import base64
import io
import os
import threading
import time
from threading import Event

import pytest
from PIL import Image

from services import image_storage_service as storage_module
from services.config import config
from services.image_storage_service import (
    IMAGEBED_UPLOAD_MAX_RETRIES,
    ImageStorageService,
    image_local_path,
)
from services.imagebed_client import ImagebedError
from services.protocol import conversation
from services.protocol.conversation import format_image_result
from services.r2_client import R2Error
from services.storage.image_storage_target_repository import ImageStorageTarget

REMOTE_URL = "https://image.317ak.com/GPT/uploads/2026/12/11/x.png"


def _png_bytes(size: tuple[int, int] = (16, 16)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, (255, 0, 0)).save(buffer, format="PNG")
    return buffer.getvalue()


def _noisy_png_bytes(size: tuple[int, int]) -> bytes:
    buffer = io.BytesIO()
    image = Image.frombytes("RGB", size, os.urandom(size[0] * size[1] * 3))
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _index_item(service: ImageStorageService, rel: str) -> dict[str, object]:
    return service._load_clean_index().get(rel, {})


def _wait_until(predicate, *, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return bool(predicate())


@pytest.fixture()
def fake_imagebed(monkeypatch):
    """Small controllable image-bed double (one worker => deterministic counts)."""

    class FakeImagebedClient:
        upload_error: Exception | None = None
        upload_failures_remaining = 0
        upload_started: Event | None = None
        upload_release: Event | None = None
        upload_attempts = 0
        upload_payload = {
            "id": "img-1",
            "url": REMOTE_URL,
            "path": "2026/12/11/x.png",
            "mime": "image/png",
            "size": 0,
            "width": 16,
            "height": 16,
        }

        def __init__(self, settings=None, *, timeout=None) -> None:  # noqa: ANN001
            self.settings = dict(settings or {})
            self.timeout = timeout
            self.uploads: list[tuple[bytes, str, str]] = []

        def upload_bytes(self, data: bytes, filename: str = "image.png", mime: str = "image/png"):
            FakeImagebedClient.upload_attempts += 1
            if FakeImagebedClient.upload_started is not None:
                FakeImagebedClient.upload_started.set()
            release = FakeImagebedClient.upload_release
            if release is not None and not release.wait(10.0):
                raise ImagebedError("测试未放行上传")
            if FakeImagebedClient.upload_failures_remaining > 0:
                FakeImagebedClient.upload_failures_remaining -= 1
                raise ImagebedError("图床暂时不可用")
            if FakeImagebedClient.upload_error is not None:
                raise FakeImagebedClient.upload_error
            self.uploads.append((bytes(data), filename, mime))
            return dict(FakeImagebedClient.upload_payload)

    monkeypatch.setattr(storage_module, "ImagebedClient", FakeImagebedClient)
    return FakeImagebedClient


@pytest.fixture()
def imagebed_service(tmp_path, monkeypatch, fake_imagebed):
    state: dict[str, object] = {
        "enabled": True,
        "mode": "imagebed",
        "imagebed_base_url": "https://image.317ak.com",
        "imagebed_api_path": "/GPT/api.php",
        "imagebed_token": "secret-test-token",
        "imagebed_max_mb": 0,
        "imagebed_retention_hours": 0,
        "imagebed_cleanup_interval_minutes": 60,
        "imagebed_timeout_seconds": 60,
        "imagebed_async_upload": True,
        "imagebed_delivery_max_edge": 0,
        "imagebed_delivery_quality": 80,
        "imagebed_upload_concurrency": 1,
    }
    monkeypatch.setattr(config, "get_image_storage_settings", lambda: dict(state))
    monkeypatch.setattr(
        storage_module.gateway_client,
        "imagebed_gateway_enabled",
        lambda: False,
    )
    monkeypatch.setattr(
        storage_module,
        "IMAGEBED_UPLOAD_RETRY_DELAYS",
        (0.01, 0.02, 0.03),
    )
    monkeypatch.setattr(storage_module, "IMAGEBED_UPLOAD_PENDING_SCAN_SECS", 0.2)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_SECONDS", raising=False)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_LARGE_SECONDS", raising=False)

    service = ImageStorageService(index_file=tmp_path / "image_index.json")
    service.start_imagebed_upload_worker()
    try:
        yield service
    finally:
        service.stop_imagebed_upload_worker()


# ---------------------------------------------------------------------------
# imagebed async: pending waits; success returns remote; terminal failure local
# ---------------------------------------------------------------------------


def test_url_mode_waits_while_upload_pending_then_returns_remote(
    imagebed_service,
    fake_imagebed,
) -> None:
    fake_imagebed.upload_started = Event()
    fake_imagebed.upload_release = Event()
    image = _png_bytes((48, 32))
    results = []

    def _save() -> None:
        results.append(imagebed_service.save(image, wait_for_remote=True))

    thread = threading.Thread(target=_save, daemon=True)
    thread.start()
    try:
        assert fake_imagebed.upload_started.wait(10.0) is True
        # Still pending: no timer may hand the local URL back.
        time.sleep(0.3)
        assert thread.is_alive()
        assert results == []
    finally:
        fake_imagebed.upload_release.set()
        thread.join(timeout=10.0)

    assert not thread.is_alive()
    assert len(results) == 1
    stored = results[0]
    assert stored.storage == "imagebed"
    assert stored.url == REMOTE_URL
    assert stored.url != imagebed_service._public_url(stored.rel)
    assert _index_item(imagebed_service, stored.rel)["remote_url"] == REMOTE_URL


def test_url_mode_waits_through_retry_and_returns_remote(
    imagebed_service,
    fake_imagebed,
) -> None:
    fake_imagebed.upload_failures_remaining = 1
    stored = imagebed_service.save(_png_bytes((52, 36)), wait_for_remote=True)

    # A retrying upload (imagebed_attempts >= 1, still pending) is not failed.
    assert fake_imagebed.upload_attempts == 2
    assert stored.storage == "imagebed"
    assert stored.url == REMOTE_URL
    item = _index_item(imagebed_service, stored.rel)
    assert item["imagebed"] is True
    assert "imagebed_failed" not in item
    assert "imagebed_pending" not in item


def test_url_mode_returns_local_only_after_retry_budget_exhausted(
    imagebed_service,
    fake_imagebed,
) -> None:
    fake_imagebed.upload_error = ImagebedError("图床服务不可用")
    image = _png_bytes((48, 32))
    stored = imagebed_service.save(image, wait_for_remote=True)

    item = _index_item(imagebed_service, stored.rel)
    assert item["imagebed_failed"] is True
    assert "imagebed_pending" not in item
    assert item["imagebed_attempts"] == IMAGEBED_UPLOAD_MAX_RETRIES + 1
    assert fake_imagebed.upload_attempts == IMAGEBED_UPLOAD_MAX_RETRIES + 1
    assert "图床服务不可用" in str(item["imagebed_error"])
    assert stored.storage == "local"
    assert stored.url == imagebed_service._public_url(stored.rel)
    assert image_local_path(stored.rel).read_bytes() == image


def test_url_mode_oversized_returns_local_after_recorded_give_up(
    imagebed_service,
    fake_imagebed,
    monkeypatch,
) -> None:
    monkeypatch.setattr(storage_module, "IMAGEBED_MAX_UPLOAD_BYTES", 16)
    stored = imagebed_service.save(_noisy_png_bytes((40, 30)), wait_for_remote=True)

    item = _index_item(imagebed_service, stored.rel)
    assert item["imagebed_failed"] is True
    assert item["imagebed_attempts"] == 1
    assert "imagebed_pending" not in item
    assert "超过图床单文件上限" in str(item["imagebed_error"])
    assert fake_imagebed.upload_attempts == 0
    assert stored.storage == "local"
    assert stored.url == imagebed_service._public_url(stored.rel)
    assert image_local_path(stored.rel).is_file()


def test_non_url_save_still_returns_local_immediately_and_uploads_in_background(
    imagebed_service,
    fake_imagebed,
) -> None:
    fake_imagebed.upload_started = Event()
    fake_imagebed.upload_release = Event()
    image = _png_bytes((48, 32))
    started = time.monotonic()
    stored = imagebed_service.save(image)  # b64/non-URL: wait_for_remote=False
    elapsed = time.monotonic() - started

    # The b64 path never exposed a URL, so its existing local-first behavior
    # (and the background upload) must stay unchanged.
    assert elapsed < 2.0
    assert stored.storage == "local"
    assert stored.url == imagebed_service._public_url(stored.rel)
    item = _index_item(imagebed_service, stored.rel)
    assert item["imagebed_pending"] is True
    assert item["remote_url"] == ""
    assert fake_imagebed.upload_started.wait(10.0) is True
    fake_imagebed.upload_release.set()
    assert _wait_until(lambda: _index_item(imagebed_service, stored.rel).get("imagebed") is True)
    assert image_local_path(stored.rel).read_bytes() == image


# ---------------------------------------------------------------------------
# Retrying / non-pending state semantics for the waiter itself
# ---------------------------------------------------------------------------


def test_wait_keeps_retrying_item_pending_not_failed(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("IMAGEBED_URL_WAIT_SECONDS", raising=False)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_LARGE_SECONDS", raising=False)
    service = ImageStorageService(index_file=tmp_path / "image_index.json")
    rel = "2026/12/20/retrying.png"
    remote_url = "https://image.317ak.com/i/retrying.png"
    with service._index_guard():
        items = service._load_clean_index()
        items[rel] = {
            "rel": rel,
            "path": rel,
            "size": 2048,
            "storage": "local",
            "local": True,
            "imagebed": False,
            "imagebed_pending": True,
            "imagebed_attempts": 2,
            "imagebed_next_attempt_at": "2026-12-20 12:00:00",
            "remote_url": "",
        }
        service._save_index(items)

    results: list[dict[str, object] | None] = []
    thread = threading.Thread(
        target=lambda: results.append(service._wait_for_imagebed_remote(rel)),
        daemon=True,
    )
    thread.start()
    try:
        time.sleep(0.2)
        assert thread.is_alive()
        assert results == []
        with service._index_guard():
            items = service._load_clean_index()
            items[rel].update({
                "storage": "imagebed",
                "imagebed": True,
                "imagebed_pending": False,
                "remote_url": remote_url,
            })
            service._save_index(items)
        thread.join(timeout=3.0)
    finally:
        if thread.is_alive():
            with service._index_guard():
                items = service._load_clean_index()
                items[rel].update({"imagebed_pending": False, "remote_url": remote_url})
                service._save_index(items)
            thread.join(timeout=3.0)

    assert not thread.is_alive()
    assert results and results[0] is not None
    assert results[0]["remote_url"] == remote_url


def test_wait_stops_for_non_pending_item_without_remote(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("IMAGEBED_URL_WAIT_SECONDS", raising=False)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_LARGE_SECONDS", raising=False)
    service = ImageStorageService(index_file=tmp_path / "image_index.json")
    rel = "2026/12/20/failed-without-flag.png"
    with service._index_guard():
        items = service._load_clean_index()
        items[rel] = {
            "rel": rel,
            "path": rel,
            "size": 2048,
            "storage": "local",
            "local": True,
            "imagebed": False,
            "imagebed_pending": False,
            "remote_url": "",
        }
        service._save_index(items)

    started = time.monotonic()
    result = service._wait_for_imagebed_remote(rel)
    elapsed = time.monotonic() - started

    # No pending upload and no remote URL is the legacy terminal failure shape:
    # it must not keep the request waiting forever.
    assert result is not None
    assert not result.get("remote_url")
    assert elapsed < 1.0


# ---------------------------------------------------------------------------
# R2: success returns the remote URL; all targets failing returns local
# ---------------------------------------------------------------------------


def _r2_target(target_id: str) -> ImageStorageTarget:
    return ImageStorageTarget(
        id=target_id,
        name=target_id,
        enabled=True,
        account_id="test-account",
        bucket="test-bucket",
        access_key_id="test-key",
        secret_access_key="test-secret",
        prefix="images",
        public_base_url="https://cdn.example.com",
        signed_url_expiry_minutes=60,
        upload_timeout_secs=5,
    )


def _r2_service(tmp_path, monkeypatch, *, fail: bool):
    state = {
        "mode": "r2",
        "enabled": True,
        "public_base_url": "https://free.example.com",
    }
    monkeypatch.setattr(config, "get_image_storage_settings", lambda: dict(state))
    service = ImageStorageService(index_file=tmp_path / "image_index.json")
    attempts: list[str] = []

    class FakeR2Client:
        def upload_bytes(self, key, payload, *, content_type="application/octet-stream"):
            attempts.append(key)
            if fail:
                raise R2Error("上传 R2 对象失败：HTTP 500")
            return {"key": key}

        def close(self) -> None:
            pass

    monkeypatch.setattr(service, "_r2_targets", lambda: [_r2_target("t1"), _r2_target("t2")])
    monkeypatch.setattr(service, "_r2_client", lambda target: FakeR2Client())
    monkeypatch.setattr(
        storage_module.image_storage_target_repository,
        "update_health",
        lambda *args, **kwargs: None,
    )
    return service, attempts


def test_r2_all_targets_fail_url_mode_returns_local_fallback(tmp_path, monkeypatch) -> None:
    service, attempts = _r2_service(tmp_path, monkeypatch, fail=True)
    stored = service.save(_png_bytes((24, 24)), wait_for_remote=True)

    # Both enabled targets were actually attempted before the local fallback.
    assert len(attempts) == 2
    assert stored.storage == "local"
    assert stored.url == service._public_url(stored.rel)
    item = _index_item(service, stored.rel)
    assert item["r2"] is False
    assert item["r2_sync_pending"] is True
    assert "上传 R2 对象失败" in str(item["r2_error"])
    assert image_local_path(stored.rel).is_file()


def test_r2_upload_success_url_mode_returns_remote_url(tmp_path, monkeypatch) -> None:
    service, attempts = _r2_service(tmp_path, monkeypatch, fail=False)
    stored = service.save(_png_bytes((24, 24)), wait_for_remote=True)

    assert len(attempts) == 1
    assert stored.storage == "r2"
    assert stored.url == f"https://cdn.example.com/images/{stored.rel}"
    assert stored.url != service._public_url(stored.rel)
    item = _index_item(service, stored.rel)
    assert item["r2"] is True
    assert item["r2_storage_id"] == "t1"
    assert item["remote_url"] == stored.url


# ---------------------------------------------------------------------------
# conversation: only URL responses request the remote wait
# ---------------------------------------------------------------------------


def test_format_image_result_sets_wait_for_remote_only_for_url_response(monkeypatch) -> None:
    calls: list[bool] = []

    def fake_save(
        data,
        base_url=None,
        deadline_monotonic=None,
        wait_for_remote=False,
    ):
        calls.append(wait_for_remote)
        return "https://image.317ak.com/GPT/uploads/2026/12/11/x.png"

    monkeypatch.setattr(conversation, "save_image_bytes", fake_save)
    monkeypatch.setattr(
        conversation,
        "upscale_image_if_needed",
        lambda data, size: data,
    )
    png = _png_bytes((8, 8))
    payload = base64.b64encode(png).decode("ascii")

    url_result = format_image_result([{"b64_json": payload}], "prompt", "url")
    b64_result = format_image_result([{"b64_json": payload}], "prompt", "b64_json")

    assert calls == [True, False]
    assert url_result["data"][0]["url"] == "https://image.317ak.com/GPT/uploads/2026/12/11/x.png"
    assert base64.b64decode(b64_result["data"][0]["b64_json"]) == png
