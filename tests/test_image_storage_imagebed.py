"""Integration tests for ``mode == "imagebed"`` image storage.

The PHP image bed itself is tested over HTTP in ``test_imagebed_client.py``;
here a fake client exercises the catalog/fallback/delete paths plus the
settings, usage, cleanup and background-scheduler wiring.

Two upload paths are covered:

* ``imagebed_async_upload=False`` keeps the legacy synchronous behaviour
  (the default test configuration disables async to pin that contract);
* ``imagebed_async_upload=True`` (the 1.9.50 default) returns a local URL
  immediately for b64/non-URL callers and lets the
  ``imagebed-upload-worker`` daemon push a compressed delivery copy
  afterwards. URL-mode callers wait until the upload either records its
  remote URL or a terminal failure.
"""

from __future__ import annotations

import base64
import io
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Barrier, Event, Lock
from urllib.parse import parse_qs, urlsplit

import pytest
from PIL import Image

from contracts.settings import ImagebedSettingsPatch, ImageStoragePatch
from services import gateway_client
from services import image_storage_service as storage_module
from services.config import (
    _normalize_image_storage_settings,
    _validate_image_storage_settings,
    config,
)
from services.image_storage_service import (
    IMAGEBED_UPLOAD_MAX_RETRIES,
    ImageStorageError,
    ImageStorageService,
    StoredImage,
    build_imagebed_delivery_copy,
    image_storage_service,
    image_local_path,
    imagebed_cleanup_interval_seconds,
    imagebed_delivery_settings,
    run_imagebed_cleanup_once,
    start_imagebed_cleanup_scheduler,
)
from services.imagebed_client import ImagebedError


def _png_bytes(size: tuple[int, int] = (2, 2)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, (255, 0, 0)).save(buffer, format="PNG")
    return buffer.getvalue()


def _noisy_png_bytes(size: tuple[int, int]) -> bytes:
    """Incompressible RGB payload: a PNG WebP conversion is always smaller."""
    buffer = io.BytesIO()
    image = Image.frombytes("RGB", size, os.urandom(size[0] * size[1] * 3))
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _animated_gif_bytes() -> bytes:
    frames = [
        Image.new("RGB", (32, 24), (255, 0, 0)),
        Image.new("RGB", (32, 24), (0, 0, 255)),
    ]
    buffer = io.BytesIO()
    frames[0].save(
        buffer,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=80,
        loop=0,
    )
    return buffer.getvalue()


def _wait_until(predicate, *, timeout: float = 10.0, interval: float = 0.02) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return bool(predicate())


def _index_item(service: ImageStorageService, rel: str) -> dict[str, object]:
    return service._load_clean_index().get(rel, {})


def _uploaded_files(fake) -> list[tuple[bytes, str, str]]:
    return [upload for client in fake.instances for upload in client.uploads]


def _service(tmp_path) -> ImageStorageService:
    return ImageStorageService(index_file=tmp_path / "image_index.json")


class FakeImagebedClient:
    instances: list["FakeImagebedClient"] = []
    upload_error: Exception | None = None
    health_error: Exception | None = None
    stats_error: Exception | None = None
    cleanup_error: Exception | None = None
    delete_error: Exception | None = None
    upload_payload: dict[str, object] = {}
    health_payload: dict[str, object] = {}
    stats_payload: dict[str, object] = {}
    cleanup_payload: dict[str, object] = {}
    # Async-worker controls: fail the next N uploads, pause an upload until the
    # test releases it, synchronise N parallel uploads on a barrier, and expose
    # how many attempts / how much concurrency the workers produced.
    upload_failures_remaining = 0
    upload_started: Event | None = None
    upload_release: Event | None = None
    concurrent_barrier: Barrier | None = None
    upload_attempts = 0
    active_uploads = 0
    max_concurrent_uploads = 0
    _concurrency_lock = Lock()

    def __init__(self, settings=None, *, timeout=None) -> None:  # noqa: ANN001
        self.settings = dict(settings or {})
        self.timeout = timeout
        self.uploads: list[tuple[bytes, str, str]] = []
        self.deleted: list[tuple[str | None, str | None]] = []
        self.cleanup_calls: list[tuple[int, int]] = []
        FakeImagebedClient.instances.append(self)

    def upload_bytes(self, data: bytes, filename: str = "image.png", mime: str = "image/png"):
        with FakeImagebedClient._concurrency_lock:
            FakeImagebedClient.upload_attempts += 1
            FakeImagebedClient.active_uploads += 1
            FakeImagebedClient.max_concurrent_uploads = max(
                FakeImagebedClient.max_concurrent_uploads,
                FakeImagebedClient.active_uploads,
            )
        try:
            if FakeImagebedClient.upload_started is not None:
                FakeImagebedClient.upload_started.set()
            barrier = FakeImagebedClient.concurrent_barrier
            if barrier is not None:
                # Proves N workers reached the upload concurrently.
                barrier.wait(timeout=10.0)
            release = FakeImagebedClient.upload_release
            if release is not None and not release.wait(10.0):
                raise ImagebedError("测试未放行上传")
            if FakeImagebedClient.upload_failures_remaining > 0:
                FakeImagebedClient.upload_failures_remaining -= 1
                raise FakeImagebedClient.upload_error or ImagebedError("图床服务不可用")
            if FakeImagebedClient.upload_error is not None:
                raise FakeImagebedClient.upload_error
            self.uploads.append((bytes(data), filename, mime))
            return dict(FakeImagebedClient.upload_payload)
        finally:
            with FakeImagebedClient._concurrency_lock:
                FakeImagebedClient.active_uploads -= 1

    def health(self):
        if FakeImagebedClient.health_error is not None:
            raise FakeImagebedClient.health_error
        return dict(FakeImagebedClient.health_payload)

    def stats(self):
        if FakeImagebedClient.stats_error is not None:
            raise FakeImagebedClient.stats_error
        return dict(FakeImagebedClient.stats_payload)

    def cleanup(self, max_mb: int = 0, retention_hours: int = 0):
        if FakeImagebedClient.cleanup_error is not None:
            raise FakeImagebedClient.cleanup_error
        self.cleanup_calls.append((max_mb, retention_hours))
        return dict(FakeImagebedClient.cleanup_payload)

    def delete(self, *, id: str | None = None, path: str | None = None):
        if FakeImagebedClient.delete_error is not None:
            raise FakeImagebedClient.delete_error
        self.deleted.append((id, path))
        return {"deleted": True}

    @classmethod
    def last(cls) -> "FakeImagebedClient":
        assert cls.instances, "fake imagebed client was never constructed"
        return cls.instances[-1]


def _reset_fake(cls: type[FakeImagebedClient]) -> None:
    cls.instances.clear()
    cls.upload_error = None
    cls.health_error = None
    cls.stats_error = None
    cls.cleanup_error = None
    cls.delete_error = None
    cls.upload_failures_remaining = 0
    cls.upload_started = None
    cls.upload_release = None
    cls.concurrent_barrier = None
    cls.upload_attempts = 0
    cls.active_uploads = 0
    cls.max_concurrent_uploads = 0
    cls.upload_payload = {
        "id": "img-1",
        "url": "https://image.317ak.com/GPT/uploads/2026/12/11/x.png",
        "path": "2026/12/11/x.png",
        "mime": "image/png",
        "size": 0,
        "width": 2,
        "height": 2,
        "thumb_url": "https://image.317ak.com/GPT/thumbs/x.png",
    }
    cls.health_payload = {
        "ok": True,
        "storage_writable": True,
        "php": "8.2.20",
        "formats": ["png", "jpg", "webp"],
    }
    cls.stats_payload = {
        "images": 12,
        "thumbs": 12,
        "total_files": 24,
        "total_bytes": 1048576,
        "total_mb": 1.0,
        "oldest_at": "2026-12-01 00:00:00",
        "newest_at": "2026-12-11 12:00:00",
        "by_day": [{"date": "2026-12-11", "count": 2, "bytes": 4096}],
    }
    cls.cleanup_payload = {
        "removed": 5,
        "freed_mb": 8.5,
        "after": {
            "images": 7,
            "thumbs": 7,
            "total_files": 14,
            "total_bytes": 524288,
            "total_mb": 0.5,
            "oldest_at": "2026-12-05 00:00:00",
            "newest_at": "2026-12-11 12:00:00",
            "by_day": [],
        },
    }


@pytest.fixture()
def fake_imagebed(monkeypatch):
    _reset_fake(FakeImagebedClient)
    monkeypatch.setattr(storage_module, "ImagebedClient", FakeImagebedClient)
    return FakeImagebedClient


@pytest.fixture()
def imagebed_store(monkeypatch):
    """Synchronous (legacy) image-bed configuration used by the sync tests.

    Async upload is the new default; these tests cover the rollback path an
    operator gets by setting ``imagebed_async_upload=false``.
    """
    state: dict[str, object] = _normalize_image_storage_settings(
        {
            "enabled": True,
            "mode": "imagebed",
            "imagebed_base_url": "https://image.317ak.com",
            "imagebed_api_path": "/GPT/api.php",
            "imagebed_token": "stored-token",
            "imagebed_max_mb": 100,
            "imagebed_retention_hours": 24,
            "imagebed_cleanup_interval_minutes": 60,
            "imagebed_timeout_seconds": 60,
            "imagebed_async_upload": False,
        }
    )
    monkeypatch.setattr(config, "get_image_storage_settings", lambda: dict(state))

    def _update(data: dict[str, object]) -> dict[str, object]:
        image_storage = data.get("image_storage")
        if isinstance(image_storage, dict):
            normalized = _normalize_image_storage_settings(image_storage)
            _validate_image_storage_settings(normalized)
            state.clear()
            state.update(normalized)
        return dict(state)

    monkeypatch.setattr(config, "update", _update)
    return state


@pytest.fixture()
def async_imagebed_store(monkeypatch):
    """1.9.50 async configuration: local answer first, worker uploads later."""
    state: dict[str, object] = _normalize_image_storage_settings(
        {
            "enabled": True,
            "mode": "imagebed",
            "imagebed_base_url": "https://image.317ak.com",
            "imagebed_api_path": "/GPT/api.php",
            "imagebed_token": "stored-token",
            "imagebed_max_mb": 0,
            "imagebed_retention_hours": 0,
            "imagebed_cleanup_interval_minutes": 60,
            "imagebed_timeout_seconds": 60,
            "imagebed_async_upload": True,
            "imagebed_delivery_max_edge": 400,
            "imagebed_delivery_quality": 80,
            "imagebed_upload_concurrency": 2,
        }
    )
    monkeypatch.setattr(config, "get_image_storage_settings", lambda: dict(state))
    # Keep the retry tests fast while preserving the real retry budget shape.
    monkeypatch.setattr(
        storage_module,
        "IMAGEBED_UPLOAD_RETRY_DELAYS",
        (0.01, 0.02, 0.03),
    )
    monkeypatch.setattr(storage_module, "IMAGEBED_UPLOAD_PENDING_SCAN_SECS", 0.2)
    return state


@pytest.fixture()
def async_service(tmp_path, fake_imagebed, async_imagebed_store):
    service = _service(tmp_path)
    try:
        yield service
    finally:
        service.stop_imagebed_upload_worker()


@pytest.fixture()
def uploading_service(async_service):
    """Async service with the background upload worker already running."""
    async_service.start_imagebed_upload_worker()
    return async_service


@pytest.fixture()
def pending_service(async_service):
    """Async service whose uploader is not started, so saves stay pending."""
    return async_service


# ---------------------------------------------------------------------------
# save / upload / fallback
# ---------------------------------------------------------------------------


def test_save_uploads_to_imagebed(tmp_path, fake_imagebed, imagebed_store) -> None:
    service = _service(tmp_path)
    image = _png_bytes((2, 2))
    stored = service.save(image)

    assert stored.storage == "imagebed"
    assert stored.url == "https://image.317ak.com/GPT/uploads/2026/12/11/x.png"
    assert stored.size == len(image)
    client = fake_imagebed.last()
    assert len(client.uploads) == 1
    uploaded_data, filename, mime = client.uploads[0]
    assert uploaded_data == image
    assert filename == stored.rel.split("/")[-1]
    assert mime == "image/png"

    item = service._load_clean_index()[stored.rel]
    assert item["storage"] == "imagebed"
    assert item["imagebed"] is True
    assert item["local"] is False
    assert item["remote_url"] == stored.url
    assert item["imagebed_id"] == "img-1"
    assert item["imagebed_path"] == "2026/12/11/x.png"
    assert item["thumb_url"].endswith("/GPT/thumbs/x.png")
    assert not image_local_path(stored.rel).is_file()


def test_save_falls_back_to_local_when_imagebed_fails(tmp_path, fake_imagebed, imagebed_store) -> None:
    fake_imagebed.upload_error = ImagebedError("图床服务不可用")
    service = _service(tmp_path)
    stored = service.save(_png_bytes((3, 2)))

    assert stored.storage == "local"
    assert stored.url == service._public_url(stored.rel)
    item = service._load_clean_index()[stored.rel]
    assert item["storage"] == "local"
    assert item["local"] is True
    assert item["imagebed"] is False
    assert item["imagebed_fallback"] is True
    assert "图床服务不可用" in str(item["imagebed_error"])
    assert image_local_path(stored.rel).is_file()


def test_list_items_uses_imagebed_remote_url(tmp_path, fake_imagebed, imagebed_store) -> None:
    service = _service(tmp_path)
    stored = service.save(_png_bytes((4, 2)))
    listed = {item["rel"]: item for item in service.list_items("")}
    assert stored.rel in listed
    assert listed[stored.rel]["url"] == stored.url
    assert listed[stored.rel]["storage"] == "imagebed"


def test_get_bytes_downloads_from_imagebed(tmp_path, fake_imagebed, imagebed_store, monkeypatch) -> None:
    service = _service(tmp_path)
    stored = service.save(_png_bytes((5, 2)))
    calls: list[str] = []

    def _download(url: str, *, timeout: float = 60) -> bytes:
        calls.append(url)
        return b"downloaded-from-imagebed"

    monkeypatch.setattr(storage_module, "download_imagebed_bytes", _download)
    assert service.get_bytes(stored.rel) == b"downloaded-from-imagebed"
    assert calls == [stored.url]


def test_delete_removes_imagebed_object(tmp_path, fake_imagebed, imagebed_store) -> None:
    service = _service(tmp_path)
    stored = service.save(_png_bytes((6, 2)))

    assert service.delete(stored.rel) is True
    assert fake_imagebed.last().deleted == [("img-1", "2026/12/11/x.png")]
    assert stored.rel not in service._load_clean_index()


def test_delete_is_best_effort_when_imagebed_delete_fails(tmp_path, fake_imagebed, imagebed_store) -> None:
    service = _service(tmp_path)
    stored = service.save(_png_bytes((7, 2)))
    fake_imagebed.delete_error = ImagebedError("图床删除失败")

    assert service.delete(stored.rel) is True
    assert stored.rel not in service._load_clean_index()


def test_gallery_row_marks_imagebed_assets_available() -> None:
    from services.gallery_view import gallery_row

    row = gallery_row(
        {
            "path": "2026/12/11/a.png",
            "url": "https://image.317ak.com/GPT/uploads/2026/12/11/a.png",
            "size": 128,
            "created_at": "2026-12-11 10:00:00",
            "storage": "imagebed",
            "local": False,
            "webdav": False,
            "imagebed": True,
        },
        base_url="https://pool.example.com",
        tags=[],
        retention_hours=24,
    )
    assert row["storage"] == "imagebed"
    assert row["available"] is True
    assert row["imagebed"] is True
    assert row["expired"] is False
    assert row["url"] == "https://image.317ak.com/GPT/uploads/2026/12/11/a.png"


# ---------------------------------------------------------------------------
# settings / test / usage / cleanup
# ---------------------------------------------------------------------------


def test_imagebed_settings_view_masks_token(tmp_path, imagebed_store) -> None:
    view = _service(tmp_path).imagebed_settings()
    assert view["enabled"] is True
    assert view["base_url"] == "https://image.317ak.com"
    assert view["api_path"] == "/GPT/api.php"
    assert view["token"] == ""
    assert view["has_token"] is True
    assert view["max_mb"] == 100
    assert view["retention_hours"] == 24
    assert view["cleanup_interval_minutes"] == 60
    assert view["timeout_seconds"] == 60


def test_save_imagebed_settings_enables_mode(tmp_path, imagebed_store) -> None:
    service = _service(tmp_path)
    result = service.save_imagebed_settings(
        {
            "enabled": True,
            "base_url": "https://img.example.com/",
            "api_path": "GPT/api.php",
            "token": "brand-new-token",
            "max_mb": 2048,
            "retention_hours": 168,
            "cleanup_interval_minutes": 30,
            "timeout_seconds": 90,
        }
    )
    assert result["enabled"] is True
    assert result["base_url"] == "https://img.example.com"
    assert result["api_path"] == "/GPT/api.php"
    assert result["has_token"] is True
    assert result["max_mb"] == 2048
    assert result["retention_hours"] == 168
    assert result["cleanup_interval_minutes"] == 30
    assert result["timeout_seconds"] == 90
    assert imagebed_store["mode"] == "imagebed"
    assert imagebed_store["imagebed_token"] == "brand-new-token"


def test_save_imagebed_settings_keeps_token_when_blank(tmp_path, imagebed_store) -> None:
    service = _service(tmp_path)
    service.save_imagebed_settings({"base_url": "https://img2.example.com"})
    assert imagebed_store["imagebed_token"] == "stored-token"
    assert imagebed_store["imagebed_base_url"] == "https://img2.example.com"


def test_save_imagebed_settings_keeps_token_when_masked(tmp_path, imagebed_store) -> None:
    service = _service(tmp_path)
    service.save_imagebed_settings({"token": "••••••"})
    assert imagebed_store["imagebed_token"] == "stored-token"


def test_save_imagebed_settings_clear_token(tmp_path, imagebed_store) -> None:
    service = _service(tmp_path)
    service.save_imagebed_settings({"enabled": False})
    result = service.save_imagebed_settings({"clear_token": True})
    assert result["has_token"] is False
    assert imagebed_store["imagebed_token"] == ""


def test_save_imagebed_settings_cannot_clear_token_while_enabled(
    tmp_path,
    imagebed_store,
) -> None:
    service = _service(tmp_path)
    with pytest.raises(ImageStorageError, match="API 令牌"):
        service.save_imagebed_settings({"clear_token": True})
    assert imagebed_store["imagebed_token"] == "stored-token"


def test_save_imagebed_settings_disables_storage(tmp_path, imagebed_store) -> None:
    service = _service(tmp_path)
    result = service.save_imagebed_settings({"enabled": False})
    assert result["enabled"] is False
    assert imagebed_store["mode"] == "local"
    assert imagebed_store["enabled"] is False


def test_save_imagebed_settings_validates_required_fields(tmp_path, imagebed_store) -> None:
    imagebed_store["imagebed_token"] = ""
    imagebed_store["imagebed_base_url"] = ""
    service = _service(tmp_path)
    with pytest.raises(ImageStorageError, match="图床域名"):
        service.save_imagebed_settings({"enabled": True})


def test_test_imagebed_reports_health(tmp_path, fake_imagebed, imagebed_store) -> None:
    result = _service(tmp_path).test_imagebed()
    assert result["ok"] is True
    assert result["storage"] is True
    assert result["php"] == "8.2.20"
    assert result["formats"] == ["png", "jpg", "webp"]
    assert result["latency_ms"] >= 0
    assert result["message"] == "连接成功"


def test_test_imagebed_reports_failure(tmp_path, fake_imagebed, imagebed_store) -> None:
    fake_imagebed.health_error = ImagebedError("连接图床失败：图床域名错误")
    result = _service(tmp_path).test_imagebed()
    assert result["ok"] is False
    assert "图床域名错误" in result["message"]
    assert result["storage"] is False


def test_test_imagebed_reports_unwritable_storage(tmp_path, fake_imagebed, imagebed_store) -> None:
    fake_imagebed.health_payload = {
        "ok": True,
        "storage_writable": False,
        "php": "8.2.20",
        "formats": [],
    }
    result = _service(tmp_path).test_imagebed()
    assert result["ok"] is False
    assert "存储目录不可写" in result["message"]


def test_imagebed_usage_normalizes_payload(tmp_path, fake_imagebed, imagebed_store) -> None:
    fake_imagebed.stats_payload = {
        "images": "12",
        "thumbs": 12,
        "total_files": 24,
        "total_bytes": "1048576",
        "total_mb": "1.0",
        "oldest_at": "2026-12-01 00:00:00",
        "newest_at": "",
        "by_day": [{"date": "2026-12-11", "count": "2", "bytes": "4096"}, "junk"],
    }
    usage = _service(tmp_path).imagebed_usage()
    assert usage["images"] == 12
    assert usage["total_bytes"] == 1048576
    assert usage["total_mb"] == 1.0
    assert usage["newest_at"] is None
    assert usage["by_day"] == [{"date": "2026-12-11", "count": 2, "bytes": 4096}]


def test_imagebed_usage_error_is_storage_error(tmp_path, fake_imagebed, imagebed_store) -> None:
    fake_imagebed.stats_error = ImagebedError("图床请求失败：HTTP 500")
    with pytest.raises(ImageStorageError, match="HTTP 500"):
        _service(tmp_path).imagebed_usage()


def test_imagebed_cleanup_uses_configured_policy(tmp_path, fake_imagebed, imagebed_store) -> None:
    result = _service(tmp_path).imagebed_cleanup()
    client = fake_imagebed.last()
    assert client.cleanup_calls == [(100, 24)]
    assert result["removed"] == 5
    assert result["freed_mb"] == 8.5
    assert result["after"]["images"] == 7


def test_imagebed_cleanup_requires_imagebed_mode(tmp_path, imagebed_store) -> None:
    imagebed_store["mode"] = "local"
    imagebed_store["enabled"] = False
    with pytest.raises(ImageStorageError, match="未启用"):
        _service(tmp_path).imagebed_cleanup()


# ---------------------------------------------------------------------------
# config normalization / contracts
# ---------------------------------------------------------------------------


def test_config_normalizes_imagebed_defaults() -> None:
    normalized = _normalize_image_storage_settings(
        {
            "enabled": True,
            "mode": "imagebed",
            "imagebed_base_url": "https://image.317ak.com/",
            "imagebed_token": "  tok  ",
        }
    )
    assert normalized["mode"] == "imagebed"
    assert normalized["imagebed_base_url"] == "https://image.317ak.com"
    assert normalized["imagebed_api_path"] == "/GPT/api.php"
    assert normalized["imagebed_token"] == "tok"
    assert normalized["imagebed_public_base"] == ""
    assert normalized["imagebed_max_mb"] == 0
    assert normalized["imagebed_retention_hours"] == 0
    assert normalized["imagebed_cleanup_interval_minutes"] == 60
    assert normalized["imagebed_timeout_seconds"] == 60
    # 1.9.50 async upload + delivery-copy compression defaults.
    assert normalized["imagebed_async_upload"] is True
    assert normalized["imagebed_delivery_max_edge"] == 2048
    assert normalized["imagebed_delivery_quality"] == 88
    # 1.9.51 parallel upload workers.
    assert normalized["imagebed_upload_concurrency"] == 4


def test_config_clamps_imagebed_numbers() -> None:
    normalized = _normalize_image_storage_settings(
        {
            "enabled": True,
            "mode": "imagebed",
            "imagebed_base_url": "https://image.317ak.com",
            "imagebed_token": "tok",
            "imagebed_max_mb": -5,
            "imagebed_retention_hours": 999999,
            "imagebed_cleanup_interval_minutes": 1,
            "imagebed_timeout_seconds": 9999,
            "imagebed_async_upload": "off",
            "imagebed_delivery_max_edge": -1,
            "imagebed_delivery_quality": 999,
            "imagebed_upload_concurrency": 0,
        }
    )
    assert normalized["imagebed_max_mb"] == 0
    assert normalized["imagebed_retention_hours"] == 87_600
    assert normalized["imagebed_cleanup_interval_minutes"] == 5
    assert normalized["imagebed_timeout_seconds"] == 300
    assert normalized["imagebed_async_upload"] is False
    assert normalized["imagebed_delivery_max_edge"] == 0
    assert normalized["imagebed_delivery_quality"] == 100
    assert normalized["imagebed_upload_concurrency"] == 1

    clamped_low = _normalize_image_storage_settings(
        {
            "enabled": True,
            "mode": "imagebed",
            "imagebed_base_url": "https://image.317ak.com",
            "imagebed_token": "tok",
            "imagebed_async_upload": "on",
            "imagebed_delivery_max_edge": 99_999,
            "imagebed_delivery_quality": 10,
            "imagebed_upload_concurrency": 99,
        }
    )
    assert clamped_low["imagebed_async_upload"] is True
    assert clamped_low["imagebed_delivery_max_edge"] == 16_384
    assert clamped_low["imagebed_delivery_quality"] == 50
    assert clamped_low["imagebed_upload_concurrency"] == 32


def test_config_resets_imagebed_mode_when_disabled() -> None:
    normalized = _normalize_image_storage_settings(
        {
            "enabled": False,
            "mode": "imagebed",
            "imagebed_base_url": "https://image.317ak.com",
            "imagebed_token": "tok",
        }
    )
    assert normalized["mode"] == "local"


def test_config_validates_imagebed_required_fields() -> None:
    with pytest.raises(ValueError, match="图床域名"):
        _validate_image_storage_settings(
            {"enabled": True, "mode": "imagebed", "imagebed_token": "tok"}
        )
    with pytest.raises(ValueError, match="API 令牌"):
        _validate_image_storage_settings(
            {
                "enabled": True,
                "mode": "imagebed",
                "imagebed_base_url": "https://image.317ak.com",
            }
        )
    _validate_image_storage_settings(
        {
            "enabled": True,
            "mode": "imagebed",
            "imagebed_base_url": "https://image.317ak.com",
            "imagebed_token": "tok",
        }
    )


def test_contracts_accept_imagebed_mode() -> None:
    patch = ImageStoragePatch(mode="imagebed", imagebed_base_url="https://image.317ak.com")
    assert patch.mode == "imagebed"
    assert patch.imagebed_async_upload is True
    assert patch.imagebed_delivery_max_edge == 2048
    assert patch.imagebed_delivery_quality == 88
    assert patch.imagebed_upload_concurrency == 4
    with_concurrency = ImageStoragePatch(imagebed_upload_concurrency=8)
    assert with_concurrency.imagebed_upload_concurrency == 8
    settings_patch = ImagebedSettingsPatch(
        enabled=True,
        base_url="https://image.317ak.com",
        api_path="/GPT/api.php",
        max_mb=10,
        retention_hours=12,
        cleanup_interval_minutes=30,
        timeout_seconds=45,
    )
    dumped = settings_patch.model_dump(exclude_unset=True)
    assert dumped["max_mb"] == 10
    with pytest.raises(ValueError):
        ImagebedSettingsPatch(cleanup_interval_minutes=1)
    with pytest.raises(ValueError):
        ImagebedSettingsPatch(timeout_seconds=1)
    with pytest.raises(ValueError):
        ImageStoragePatch(imagebed_delivery_quality=49)
    with pytest.raises(ValueError):
        ImageStoragePatch(imagebed_delivery_max_edge=16_385)
    with pytest.raises(ValueError):
        ImageStoragePatch(imagebed_upload_concurrency=0)
    with pytest.raises(ValueError):
        ImageStoragePatch(imagebed_upload_concurrency=33)
    assert ImageStoragePatch(imagebed_upload_concurrency=32).imagebed_upload_concurrency == 32


def test_settings_management_exposes_async_imagebed_fields() -> None:
    from services.settings_management_service import _FIELD_SPECS

    assert _FIELD_SPECS["image_storage.imagebed_async_upload"]["default"] is True
    max_edge = _FIELD_SPECS["image_storage.imagebed_delivery_max_edge"]
    assert max_edge["default"] == 2048
    assert max_edge["min"] == 0
    quality = _FIELD_SPECS["image_storage.imagebed_delivery_quality"]
    assert quality["default"] == 88
    assert quality["min"] == 50
    assert quality["max"] == 100
    concurrency = _FIELD_SPECS["image_storage.imagebed_upload_concurrency"]
    assert concurrency["default"] == 4
    assert concurrency["min"] == 1
    assert concurrency["max"] == 32
    assert concurrency["unit"] == "个"


# ---------------------------------------------------------------------------
# scheduled cleanup
# ---------------------------------------------------------------------------


def test_cleanup_interval_seconds_is_clamped() -> None:
    assert imagebed_cleanup_interval_seconds({"imagebed_cleanup_interval_minutes": 60}) == 3600.0
    assert imagebed_cleanup_interval_seconds({"imagebed_cleanup_interval_minutes": 1}) == 300.0
    assert imagebed_cleanup_interval_seconds({"imagebed_cleanup_interval_minutes": 99999}) == 10_080 * 60.0


def test_run_imagebed_cleanup_once_skips_outside_imagebed_mode(monkeypatch) -> None:
    monkeypatch.setattr(
        config,
        "get_image_storage_settings",
        lambda: {"mode": "r2", "enabled": True},
    )
    result = run_imagebed_cleanup_once()
    assert result == {"skipped": True, "reason": "mode", "removed": 0, "freed_mb": 0.0}


def test_run_imagebed_cleanup_once_skips_without_policy(monkeypatch) -> None:
    monkeypatch.setattr(
        config,
        "get_image_storage_settings",
        lambda: {
            "mode": "imagebed",
            "enabled": True,
            "imagebed_max_mb": 0,
            "imagebed_retention_hours": 0,
        },
    )
    result = run_imagebed_cleanup_once()
    assert result == {"skipped": True, "reason": "policy", "removed": 0, "freed_mb": 0.0}


def test_run_imagebed_cleanup_once_runs_cleanup(monkeypatch) -> None:
    monkeypatch.setattr(
        config,
        "get_image_storage_settings",
        lambda: {
            "mode": "imagebed",
            "enabled": True,
            "imagebed_max_mb": 100,
            "imagebed_retention_hours": 0,
        },
    )
    calls: list[bool] = []

    def _cleanup() -> dict[str, object]:
        calls.append(True)
        return {"removed": 2, "freed_mb": 1.5, "after": None}

    monkeypatch.setattr(image_storage_service, "imagebed_cleanup", _cleanup)
    result = run_imagebed_cleanup_once()
    assert calls == [True]
    assert result == {"skipped": False, "ok": True, "removed": 2, "freed_mb": 1.5}


def test_run_imagebed_cleanup_once_survives_errors(monkeypatch) -> None:
    monkeypatch.setattr(
        config,
        "get_image_storage_settings",
        lambda: {
            "mode": "imagebed",
            "enabled": True,
            "imagebed_max_mb": 100,
            "imagebed_retention_hours": 0,
        },
    )

    def _cleanup() -> dict[str, object]:
        raise ImageStorageError("图床请求失败：HTTP 500")

    monkeypatch.setattr(image_storage_service, "imagebed_cleanup", _cleanup)
    result = run_imagebed_cleanup_once()
    assert result["skipped"] is False
    assert result["ok"] is False
    assert "HTTP 500" in str(result["error"])


def test_cleanup_scheduler_runs_and_stops() -> None:
    stop_event = Event()
    runs: list[float] = []
    thread = start_imagebed_cleanup_scheduler(
        stop_event,
        startup_delay_secs=0.0,
        interval_provider=lambda: 0.05,
        runner=lambda: runs.append(time.monotonic()) or {"skipped": True},
    )
    try:
        deadline = time.monotonic() + 3.0
        while len(runs) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert len(runs) >= 2
    finally:
        stop_event.set()
        thread.join(timeout=5)
    assert not thread.is_alive()


def test_cleanup_scheduler_survives_runner_errors() -> None:
    stop_event = Event()
    attempts: list[int] = []

    def _runner() -> dict[str, object]:
        attempts.append(1)
        raise RuntimeError("boom")

    thread = start_imagebed_cleanup_scheduler(
        stop_event,
        startup_delay_secs=0.0,
        interval_provider=lambda: 0.05,
        runner=_runner,
    )
    try:
        deadline = time.monotonic() + 3.0
        while len(attempts) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert len(attempts) >= 2
        assert thread.is_alive()
    finally:
        stop_event.set()
        thread.join(timeout=5)
    assert not thread.is_alive()


def test_cleanup_scheduler_respects_stop_before_first_run() -> None:
    stop_event = Event()
    stop_event.set()
    runs: list[int] = []
    thread = start_imagebed_cleanup_scheduler(
        stop_event,
        startup_delay_secs=30.0,
        runner=lambda: runs.append(1) or {"skipped": True},
    )
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert runs == []


def test_cleanup_scheduler_startup_also_starts_async_upload_worker() -> None:
    """The app lifespan only calls this factory: it must start the uploader."""
    image_storage_service.stop_imagebed_upload_worker()
    stop_event = Event()
    thread = start_imagebed_cleanup_scheduler(stop_event, startup_delay_secs=30.0)
    try:
        desired = image_storage_service._imagebed_upload_concurrency()
        workers = [
            worker
            for worker in image_storage_service._imagebed_upload_threads
            if worker.is_alive()
        ]
        assert len(workers) == desired
        assert all(worker.name == "imagebed-upload-worker" for worker in workers)
    finally:
        stop_event.set()
        thread.join(timeout=5)
        image_storage_service.stop_imagebed_upload_worker()


# ---------------------------------------------------------------------------
# async upload (imagebed_async_upload=True, the 1.9.50 default)
# ---------------------------------------------------------------------------


def test_async_save_returns_local_url_before_upload_finishes(
    async_service,
    fake_imagebed,
) -> None:
    fake_imagebed.upload_started = Event()
    fake_imagebed.upload_release = Event()
    async_service.start_imagebed_upload_worker()
    image = _png_bytes((48, 32))
    stored = None
    started = time.monotonic()
    stored = async_service.save(image)
    elapsed = time.monotonic() - started

    # The generation path must not wait on the ~11-15KB/s international link.
    assert stored is not None
    assert elapsed < 2.0
    assert stored.storage == "local"
    assert stored.url == async_service._public_url(stored.rel)
    item = _index_item(async_service, stored.rel)
    assert item["storage"] == "local"
    assert item["local"] is True
    assert item["imagebed"] is False
    assert item["imagebed_pending"] is True
    assert item["remote_url"] == ""
    assert image_local_path(stored.rel).read_bytes() == image

    assert fake_imagebed.upload_started.wait(10.0) is True
    fake_imagebed.upload_release.set()
    assert _wait_until(lambda: _index_item(async_service, stored.rel).get("imagebed") is True)
    assert "imagebed_pending" not in _index_item(async_service, stored.rel)


def test_async_save_wait_for_remote_returns_imagebed_url(
    uploading_service,
    fake_imagebed,
) -> None:
    """URL-mode responses must hand out the imagebed link, not the origin one."""
    image = _png_bytes((48, 32))
    stored = uploading_service.save(image, wait_for_remote=True)

    assert stored.storage == "imagebed"
    assert stored.url == "https://image.317ak.com/GPT/uploads/2026/12/11/x.png"
    assert stored.url != uploading_service._public_url(stored.rel)
    item = _index_item(uploading_service, stored.rel)
    assert item["imagebed"] is True
    assert item["remote_url"] == stored.url


def test_async_save_wait_for_remote_keeps_waiting_while_upload_is_pending(
    uploading_service,
    fake_imagebed,
    event_recorder,
) -> None:
    """A pending upload is not a failure: URL mode waits for the remote link."""
    fake_imagebed.upload_started = Event()
    fake_imagebed.upload_release = Event()
    image = _png_bytes((48, 32))
    results: list[StoredImage] = []
    errors: list[BaseException] = []

    def _save() -> None:
        try:
            results.append(uploading_service.save(image, wait_for_remote=True))
        except BaseException as exc:  # noqa: BLE001 - surfaced by the assertion below
            errors.append(exc)

    thread = threading.Thread(target=_save, daemon=True)
    thread.start()
    try:
        assert fake_imagebed.upload_started.wait(10.0) is True
        # The upload is still in flight: no timer may answer with a local URL.
        time.sleep(0.3)
        assert thread.is_alive()
        assert results == []
        assert errors == []
    finally:
        fake_imagebed.upload_release.set()
        thread.join(timeout=10.0)

    assert not thread.is_alive()
    assert errors == []
    assert len(results) == 1
    stored = results[0]
    assert stored.storage == "imagebed"
    assert stored.url == "https://image.317ak.com/GPT/uploads/2026/12/11/x.png"
    assert stored.url != uploading_service._public_url(stored.rel)
    assert event_recorder.named("imagebed_url_wait_timeout") == []


def test_async_worker_uploads_compressed_delivery_copy(
    uploading_service,
    fake_imagebed,
    async_imagebed_store,
) -> None:
    async_imagebed_store["imagebed_delivery_max_edge"] = 400
    image = _noisy_png_bytes((1200, 900))
    stored = uploading_service.save(image)

    assert _wait_until(lambda: _index_item(uploading_service, stored.rel).get("imagebed") is True)
    item = _index_item(uploading_service, stored.rel)
    assert item["storage"] == "imagebed"
    assert item["imagebed"] is True
    assert item["imagebed_id"] == "img-1"
    assert item["imagebed_path"] == "2026/12/11/x.png"
    assert item["remote_url"] == "https://image.317ak.com/GPT/uploads/2026/12/11/x.png"
    assert item["thumb_url"].endswith("/GPT/thumbs/x.png")
    assert item["imagebed_uploaded_at"]
    assert "imagebed_pending" not in item
    assert "imagebed_attempts" not in item
    # The local original is kept byte-identical; the delivery copy is separate.
    assert image_local_path(stored.rel).read_bytes() == image
    assert item["size"] == len(image)
    assert item["local"] is True

    uploads = _uploaded_files(fake_imagebed)
    assert len(uploads) == 1
    delivery, filename, mime = uploads[0]
    assert filename.endswith(".webp")
    assert mime == "image/webp"
    assert len(delivery) < len(image)
    with Image.open(io.BytesIO(delivery)) as delivery_image:
        assert max(delivery_image.size) <= 400
    # Slow international link: async uploads must allow at least 300s.
    assert fake_imagebed.instances[-1].timeout >= 300


def test_async_delivery_max_edge_zero_uploads_original(
    uploading_service,
    fake_imagebed,
    async_imagebed_store,
) -> None:
    async_imagebed_store["imagebed_delivery_max_edge"] = 0
    image = _png_bytes((64, 48))
    stored = uploading_service.save(image)

    assert _wait_until(lambda: _index_item(uploading_service, stored.rel).get("imagebed") is True)
    uploads = _uploaded_files(fake_imagebed)
    assert len(uploads) == 1
    delivery, filename, mime = uploads[0]
    assert delivery == image
    assert filename.endswith(".png")
    assert mime == "image/png"


def test_async_animated_gif_is_uploaded_uncompressed(
    uploading_service,
    fake_imagebed,
) -> None:
    image = _animated_gif_bytes()
    stored = uploading_service.save(image)

    assert _wait_until(lambda: _index_item(uploading_service, stored.rel).get("imagebed") is True)
    uploads = _uploaded_files(fake_imagebed)
    assert len(uploads) == 1
    delivery, filename, mime = uploads[0]
    assert delivery == image
    assert filename.endswith(".gif")
    assert mime == "image/gif"


def test_async_delivery_copy_falls_back_to_original_when_compression_fails() -> None:
    payload = b"not-an-image-at-all"
    assert build_imagebed_delivery_copy(payload, max_edge=256, quality=88) == (payload, "")
    assert build_imagebed_delivery_copy(payload, max_edge=0, quality=88) == (payload, "")


def test_delivery_copy_keeps_4k_resolution_and_lowers_quality() -> None:
    """4K upscales must stay 4K in the delivery copy (cap raised to 4096) and
    use the reduced large-copy quality so the narrow upload stays feasible."""
    upscaled = _noisy_png_bytes((3840, 2160))
    delivery, extension = build_imagebed_delivery_copy(upscaled, max_edge=4096, quality=88)

    assert extension == ".webp"
    with Image.open(io.BytesIO(delivery)) as image:
        assert image.size == (3840, 2160)
        # Same pixels encoded at the caller quality would be clearly larger:
        # the large-copy branch must have reduced it.
        reference = io.BytesIO()
        image.save(reference, format="WEBP", quality=88, method=4)
    assert len(delivery) <= len(reference.getvalue())
    assert len(delivery) < len(upscaled)


def test_async_delivery_settings_clamp() -> None:
    assert imagebed_delivery_settings({}) == (2048, 88)
    assert imagebed_delivery_settings(
        {"imagebed_delivery_max_edge": -10, "imagebed_delivery_quality": 999}
    ) == (0, 100)
    assert imagebed_delivery_settings(
        {"imagebed_delivery_max_edge": 99_999, "imagebed_delivery_quality": 1}
    ) == (16_384, 50)


def test_async_transient_failure_is_retried_then_uploaded(
    uploading_service,
    fake_imagebed,
) -> None:
    fake_imagebed.upload_failures_remaining = 2
    stored = uploading_service.save(_png_bytes((70, 50)))

    assert _wait_until(lambda: _index_item(uploading_service, stored.rel).get("imagebed") is True)
    assert fake_imagebed.upload_attempts == 3
    assert _index_item(uploading_service, stored.rel)["storage"] == "imagebed"


def test_async_upload_gives_up_after_retry_budget_and_keeps_local(
    uploading_service,
    fake_imagebed,
) -> None:
    fake_imagebed.upload_failures_remaining = 99
    image = _png_bytes((80, 60))
    stored = uploading_service.save(image)

    assert _wait_until(
        lambda: _index_item(uploading_service, stored.rel).get("imagebed_failed") is True,
        timeout=15.0,
    )
    item = _index_item(uploading_service, stored.rel)
    assert item["imagebed_failed"] is True
    assert item["imagebed_attempts"] == IMAGEBED_UPLOAD_MAX_RETRIES + 1
    assert "图床服务不可用" in str(item["imagebed_error"])
    assert "imagebed_pending" not in item
    assert item["storage"] == "local"
    assert item["local"] is True
    assert item["imagebed"] is False
    assert image_local_path(stored.rel).read_bytes() == image
    assert fake_imagebed.upload_attempts == IMAGEBED_UPLOAD_MAX_RETRIES + 1
    # The pending asset is listed and downloadable from the local copy.
    listed = {row["rel"]: row for row in uploading_service.list_items("")}
    assert listed[stored.rel]["url"] == uploading_service._public_url(stored.rel)
    assert uploading_service.get_bytes(stored.rel) == image


def test_async_startup_scan_resumes_pending_uploads(
    pending_service,
    fake_imagebed,
) -> None:
    image = _png_bytes((90, 70))
    stored = pending_service.save(image)
    assert _index_item(pending_service, stored.rel).get("imagebed_pending") is True
    assert fake_imagebed.upload_attempts == 0

    # A fresh service instance on the same index simulates a restart: its
    # worker startup scan must pick the persisted pending entry up.
    restarted = ImageStorageService(index_file=pending_service.index_file)
    try:
        restarted.start_imagebed_upload_worker()
        assert _wait_until(
            lambda: _index_item(restarted, stored.rel).get("imagebed") is True
        )
    finally:
        restarted.stop_imagebed_upload_worker()
    assert fake_imagebed.upload_attempts == 1


def test_async_pending_item_lists_local_url_and_stays_available(
    pending_service,
) -> None:
    from services.gallery_view import gallery_row

    stored = pending_service.save(_png_bytes((100, 80)))
    listed = {row["rel"]: row for row in pending_service.list_items("")}
    row = listed[stored.rel]
    assert row["url"] == pending_service._public_url(stored.rel)
    assert row["storage"] == "local"
    assert row["local"] is True
    assert row["imagebed"] is False

    gallery = gallery_row(row, base_url="", tags=[], retention_hours=24)
    assert gallery["available"] is True
    assert gallery["expired"] is False
    assert gallery["storage"] == "local"


def test_async_pending_item_get_bytes_reads_local_copy(
    pending_service,
    monkeypatch,
) -> None:
    image = _png_bytes((110, 90))
    stored = pending_service.save(image)

    def _must_not_download(*args, **kwargs):  # noqa: ANN002, ANN003
        raise AssertionError("pending item must be served from the local copy")

    monkeypatch.setattr(storage_module, "download_imagebed_bytes", _must_not_download)
    assert pending_service.get_bytes(stored.rel) == image


def test_async_delete_pending_item_removes_local_copy(
    pending_service,
    fake_imagebed,
) -> None:
    stored = pending_service.save(_png_bytes((120, 100)))
    assert image_local_path(stored.rel).is_file()

    assert pending_service.delete(stored.rel) is True
    assert stored.rel not in pending_service._load_clean_index()
    assert not image_local_path(stored.rel).is_file()
    # Nothing was uploaded, so no remote delete is required.
    assert _uploaded_files(fake_imagebed) == []


def test_async_uploaded_item_keeps_imagebed_storage_and_local_fallback(
    uploading_service,
    fake_imagebed,
) -> None:
    stored = uploading_service.save(_noisy_png_bytes((800, 600)))
    assert _wait_until(lambda: _index_item(uploading_service, stored.rel).get("imagebed") is True)

    listed = {row["rel"]: row for row in uploading_service.list_items("")}
    row = listed[stored.rel]
    assert row["url"] == "https://image.317ak.com/GPT/uploads/2026/12/11/x.png"
    assert row["storage"] == "imagebed"
    assert row["local"] is True
    assert image_local_path(stored.rel).is_file()


def test_async_worker_start_is_idempotent(async_service, async_imagebed_store) -> None:
    assert async_imagebed_store["imagebed_upload_concurrency"] == 2
    first = async_service.start_imagebed_upload_worker()
    second = async_service.start_imagebed_upload_worker()
    assert len(first) == 2
    assert first == second
    assert len({id(thread) for thread in second}) == 2
    assert all(thread.is_alive() for thread in second)
    async_service.stop_imagebed_upload_worker()
    assert not any(thread.is_alive() for thread in second)


# ---------------------------------------------------------------------------
# worker concurrency (1.9.51)
# ---------------------------------------------------------------------------


def test_async_upload_concurrency_config_is_read(async_service, async_imagebed_store) -> None:
    async_imagebed_store["imagebed_upload_concurrency"] = 1
    threads = async_service.start_imagebed_upload_worker()
    assert len(threads) == 1

    # Raising the setting at runtime reconciles the pool without a restart.
    async_imagebed_store["imagebed_upload_concurrency"] = 3
    scaled = async_service.start_imagebed_upload_worker()
    assert len(scaled) == 3
    assert scaled[:1] == threads  # the first worker is reused, not restarted
    assert all(thread.is_alive() for thread in scaled)

    async_service.stop_imagebed_upload_worker()
    assert not any(thread.is_alive() for thread in scaled)


def test_async_upload_concurrency_accepts_32(async_service, async_imagebed_store) -> None:
    async_imagebed_store["imagebed_upload_concurrency"] = 32
    assert async_service._imagebed_upload_concurrency() == 32


def test_async_parallel_uploads_use_multiple_workers(
    async_service,
    async_imagebed_store,
    fake_imagebed,
) -> None:
    async_imagebed_store["imagebed_upload_concurrency"] = 3
    # Three workers must reach upload_bytes simultaneously; the barrier only
    # releases when all three are inside the fake client.
    fake_imagebed.concurrent_barrier = Barrier(3)
    try:
        async_service.start_imagebed_upload_worker()
        stored = [
            async_service.save(_png_bytes((201, 101))),
            async_service.save(_png_bytes((202, 102))),
            async_service.save(_png_bytes((203, 103))),
        ]
        assert _wait_until(
            lambda: all(
                _index_item(async_service, image.rel).get("imagebed") is True
                for image in stored
            ),
            timeout=15.0,
        )
    finally:
        fake_imagebed.concurrent_barrier = None

    uploads = _uploaded_files(fake_imagebed)
    assert len(uploads) == 3
    assert len({filename for _, filename, _ in uploads}) == 3  # no duplicate upload
    assert fake_imagebed.upload_attempts == 3
    assert fake_imagebed.max_concurrent_uploads >= 3


def test_async_same_rel_is_not_uploaded_concurrently(uploading_service, fake_imagebed) -> None:
    fake_imagebed.upload_started = Event()
    fake_imagebed.upload_release = Event()
    stored = uploading_service.save(_png_bytes((77, 61)))

    assert fake_imagebed.upload_started.wait(10.0) is True
    # While one worker holds the asset, neither an explicit enqueue nor the
    # periodic pending scan may hand it to another worker.
    assert stored.rel in uploading_service._imagebed_upload_inflight
    assert uploading_service._enqueue_imagebed_upload(stored.rel) is False
    assert uploading_service._requeue_pending_imagebed_uploads() == 0
    assert _index_item(uploading_service, stored.rel).get("imagebed_pending") is True

    fake_imagebed.upload_release.set()
    assert _wait_until(
        lambda: _index_item(uploading_service, stored.rel).get("imagebed") is True
    )
    assert fake_imagebed.upload_attempts == 1


# ---------------------------------------------------------------------------
# Go-gateway upload delegation (1.9.54)
# ---------------------------------------------------------------------------

_GATEWAY_SUCCESS_PAYLOAD: dict[str, object] = {
    "ok": True,
    "url": "https://image.317ak.com/GPT/uploads/2026/12/16/x.png",
    "rel": "2026/12/16/x.png",
    "attempts": 1,
    "elapsed_ms": 17,
    "id": "gw-img-1",
    "path": "2026/12/16/x.png",
    "thumb_url": "https://image.317ak.com/GPT/thumbs/x.png",
    "mime": "image/webp",
    "size": 123,
    "width": 2,
    "height": 2,
}


class _GatewayState:
    def __init__(self) -> None:
        self.lock = Lock()
        self.requests: list[dict[str, object]] = []
        self.status = 200
        self.payload: dict[str, object] = dict(_GATEWAY_SUCCESS_PAYLOAD)
        self.delay = 0.0
        # Route-specific replies (path -> (status, payload)); the default
        # status/payload above keeps the 1.9.54 upload tests unchanged.
        self.routes: dict[str, tuple[int, dict[str, object]]] = {}

    def set_route(
        self,
        path: str,
        payload: dict[str, object],
        *,
        status: int = 200,
    ) -> None:
        with self.lock:
            self.routes[path] = (status, dict(payload))


class _GatewayHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return

    def _handle(self) -> None:
        length = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(length) if length else b""
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            payload = None
        parsed = urlsplit(self.path)
        state: _GatewayState = self.server.state  # type: ignore[attr-defined]
        with state.lock:
            state.requests.append({
                "method": self.command,
                "path": self.path,
                "query": parse_qs(parsed.query),
                "headers": {key.lower(): value for key, value in self.headers.items()},
                "payload": payload,
            })
            route = state.routes.get(parsed.path)
            if route is not None:
                status, route_payload = route
                response = dict(route_payload)
            else:
                status = state.status
                response = dict(state.payload)
            delay = state.delay
        if delay:
            time.sleep(delay)
        raw = json.dumps(response).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        except OSError:
            # The client may have timed out and closed the connection; the
            # stub must not fail loudly for that expected path.
            pass

    do_GET = _handle
    do_POST = _handle


class _GatewayServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], state: _GatewayState) -> None:
        super().__init__(address, _GatewayHandler)
        self.state = state


@pytest.fixture()
def gateway_stub(monkeypatch):
    """Run a stub Go gateway and point the env (and client snapshot) at it.

    Environment changes go through the function-scoped ``monkeypatch``
    instance so test-body overrides are undone first (LIFO), then these
    fixture defaults.  A manual restore here would race with
    ``monkeypatch.setenv`` and leak GATEWAY_TOKEN into later tests.
    """
    state = _GatewayState()
    server = _GatewayServer(("127.0.0.1", 0), state)
    thread = threading.Thread(
        target=server.serve_forever,
        kwargs={"poll_interval": 0.05},
        daemon=True,
    )
    thread.start()
    monkeypatch.setenv("GATEWAY_URL", f"http://127.0.0.1:{server.server_address[1]}")
    monkeypatch.setenv("GATEWAY_TOKEN", "test-gateway-token-0123456789")
    monkeypatch.setenv("QINGMENG_IMAGEBED_VIA_GATEWAY", "1")
    monkeypatch.delenv("QINGMENG_IMAGEBED_GATEWAY_TIMEOUT_SECS", raising=False)
    gateway_client._cfg._refresh()
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


class _EventRecorder:
    def __init__(self) -> None:
        self.events: list[dict[str, object]] = []

    def _record(self, level: str, message: object) -> None:
        if isinstance(message, dict):
            self.events.append({"level": level, **message})

    def debug(self, message: object) -> None:
        self._record("debug", message)

    def info(self, message: object) -> None:
        self._record("info", message)

    def warning(self, message: object) -> None:
        self._record("warning", message)

    def error(self, message: object) -> None:
        self._record("error", message)

    def named(self, name: str) -> list[dict[str, object]]:
        return [event for event in self.events if event.get("event") == name]


@pytest.fixture()
def event_recorder(monkeypatch):
    recorder = _EventRecorder()
    monkeypatch.setattr(storage_module, "logger", recorder)
    return recorder


def test_async_gateway_upload_success_skips_python_upload(
    uploading_service,
    fake_imagebed,
    gateway_stub,
    event_recorder,
) -> None:
    image = _noisy_png_bytes((300, 200))
    stored = uploading_service.save(image)

    assert _wait_until(
        lambda: event_recorder.named("imagebed_async_upload_done"),
        timeout=10.0,
    )
    item = _index_item(uploading_service, stored.rel)
    assert item["storage"] == "imagebed"
    assert item["imagebed"] is True
    assert item["imagebed_id"] == "gw-img-1"
    assert item["imagebed_path"] == "2026/12/16/x.png"
    assert item["remote_url"] == "https://image.317ak.com/GPT/uploads/2026/12/16/x.png"
    assert item["thumb_url"] == "https://image.317ak.com/GPT/thumbs/x.png"
    assert item["imagebed_size"] == 123
    assert "imagebed_pending" not in item
    assert image_local_path(stored.rel).read_bytes() == image

    # The Python image-bed client must not be constructed or called at all.
    assert fake_imagebed.instances == []
    assert fake_imagebed.upload_attempts == 0

    assert len(gateway_stub.requests) == 1
    request = gateway_stub.requests[0]
    assert request["path"] == "/v1/imagebed/upload"
    assert request["headers"]["x-gateway-token"] == "test-gateway-token-0123456789"
    payload = request["payload"]
    assert payload["rel"] == stored.rel
    assert payload["base_url"] == "https://image.317ak.com"
    assert payload["api_path"] == "/GPT/api.php"
    assert payload["token"] == "stored-token"
    assert payload["timeout_secs"] == 300
    # A compressed delivery copy has different bytes/extension -> inline upload.
    assert payload["filename"].endswith(".webp")
    assert payload["content_type"] == "image/webp"
    delivery = base64.b64decode(payload["content_b64"])
    assert delivery != image
    assert len(delivery) < len(image)
    with Image.open(io.BytesIO(delivery)) as delivery_image:
        assert max(delivery_image.size) <= 400

    gateway_done = event_recorder.named("imagebed_gateway_upload_done")
    assert len(gateway_done) == 1
    assert gateway_done[0]["rel"] == stored.rel
    assert gateway_done[0]["attempts"] == 1
    assert gateway_done[0]["elapsed_ms"] == 17
    assert event_recorder.named("imagebed_gateway_fallback") == []
    assert len(event_recorder.named("imagebed_async_upload_done")) == 1


def test_async_gateway_upload_original_uses_rel_only(
    uploading_service,
    fake_imagebed,
    gateway_stub,
    event_recorder,
    async_imagebed_store,
) -> None:
    async_imagebed_store["imagebed_delivery_max_edge"] = 0
    stored = uploading_service.save(_png_bytes((64, 48)))

    assert _wait_until(
        lambda: event_recorder.named("imagebed_async_upload_done"),
        timeout=10.0,
    )
    payload = gateway_stub.requests[0]["payload"]
    assert payload["rel"] == stored.rel
    assert payload["timeout_secs"] == 300
    # Max-edge 0 means the local original is the delivery copy: the gateway
    # streams it from disk by rel, so Python sends no bytes over localhost.
    assert "content_b64" not in payload
    assert "filename" not in payload
    assert "content_type" not in payload
    assert fake_imagebed.upload_attempts == 0
    item = _index_item(uploading_service, stored.rel)
    assert item["imagebed_id"] == "gw-img-1"
    assert item["imagebed_size"] == 123


def test_async_gateway_failure_falls_back_to_python_once(
    uploading_service,
    fake_imagebed,
    gateway_stub,
    event_recorder,
) -> None:
    gateway_stub.status = 502
    gateway_stub.payload = {
        "ok": False,
        "error": "imagebed HTTP 500: upstream overloaded",
        "attempts": 2,
        "elapsed_ms": 31,
    }
    stored = uploading_service.save(_png_bytes((48, 32)))

    assert _wait_until(
        lambda: event_recorder.named("imagebed_async_upload_done"),
        timeout=10.0,
    )
    item = _index_item(uploading_service, stored.rel)
    # The Python fallback produced the URL, not the gateway response.
    assert item["imagebed"] is True
    assert item["imagebed_id"] == "img-1"
    assert item["remote_url"] == "https://image.317ak.com/GPT/uploads/2026/12/11/x.png"
    assert fake_imagebed.upload_attempts == 1
    assert len(gateway_stub.requests) == 1

    fallbacks = event_recorder.named("imagebed_gateway_fallback")
    assert len(fallbacks) == 1
    assert fallbacks[0]["rel"] == stored.rel
    assert "HTTP 502" in str(fallbacks[0]["error"])
    assert "upstream overloaded" in str(fallbacks[0]["error"])
    assert "stored-token" not in str(fallbacks[0]["error"])
    assert event_recorder.named("imagebed_gateway_upload_done") == []
    assert len(event_recorder.named("imagebed_async_upload_done")) == 1


def test_async_gateway_timeout_falls_back_to_python(
    uploading_service,
    fake_imagebed,
    gateway_stub,
    event_recorder,
    monkeypatch,
) -> None:
    gateway_stub.delay = 0.9
    monkeypatch.setenv("QINGMENG_IMAGEBED_GATEWAY_TIMEOUT_SECS", "0.2")
    stored = uploading_service.save(_png_bytes((52, 36)))

    assert _wait_until(
        lambda: event_recorder.named("imagebed_async_upload_done"),
        timeout=10.0,
    )
    item = _index_item(uploading_service, stored.rel)
    assert item["imagebed"] is True
    assert item["remote_url"] == "https://image.317ak.com/GPT/uploads/2026/12/11/x.png"
    assert fake_imagebed.upload_attempts == 1
    assert len(gateway_stub.requests) == 1
    fallbacks = event_recorder.named("imagebed_gateway_fallback")
    assert len(fallbacks) == 1
    assert "请求失败" in str(fallbacks[0]["error"])
    gateway_stub.delay = 0.0


def test_async_gateway_switch_off_uses_python(
    uploading_service,
    fake_imagebed,
    gateway_stub,
    event_recorder,
    monkeypatch,
) -> None:
    monkeypatch.setenv("QINGMENG_IMAGEBED_VIA_GATEWAY", "0")
    stored = uploading_service.save(_png_bytes((56, 40)))

    assert _wait_until(
        lambda: event_recorder.named("imagebed_async_upload_done"),
        timeout=10.0,
    )
    assert gateway_stub.requests == []
    assert fake_imagebed.upload_attempts == 1
    assert event_recorder.named("imagebed_gateway_fallback") == []
    item = _index_item(uploading_service, stored.rel)
    assert item["imagebed_id"] == "img-1"


def test_async_without_gateway_token_uses_python(
    uploading_service,
    fake_imagebed,
    gateway_stub,
    event_recorder,
    monkeypatch,
) -> None:
    monkeypatch.setenv("GATEWAY_TOKEN", "")
    stored = uploading_service.save(_png_bytes((60, 44)))

    assert _wait_until(
        lambda: event_recorder.named("imagebed_async_upload_done"),
        timeout=10.0,
    )
    assert gateway_stub.requests == []
    assert fake_imagebed.upload_attempts == 1
    assert event_recorder.named("imagebed_gateway_fallback") == []
    assert _index_item(uploading_service, stored.rel)["imagebed_id"] == "img-1"


def test_async_gateway_success_wait_for_remote_returns_gateway_url(
    uploading_service,
    fake_imagebed,
    gateway_stub,
) -> None:
    stored = uploading_service.save(_png_bytes((58, 42)), wait_for_remote=True)

    assert stored.storage == "imagebed"
    assert stored.url == "https://image.317ak.com/GPT/uploads/2026/12/16/x.png"
    item = _index_item(uploading_service, stored.rel)
    assert item["imagebed"] is True
    assert item["remote_url"] == stored.url
    assert fake_imagebed.upload_attempts == 0
    assert len(gateway_stub.requests) == 1


def test_async_both_paths_fail_keeps_existing_retry_schedule(
    uploading_service,
    fake_imagebed,
    gateway_stub,
    event_recorder,
) -> None:
    gateway_stub.status = 502
    gateway_stub.payload = {
        "ok": False,
        "error": "imagebed HTTP 500: upstream overloaded",
        "attempts": 2,
        "elapsed_ms": 31,
    }
    fake_imagebed.upload_error = ImagebedError("图床服务不可用")
    stored = uploading_service.save(_png_bytes((62, 46)))

    assert _wait_until(
        lambda: event_recorder.named("imagebed_upload_gave_up"),
        timeout=15.0,
    )
    item = _index_item(uploading_service, stored.rel)
    assert item["imagebed_failed"] is True
    assert item["imagebed_attempts"] == IMAGEBED_UPLOAD_MAX_RETRIES + 1
    assert "图床服务不可用" in str(item["imagebed_error"])
    assert item["storage"] == "local"
    assert image_local_path(stored.rel).is_file()

    # One gateway try + one Python fallback per worker attempt; the worker's
    # own 30/120/300s retry schedule (3 retries + initial) is unchanged.
    worker_attempts = IMAGEBED_UPLOAD_MAX_RETRIES + 1
    assert len(gateway_stub.requests) == worker_attempts
    assert fake_imagebed.upload_attempts == worker_attempts
    assert len(event_recorder.named("imagebed_gateway_fallback")) == worker_attempts
    assert len(event_recorder.named("imagebed_upload_retry_scheduled")) == worker_attempts - 1
    assert len(event_recorder.named("imagebed_upload_gave_up")) == 1
    assert event_recorder.named("imagebed_async_upload_done") == []


# ---------------------------------------------------------------------------
# URL-mode wait: large images get a longer window (1.9.56)
# ---------------------------------------------------------------------------


def _seed_imagebed_index_item(
    service: ImageStorageService,
    rel: str,
    **fields: object,
) -> None:
    with service._index_guard():
        items = service._load_clean_index()
        item: dict[str, object] = {
            "rel": rel,
            "path": rel,
            "size": 0,
            "storage": "local",
            "local": True,
            "imagebed": False,
            "imagebed_pending": True,
            "remote_url": "",
        }
        item.update(fields)
        items[rel] = item
        service._save_index(items)


def test_imagebed_url_wait_seconds_defaults_to_waiting_for_terminal_state(
    tmp_path,
    monkeypatch,
) -> None:
    service = _service(tmp_path)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_SECONDS", raising=False)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_LARGE_SECONDS", raising=False)
    threshold = storage_module.IMAGEBED_URL_WAIT_LARGE_MIN_BYTES

    assert threshold == 6 * 1024 * 1024
    # 0 means no cap: URL mode keeps waiting while the upload is pending and
    # only stops for remote success or a recorded terminal failure.
    assert storage_module.IMAGEBED_URL_WAIT_SECS == 0.0
    assert storage_module.IMAGEBED_URL_WAIT_LARGE_SECS == 0.0
    assert service._imagebed_url_wait_seconds() == 0.0
    assert service._imagebed_url_wait_seconds(threshold - 1) == 0.0
    assert service._imagebed_url_wait_seconds(threshold) == 0.0
    assert service._imagebed_url_wait_seconds(10 * 1024 * 1024) == 0.0


def test_imagebed_url_wait_seconds_env_overrides(tmp_path, monkeypatch) -> None:
    service = _service(tmp_path)
    large = storage_module.IMAGEBED_URL_WAIT_LARGE_MIN_BYTES
    monkeypatch.delenv("IMAGEBED_URL_WAIT_SECONDS", raising=False)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_LARGE_SECONDS", raising=False)

    # No explicit cap by default (0 = wait for the upload's terminal state).
    assert service._imagebed_url_wait_seconds(0) == 0.0
    assert service._imagebed_url_wait_seconds(large) == 0.0

    # Global override wins for every size (including large images).
    monkeypatch.setenv("IMAGEBED_URL_WAIT_SECONDS", "45")
    assert service._imagebed_url_wait_seconds(0) == 45.0
    assert service._imagebed_url_wait_seconds(large) == 45.0

    # Without the global override, the large-only override applies >= base.
    monkeypatch.delenv("IMAGEBED_URL_WAIT_SECONDS")
    monkeypatch.setenv("IMAGEBED_URL_WAIT_LARGE_SECONDS", "300")
    assert service._imagebed_url_wait_seconds(0) == 0.0
    assert service._imagebed_url_wait_seconds(large) == 300.0

    monkeypatch.setenv("IMAGEBED_URL_WAIT_LARGE_SECONDS", "30")
    assert service._imagebed_url_wait_seconds(large) == 30.0

    # Global override still has priority when both env vars are set.
    monkeypatch.setenv("IMAGEBED_URL_WAIT_SECONDS", "60")
    monkeypatch.setenv("IMAGEBED_URL_WAIT_LARGE_SECONDS", "300")
    assert service._imagebed_url_wait_seconds(large) == 60.0

    # Global 0 = no cap (wait for the terminal upload state).
    monkeypatch.setenv("IMAGEBED_URL_WAIT_SECONDS", "0")
    assert service._imagebed_url_wait_seconds(0) == 0.0
    assert service._imagebed_url_wait_seconds(large) == 0.0

    # Invalid large override falls back to the no-cap default.
    monkeypatch.delenv("IMAGEBED_URL_WAIT_SECONDS")
    monkeypatch.setenv("IMAGEBED_URL_WAIT_LARGE_SECONDS", "not-a-number")
    assert service._imagebed_url_wait_seconds(large) == 0.0


def test_wait_for_imagebed_remote_uses_large_window_for_large_item(
    tmp_path,
    monkeypatch,
    event_recorder,
) -> None:
    service = _service(tmp_path)
    monkeypatch.setattr(storage_module, "IMAGEBED_URL_WAIT_SECS", 0.15)
    monkeypatch.setattr(storage_module, "IMAGEBED_URL_WAIT_LARGE_SECS", 0.7)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_SECONDS", raising=False)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_LARGE_SECONDS", raising=False)
    rel = "2026/12/16/large.png"
    size = storage_module.IMAGEBED_URL_WAIT_LARGE_MIN_BYTES
    _seed_imagebed_index_item(service, rel, size=size)

    results: list[dict[str, object] | None] = []
    thread = threading.Thread(
        target=lambda: results.append(service._wait_for_imagebed_remote(rel)),
        daemon=True,
    )
    thread.start()
    try:
        # Past the 0.15s base window: only the 0.7s large window keeps waiting.
        time.sleep(0.3)
        assert thread.is_alive()
        _seed_imagebed_index_item(
            service,
            rel,
            size=size,
            storage="imagebed",
            imagebed=True,
            imagebed_pending=False,
            remote_url="https://image.317ak.com/i/large.png",
        )
        thread.join(timeout=3.0)
    finally:
        if thread.is_alive():
            _seed_imagebed_index_item(
                service,
                rel,
                size=size,
                remote_url="https://image.317ak.com/i/large.png",
            )
            thread.join(timeout=3.0)
    assert not thread.is_alive()
    assert results and results[0] is not None
    assert results[0]["remote_url"] == "https://image.317ak.com/i/large.png"
    assert event_recorder.named("imagebed_url_wait_timeout") == []


def test_wait_for_imagebed_remote_recomputes_when_large_item_appears_late(
    tmp_path,
    monkeypatch,
) -> None:
    service = _service(tmp_path)
    monkeypatch.setattr(storage_module, "IMAGEBED_URL_WAIT_SECS", 0.15)
    monkeypatch.setattr(storage_module, "IMAGEBED_URL_WAIT_LARGE_SECS", 0.9)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_SECONDS", raising=False)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_LARGE_SECONDS", raising=False)
    rel = "2026/12/16/late.png"
    size = storage_module.IMAGEBED_URL_WAIT_LARGE_MIN_BYTES

    results: list[dict[str, object] | None] = []
    thread = threading.Thread(
        target=lambda: results.append(service._wait_for_imagebed_remote(rel)),
        daemon=True,
    )
    thread.start()
    try:
        # First pass starts with the 0.15s base window; the item appears while
        # that window is still open, so the 0.9s large window must take over.
        time.sleep(0.05)
        _seed_imagebed_index_item(service, rel, size=size)
        time.sleep(0.3)
        assert thread.is_alive()
        _seed_imagebed_index_item(
            service,
            rel,
            size=size,
            storage="imagebed",
            imagebed=True,
            imagebed_pending=False,
            remote_url="https://image.317ak.com/i/late.png",
        )
        thread.join(timeout=3.0)
    finally:
        if thread.is_alive():
            _seed_imagebed_index_item(
                service,
                rel,
                size=size,
                remote_url="https://image.317ak.com/i/late.png",
            )
            thread.join(timeout=3.0)
    assert not thread.is_alive()
    assert results and results[0] is not None
    assert results[0]["remote_url"] == "https://image.317ak.com/i/late.png"


def test_wait_for_imagebed_remote_timeout_logs_event(
    tmp_path,
    monkeypatch,
    event_recorder,
) -> None:
    service = _service(tmp_path)
    monkeypatch.setattr(storage_module, "IMAGEBED_URL_WAIT_SECS", 0.1)
    monkeypatch.setattr(storage_module, "IMAGEBED_URL_WAIT_LARGE_SECS", 0.5)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_SECONDS", raising=False)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_LARGE_SECONDS", raising=False)
    rel = "2026/12/16/small.png"
    size = 2 * 1024 * 1024
    _seed_imagebed_index_item(service, rel, size=size)

    started = time.monotonic()
    result = service._wait_for_imagebed_remote(rel)
    elapsed = time.monotonic() - started

    assert result is not None and not result.get("remote_url")
    assert elapsed >= 0.08
    events = event_recorder.named("imagebed_url_wait_timeout")
    assert len(events) == 1
    event = events[0]
    assert event["level"] == "warning"
    assert event["rel"] == rel
    assert event["size_bytes"] == size
    assert event["wait_secs"] == 0.1
    assert event["elapsed_ms"] >= 80


def test_wait_for_imagebed_remote_logs_slow_success(
    tmp_path,
    monkeypatch,
    event_recorder,
) -> None:
    service = _service(tmp_path)
    monkeypatch.setattr(storage_module, "IMAGEBED_URL_WAIT_SECS", 1.0)
    monkeypatch.setattr(storage_module, "IMAGEBED_URL_WAIT_LARGE_SECS", 2.0)
    monkeypatch.setattr(storage_module, "IMAGEBED_URL_WAIT_SLOW_LOG_SECS", 0.05)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_SECONDS", raising=False)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_LARGE_SECONDS", raising=False)
    rel = "2026/12/16/slow.png"
    size = 1024 * 1024
    _seed_imagebed_index_item(service, rel, size=size)

    results: list[dict[str, object] | None] = []
    thread = threading.Thread(
        target=lambda: results.append(service._wait_for_imagebed_remote(rel)),
        daemon=True,
    )
    thread.start()
    try:
        time.sleep(0.12)
        _seed_imagebed_index_item(
            service,
            rel,
            size=size,
            storage="imagebed",
            imagebed=True,
            imagebed_pending=False,
            remote_url="https://image.317ak.com/i/slow.png",
        )
        thread.join(timeout=3.0)
    finally:
        if thread.is_alive():
            _seed_imagebed_index_item(
                service,
                rel,
                size=size,
                remote_url="https://image.317ak.com/i/slow.png",
            )
            thread.join(timeout=3.0)
    assert not thread.is_alive()
    assert results and results[0] is not None
    events = event_recorder.named("imagebed_url_wait_done")
    assert len(events) == 1
    event = events[0]
    assert event["level"] == "info"
    assert event["rel"] == rel
    assert event["size_bytes"] == size
    assert event["waited_ms"] >= 50
    assert event["url"] == "https://image.317ak.com/i/slow.png"
    assert event_recorder.named("imagebed_url_wait_timeout") == []


def test_async_url_wait_returns_local_only_after_worker_gives_up(
    uploading_service,
    fake_imagebed,
    event_recorder,
) -> None:
    """Only a recorded terminal failure may hand back the local fallback URL."""
    fake_imagebed.upload_error = ImagebedError("图床服务不可用")
    image = _png_bytes((48, 32))
    stored = uploading_service.save(image, wait_for_remote=True)

    item = _index_item(uploading_service, stored.rel)
    assert item["imagebed_failed"] is True
    assert "imagebed_pending" not in item
    assert item["imagebed_attempts"] == IMAGEBED_UPLOAD_MAX_RETRIES + 1
    assert item["storage"] == "local"
    assert stored.storage == "local"
    assert stored.url == uploading_service._public_url(stored.rel)
    assert image_local_path(stored.rel).read_bytes() == image
    assert len(event_recorder.named("imagebed_upload_gave_up")) == 1
    assert len(event_recorder.named("imagebed_url_wait_failed")) == 1
    assert event_recorder.named("imagebed_url_wait_timeout") == []


def test_async_url_wait_large_image_uses_extended_window(
    uploading_service,
    fake_imagebed,
    monkeypatch,
) -> None:
    monkeypatch.setattr(storage_module, "IMAGEBED_URL_WAIT_SECS", 0.2)
    monkeypatch.setattr(storage_module, "IMAGEBED_URL_WAIT_LARGE_SECS", 2.0)
    monkeypatch.setattr(storage_module, "IMAGEBED_URL_WAIT_LARGE_MIN_BYTES", 1)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_SECONDS", raising=False)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_LARGE_SECONDS", raising=False)
    fake_imagebed.upload_started = Event()
    fake_imagebed.upload_release = Event()
    image = _png_bytes((48, 32))

    results: list[StoredImage] = []
    started = time.monotonic()
    thread = threading.Thread(
        target=lambda: results.append(
            uploading_service.save(image, wait_for_remote=True)
        ),
        daemon=True,
    )
    thread.start()
    try:
        assert fake_imagebed.upload_started.wait(5.0) is True
        # Past the 0.2s base window; the >6MiB threshold is monkeypatched to
        # 1 byte so this small PNG exercises the large-image branch end to end.
        time.sleep(0.3)
        assert thread.is_alive()
        fake_imagebed.upload_release.set()
        thread.join(timeout=5.0)
    finally:
        fake_imagebed.upload_release.set()
        if thread.is_alive():
            thread.join(timeout=5.0)
    assert not thread.is_alive()
    assert results and results[0].storage == "imagebed"
    assert time.monotonic() - started >= 0.3


# ---------------------------------------------------------------------------
# Go-gateway operational calls: usage / cleanup / delete / health (1.9.56)
# ---------------------------------------------------------------------------


def test_imagebed_usage_prefers_gateway(
    tmp_path,
    imagebed_store,
    fake_imagebed,
    gateway_stub,
    event_recorder,
) -> None:
    usage_data = {
        "images": 21,
        "thumbs": 18,
        "total_files": 39,
        "total_bytes": 2097152,
        "total_mb": 2.0,
        "oldest_at": None,
        "newest_at": "2026-12-16 02:00:00",
        "by_day": [{"date": "2026-12-16", "count": 3, "bytes": 2048}],
    }
    gateway_stub.set_route(
        "/v1/imagebed/usage",
        {"ok": True, "data": usage_data, "elapsed_ms": 9},
    )

    usage = _service(tmp_path).imagebed_usage()

    assert usage == usage_data
    assert fake_imagebed.instances == []
    assert event_recorder.named("imagebed_gateway_fallback") == []
    request = gateway_stub.requests[0]
    assert request["path"] == "/v1/imagebed/usage"
    assert request["payload"] == {
        "base_url": "https://image.317ak.com",
        "api_path": "/GPT/api.php",
        "token": "stored-token",
    }


def test_imagebed_usage_gateway_failure_falls_back(
    tmp_path,
    imagebed_store,
    fake_imagebed,
    gateway_stub,
    event_recorder,
) -> None:
    gateway_stub.set_route(
        "/v1/imagebed/usage",
        {
            "ok": False,
            "error": "token stored-token rejected",
            "attempts": 1,
            "elapsed_ms": 5,
        },
        status=502,
    )

    usage = _service(tmp_path).imagebed_usage()

    assert usage["images"] == 12
    assert usage["total_files"] == 24
    assert usage["total_bytes"] == 1048576
    assert usage["total_mb"] == 1.0
    assert usage["oldest_at"] == "2026-12-01 00:00:00"
    assert usage["newest_at"] == "2026-12-11 12:00:00"
    assert usage["by_day"] == [{"date": "2026-12-11", "count": 2, "bytes": 4096}]
    assert len(fake_imagebed.instances) == 1
    fallbacks = event_recorder.named("imagebed_gateway_fallback")
    assert len(fallbacks) == 1
    assert fallbacks[0]["op"] == "usage"
    assert "HTTP 502" in str(fallbacks[0]["error"])
    assert "stored-token" not in str(fallbacks[0]["error"])
    assert len(gateway_stub.requests) == 1


def test_imagebed_usage_switch_off_uses_python(
    tmp_path,
    imagebed_store,
    fake_imagebed,
    gateway_stub,
    event_recorder,
    monkeypatch,
) -> None:
    monkeypatch.setenv("QINGMENG_IMAGEBED_VIA_GATEWAY", "0")
    gateway_stub.set_route(
        "/v1/imagebed/usage",
        {"ok": True, "data": {"images": 999}, "elapsed_ms": 9},
    )

    usage = _service(tmp_path).imagebed_usage()

    assert usage["images"] == 12  # Python stats payload, not the gateway's 999
    assert gateway_stub.requests == []
    assert len(fake_imagebed.instances) == 1
    assert event_recorder.named("imagebed_gateway_fallback") == []


def test_imagebed_usage_without_gateway_token_uses_python(
    tmp_path,
    imagebed_store,
    fake_imagebed,
    gateway_stub,
    event_recorder,
    monkeypatch,
) -> None:
    monkeypatch.setenv("GATEWAY_TOKEN", "")
    gateway_stub.set_route(
        "/v1/imagebed/usage",
        {"ok": True, "data": {"images": 999}, "elapsed_ms": 9},
    )

    usage = _service(tmp_path).imagebed_usage()

    assert usage["images"] == 12
    assert gateway_stub.requests == []
    assert len(fake_imagebed.instances) == 1
    assert event_recorder.named("imagebed_gateway_fallback") == []


def test_imagebed_cleanup_prefers_gateway(
    tmp_path,
    imagebed_store,
    fake_imagebed,
    gateway_stub,
    event_recorder,
) -> None:
    cleanup_data = {
        "removed": 7,
        "freed_mb": 11.25,
        "after": {
            "images": 5,
            "thumbs": 5,
            "total_files": 10,
            "total_bytes": 524288,
            "total_mb": 0.5,
            "oldest_at": None,
            "newest_at": "2026-12-16 02:00:00",
            "by_day": [],
        },
    }
    gateway_stub.set_route(
        "/v1/imagebed/cleanup",
        {"ok": True, "data": cleanup_data, "elapsed_ms": 12},
    )

    result = _service(tmp_path).imagebed_cleanup()

    assert result == cleanup_data
    assert fake_imagebed.instances == []
    assert event_recorder.named("imagebed_gateway_fallback") == []
    request = gateway_stub.requests[0]
    assert request["path"] == "/v1/imagebed/cleanup"
    assert request["payload"] == {
        "base_url": "https://image.317ak.com",
        "api_path": "/GPT/api.php",
        "token": "stored-token",
        "max_mb": 100,
        "retention_hours": 24,
    }


def test_imagebed_cleanup_gateway_failure_falls_back(
    tmp_path,
    imagebed_store,
    fake_imagebed,
    gateway_stub,
    event_recorder,
) -> None:
    gateway_stub.set_route(
        "/v1/imagebed/cleanup",
        {
            "ok": False,
            "error": "imagebed HTTP 500: busy",
            "attempts": 1,
            "elapsed_ms": 5,
        },
        status=502,
    )

    result = _service(tmp_path).imagebed_cleanup()

    assert result["removed"] == 5
    assert result["freed_mb"] == 8.5
    assert result["after"]["images"] == 7
    assert fake_imagebed.last().cleanup_calls == [(100, 24)]
    assert len(fake_imagebed.instances) == 1
    fallbacks = event_recorder.named("imagebed_gateway_fallback")
    assert len(fallbacks) == 1
    assert fallbacks[0]["op"] == "cleanup"
    assert "HTTP 502" in str(fallbacks[0]["error"])
    assert len(gateway_stub.requests) == 1


def test_imagebed_cleanup_switch_off_uses_python(
    tmp_path,
    imagebed_store,
    fake_imagebed,
    gateway_stub,
    event_recorder,
    monkeypatch,
) -> None:
    monkeypatch.setenv("QINGMENG_IMAGEBED_VIA_GATEWAY", "0")
    gateway_stub.set_route(
        "/v1/imagebed/cleanup",
        {"ok": True, "data": {"removed": 999, "freed_mb": 1.0}, "elapsed_ms": 5},
    )

    result = _service(tmp_path).imagebed_cleanup()

    assert result["removed"] == 5
    assert fake_imagebed.last().cleanup_calls == [(100, 24)]
    assert gateway_stub.requests == []
    assert event_recorder.named("imagebed_gateway_fallback") == []


def test_run_imagebed_cleanup_once_gateway_keeps_scheduled_event(
    imagebed_store,
    fake_imagebed,
    gateway_stub,
    event_recorder,
) -> None:
    gateway_stub.set_route(
        "/v1/imagebed/cleanup",
        {"ok": True, "data": {"removed": 3, "freed_mb": 4.5}, "elapsed_ms": 10},
    )

    result = run_imagebed_cleanup_once()

    assert result == {"skipped": False, "ok": True, "removed": 3, "freed_mb": 4.5}
    events = event_recorder.named("imagebed_scheduled_cleanup_done")
    assert len(events) == 1
    event = events[0]
    assert event["level"] == "info"
    assert event["removed"] == 3
    assert event["freed_mb"] == 4.5
    assert event["max_mb"] == 100
    assert event["retention_hours"] == 24
    assert fake_imagebed.instances == []
    assert gateway_stub.requests[0]["path"] == "/v1/imagebed/cleanup"


def test_delete_prefers_gateway(
    tmp_path,
    imagebed_store,
    fake_imagebed,
    gateway_stub,
    event_recorder,
) -> None:
    service = _service(tmp_path)
    stored = service.save(_png_bytes((7, 2)))
    upload_instance = fake_imagebed.last()
    gateway_stub.set_route(
        "/v1/imagebed/delete",
        {"ok": True, "data": {"deleted": True}, "elapsed_ms": 5},
    )

    assert service.delete(stored.rel) is True

    assert stored.rel not in service._load_clean_index()
    assert upload_instance.deleted == []
    assert event_recorder.named("imagebed_gateway_fallback") == []
    request = gateway_stub.requests[0]
    assert request["path"] == "/v1/imagebed/delete"
    assert request["payload"] == {
        "base_url": "https://image.317ak.com",
        "api_path": "/GPT/api.php",
        "token": "stored-token",
        "id": "img-1",
        "path": "2026/12/11/x.png",
    }


def test_delete_gateway_failure_falls_back(
    tmp_path,
    imagebed_store,
    fake_imagebed,
    gateway_stub,
    event_recorder,
) -> None:
    service = _service(tmp_path)
    stored = service.save(_png_bytes((7, 2)))
    gateway_stub.set_route(
        "/v1/imagebed/delete",
        {
            "ok": False,
            "error": "imagebed HTTP 500: busy",
            "attempts": 1,
            "elapsed_ms": 5,
        },
        status=502,
    )

    assert service.delete(stored.rel) is True

    assert stored.rel not in service._load_clean_index()
    assert fake_imagebed.last().deleted == [("img-1", "2026/12/11/x.png")]
    fallbacks = event_recorder.named("imagebed_gateway_fallback")
    assert len(fallbacks) == 1
    assert fallbacks[0]["op"] == "delete"
    assert "HTTP 502" in str(fallbacks[0]["error"])
    assert len(gateway_stub.requests) == 1


def test_delete_both_paths_fail_stays_best_effort(
    tmp_path,
    imagebed_store,
    fake_imagebed,
    gateway_stub,
    event_recorder,
) -> None:
    service = _service(tmp_path)
    stored = service.save(_png_bytes((7, 2)))
    fake_imagebed.delete_error = ImagebedError("图床删除失败")
    gateway_stub.set_route(
        "/v1/imagebed/delete",
        {
            "ok": False,
            "error": "imagebed HTTP 500: busy",
            "attempts": 1,
            "elapsed_ms": 5,
        },
        status=502,
    )

    assert service.delete(stored.rel) is True

    assert stored.rel not in service._load_clean_index()
    assert len(event_recorder.named("imagebed_gateway_fallback")) == 1
    failures = event_recorder.named("imagebed_delete_failed")
    assert len(failures) == 1
    assert failures[0]["rel"] == stored.rel
    assert "图床删除失败" in str(failures[0]["error"])
    assert len(gateway_stub.requests) == 1


def test_delete_switch_off_uses_python(
    tmp_path,
    imagebed_store,
    fake_imagebed,
    gateway_stub,
    event_recorder,
    monkeypatch,
) -> None:
    monkeypatch.setenv("QINGMENG_IMAGEBED_VIA_GATEWAY", "0")
    service = _service(tmp_path)
    stored = service.save(_png_bytes((7, 2)))
    gateway_stub.set_route(
        "/v1/imagebed/delete",
        {"ok": True, "data": {"deleted": True}, "elapsed_ms": 5},
    )

    assert service.delete(stored.rel) is True

    assert fake_imagebed.last().deleted == [("img-1", "2026/12/11/x.png")]
    assert gateway_stub.requests == []
    assert event_recorder.named("imagebed_gateway_fallback") == []


def test_orphan_cleanup_prefers_gateway(
    tmp_path,
    imagebed_store,
    fake_imagebed,
    gateway_stub,
    event_recorder,
) -> None:
    service = _service(tmp_path)
    gateway_stub.set_route(
        "/v1/imagebed/delete",
        {"ok": True, "data": {"deleted": True}, "elapsed_ms": 5},
    )

    service._delete_imagebed_remote_best_effort(
        {"id": "img-1", "path": "2026/12/11/x.png"},
        "2026/12/11/x.png",
    )

    assert fake_imagebed.instances == []
    assert event_recorder.named("imagebed_orphan_cleanup_failed") == []
    assert gateway_stub.requests[0]["path"] == "/v1/imagebed/delete"
    assert gateway_stub.requests[0]["payload"]["id"] == "img-1"
    assert gateway_stub.requests[0]["payload"]["path"] == "2026/12/11/x.png"


def test_test_imagebed_prefers_gateway(
    tmp_path,
    imagebed_store,
    fake_imagebed,
    gateway_stub,
    event_recorder,
) -> None:
    health = {
        "ok": True,
        "storage_writable": True,
        "php": "8.2.20",
        "formats": ["png", "webp"],
    }
    gateway_stub.set_route(
        "/v1/imagebed/health",
        {"ok": True, "health": health, "elapsed_ms": 5},
    )

    result = _service(tmp_path).test_imagebed()

    assert result["ok"] is True
    assert result["storage"] is True
    assert result["php"] == "8.2.20"
    assert result["formats"] == ["png", "webp"]
    assert result["message"] == "连接成功"
    assert isinstance(result["latency_ms"], int)
    assert fake_imagebed.instances == []
    assert event_recorder.named("imagebed_gateway_fallback") == []
    request = gateway_stub.requests[0]
    assert request["method"] == "GET"
    assert request["path"].startswith("/v1/imagebed/health?")
    assert request["query"]["base_url"] == ["https://image.317ak.com"]
    assert request["query"]["api_path"] == ["/GPT/api.php"]


def test_test_imagebed_gateway_failure_falls_back(
    tmp_path,
    imagebed_store,
    fake_imagebed,
    gateway_stub,
    event_recorder,
) -> None:
    gateway_stub.set_route(
        "/v1/imagebed/health",
        {
            "ok": False,
            "error": "imagebed HTTP 500: busy",
            "attempts": 1,
            "elapsed_ms": 5,
        },
        status=502,
    )

    result = _service(tmp_path).test_imagebed()

    assert result["ok"] is True
    assert result["php"] == "8.2.20"
    assert result["storage"] is True
    assert len(fake_imagebed.instances) == 1
    fallbacks = event_recorder.named("imagebed_gateway_fallback")
    assert len(fallbacks) == 1
    assert fallbacks[0]["op"] == "health"
    assert "HTTP 502" in str(fallbacks[0]["error"])
    assert len(gateway_stub.requests) == 1


def test_test_imagebed_gateway_unhealthy_does_not_fall_back(
    tmp_path,
    imagebed_store,
    fake_imagebed,
    gateway_stub,
    event_recorder,
) -> None:
    gateway_stub.set_route(
        "/v1/imagebed/health",
        {
            "ok": True,
            "health": {
                "ok": True,
                "storage_writable": False,
                "php": "8.2.20",
                "formats": [],
            },
            "elapsed_ms": 5,
        },
    )

    result = _service(tmp_path).test_imagebed()

    assert result["ok"] is False
    assert result["storage"] is False
    assert result["message"] == "图床可访问，但存储目录不可写"
    assert fake_imagebed.instances == []
    assert event_recorder.named("imagebed_gateway_fallback") == []


def test_test_imagebed_gateway_and_python_failure_reports_error(
    tmp_path,
    imagebed_store,
    fake_imagebed,
    gateway_stub,
    event_recorder,
) -> None:
    gateway_stub.set_route(
        "/v1/imagebed/health",
        {
            "ok": False,
            "error": "imagebed HTTP 500: busy",
            "attempts": 1,
            "elapsed_ms": 5,
        },
        status=502,
    )
    fake_imagebed.health_error = ImagebedError("连接图床失败：图床域名错误")

    result = _service(tmp_path).test_imagebed()

    assert result["ok"] is False
    assert result["storage"] is False
    assert "图床域名错误" in str(result["message"])
    assert len(event_recorder.named("imagebed_gateway_fallback")) == 1

# ---------------------------------------------------------------------------
# Oversized originals (> PHP image bed 32MiB limit): skip wait + give up fast (1.9.71)
# ---------------------------------------------------------------------------


def test_async_oversized_delivery_gives_up_without_retry(
    uploading_service,
    async_imagebed_store,
    fake_imagebed,
    gateway_stub,
    event_recorder,
    monkeypatch,
) -> None:
    async_imagebed_store["imagebed_delivery_max_edge"] = 0
    monkeypatch.setattr(storage_module, "IMAGEBED_MAX_UPLOAD_BYTES", 16)
    stored = uploading_service.save(_noisy_png_bytes((40, 30)))

    assert _wait_until(
        lambda: event_recorder.named("imagebed_upload_gave_up"),
        timeout=10.0,
    )
    item = _index_item(uploading_service, stored.rel)
    assert "imagebed_pending" not in item
    assert item["imagebed_failed"] is True
    assert item["imagebed_attempts"] == 1
    assert "超过图床单文件上限" in str(item["imagebed_error"])
    assert item["storage"] == "local"
    assert item["local"] is True
    assert event_recorder.named("imagebed_upload_retry_scheduled") == []
    assert event_recorder.named("imagebed_async_upload_done") == []
    # Permanent size rejection: neither the gateway nor the PHP fallback is called.
    assert gateway_stub.requests == []
    assert fake_imagebed.upload_attempts == 0
    assert image_local_path(stored.rel).is_file()


def test_async_url_wait_oversized_waits_for_terminal_failure_then_returns_local(
    uploading_service,
    async_imagebed_store,
    fake_imagebed,
    monkeypatch,
    event_recorder,
) -> None:
    async_imagebed_store["imagebed_delivery_max_edge"] = 0
    monkeypatch.setattr(storage_module, "IMAGEBED_MAX_UPLOAD_BYTES", 16)
    stored = uploading_service.save(_noisy_png_bytes((40, 30)), wait_for_remote=True)

    item = _index_item(uploading_service, stored.rel)
    assert item["imagebed_failed"] is True
    assert item["imagebed_attempts"] == 1
    assert "imagebed_pending" not in item
    assert "超过图床单文件上限" in str(item["imagebed_error"])
    assert stored.storage == "local"
    assert stored.url == uploading_service._public_url(stored.rel)
    assert fake_imagebed.upload_attempts == 0
    assert len(event_recorder.named("imagebed_url_wait_failed")) == 1
    assert event_recorder.named("imagebed_url_wait_timeout") == []
    assert event_recorder.named("imagebed_url_wait_skipped_oversized") == []
    assert image_local_path(stored.rel).is_file()


def test_wait_still_waits_when_delivery_copy_may_shrink(
    tmp_path,
    monkeypatch,
    event_recorder,
    async_imagebed_store,
) -> None:
    service = _service(tmp_path)
    async_imagebed_store["imagebed_delivery_max_edge"] = 400
    monkeypatch.setattr(storage_module, "IMAGEBED_URL_WAIT_SECS", 0.1)
    monkeypatch.setattr(storage_module, "IMAGEBED_URL_WAIT_LARGE_SECS", 0.2)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_SECONDS", raising=False)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_LARGE_SECONDS", raising=False)
    rel = "2026/12/16/huge-compressible.png"
    size = storage_module.IMAGEBED_MAX_UPLOAD_BYTES + 1
    _seed_imagebed_index_item(service, rel, size=size)

    result = service._wait_for_imagebed_remote(rel)

    assert result is not None and not result.get("remote_url")
    assert event_recorder.named("imagebed_url_wait_skipped_oversized") == []
    assert len(event_recorder.named("imagebed_url_wait_timeout")) == 1

# ---------------------------------------------------------------------------
# Backlog/age diagnostics must not shortcut URL mode to a local fallback:
# queued and retrying uploads are still pending, not terminal failures.
# ---------------------------------------------------------------------------


def _old_created_at(seconds_ago: float) -> str:
    return storage_module.beijing_datetime_from_timestamp(
        time.time() - seconds_ago
    ).strftime("%Y-%m-%d %H:%M:%S")


def _seed_backlog(service: ImageStorageService, count: int, *, age_secs: float = 0.0) -> None:
    created_at = _old_created_at(age_secs) if age_secs > 0 else None
    for index in range(count):
        rel = f"2026/12/16/backlog-{index}.png"
        fields: dict[str, object] = {"size": 1024 * 1024}
        if created_at is not None:
            fields["created_at"] = created_at
        _seed_imagebed_index_item(service, rel, **fields)


def _assert_wait_does_not_short_circuit(
    service: ImageStorageService,
    rel: str,
    size: int,
    remote_url: str,
) -> None:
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
        _seed_imagebed_index_item(
            service,
            rel,
            size=size,
            storage="imagebed",
            imagebed=True,
            imagebed_pending=False,
            remote_url=remote_url,
        )
        thread.join(timeout=3.0)
    finally:
        if thread.is_alive():
            _seed_imagebed_index_item(
                service,
                rel,
                size=size,
                storage="imagebed",
                imagebed=True,
                imagebed_pending=False,
                remote_url=remote_url,
            )
            thread.join(timeout=3.0)
    assert not thread.is_alive()
    assert results and results[0] is not None
    assert results[0]["remote_url"] == remote_url


def test_wait_does_not_skip_when_pending_backlog_exceeds_limit(
    tmp_path,
    monkeypatch,
    event_recorder,
    async_imagebed_store,
) -> None:
    service = _service(tmp_path)
    async_imagebed_store["imagebed_delivery_max_edge"] = 0
    monkeypatch.delenv("IMAGEBED_URL_WAIT_SECONDS", raising=False)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_LARGE_SECONDS", raising=False)
    _seed_backlog(service, storage_module.IMAGEBED_URL_WAIT_BACKLOG_MAX)
    rel = "2026/12/16/target.png"
    size = 2 * 1024 * 1024
    _seed_imagebed_index_item(service, rel, size=size)

    _assert_wait_does_not_short_circuit(
        service,
        rel,
        size,
        "https://image.317ak.com/i/target.png",
    )
    assert event_recorder.named("imagebed_url_wait_skipped_backlog") == []
    assert event_recorder.named("imagebed_url_wait_timeout") == []


def test_wait_does_not_skip_when_oldest_pending_is_stale(
    tmp_path,
    monkeypatch,
    event_recorder,
    async_imagebed_store,
) -> None:
    service = _service(tmp_path)
    async_imagebed_store["imagebed_delivery_max_edge"] = 0
    monkeypatch.delenv("IMAGEBED_URL_WAIT_SECONDS", raising=False)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_LARGE_SECONDS", raising=False)
    _seed_backlog(service, 1, age_secs=200.0)
    rel = "2026/12/16/target-stale.png"
    size = 1024 * 1024
    _seed_imagebed_index_item(service, rel, size=size)

    _assert_wait_does_not_short_circuit(
        service,
        rel,
        size,
        "https://image.317ak.com/i/target-stale.png",
    )
    assert event_recorder.named("imagebed_url_wait_skipped_backlog") == []
    assert event_recorder.named("imagebed_url_wait_timeout") == []


def test_wait_resumes_when_backlog_is_small_and_fresh(
    tmp_path,
    monkeypatch,
    event_recorder,
    async_imagebed_store,
) -> None:
    service = _service(tmp_path)
    async_imagebed_store["imagebed_delivery_max_edge"] = 0
    monkeypatch.setattr(storage_module, "IMAGEBED_URL_WAIT_SECS", 0.1)
    monkeypatch.setattr(storage_module, "IMAGEBED_URL_WAIT_LARGE_SECS", 0.2)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_SECONDS", raising=False)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_LARGE_SECONDS", raising=False)
    _seed_backlog(service, 2)
    rel = "2026/12/16/target-normal.png"
    _seed_imagebed_index_item(service, rel, size=1024 * 1024)

    result = service._wait_for_imagebed_remote(rel)

    assert result is not None and not result.get("remote_url")
    assert event_recorder.named("imagebed_url_wait_skipped_backlog") == []
    assert len(event_recorder.named("imagebed_url_wait_timeout")) == 1

def test_wait_uses_worker_capacity_for_backlog_limit(
    tmp_path,
    monkeypatch,
    event_recorder,
    async_imagebed_store,
) -> None:
    service = _service(tmp_path)
    async_imagebed_store["imagebed_delivery_max_edge"] = 0
    async_imagebed_store["imagebed_upload_concurrency"] = 16
    monkeypatch.setattr(storage_module, "IMAGEBED_URL_WAIT_SECS", 0.1)
    monkeypatch.setattr(storage_module, "IMAGEBED_URL_WAIT_LARGE_SECS", 0.2)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_SECONDS", raising=False)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_LARGE_SECONDS", raising=False)
    # 9 queued items fit in the 16-worker pool, so walking past the fixed 8-item
    # threshold must still wait normally.
    _seed_backlog(service, 9)
    rel = "2026/12/16/target-capacity.png"
    _seed_imagebed_index_item(service, rel, size=1024 * 1024)

    result = service._wait_for_imagebed_remote(rel)

    assert result is not None and not result.get("remote_url")
    assert event_recorder.named("imagebed_url_wait_skipped_backlog") == []
    assert len(event_recorder.named("imagebed_url_wait_timeout")) == 1


def test_retrying_straggler_does_not_force_backlog_skip(
    tmp_path,
    monkeypatch,
    event_recorder,
    async_imagebed_store,
) -> None:
    service = _service(tmp_path)
    async_imagebed_store["imagebed_delivery_max_edge"] = 0
    monkeypatch.setattr(storage_module, "IMAGEBED_URL_WAIT_SECS", 0.1)
    monkeypatch.setattr(storage_module, "IMAGEBED_URL_WAIT_LARGE_SECS", 0.2)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_SECONDS", raising=False)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_LARGE_SECONDS", raising=False)
    # One old item already on its retry (attempts=2) is not blocking workers, so
    # it must not keep new requests in local-fallback mode once uploads recover.
    _seed_backlog(service, 1, age_secs=300.0)
    with service._index_guard():
        items = service._load_clean_index()
        for value in items.values():
            if value.get("imagebed_pending"):
                value["imagebed_attempts"] = 2
        service._save_index(items)
    rel = "2026/12/16/target-after-recovery.png"
    _seed_imagebed_index_item(service, rel, size=1024 * 1024)

    result = service._wait_for_imagebed_remote(rel)

    assert result is not None and not result.get("remote_url")
    assert event_recorder.named("imagebed_url_wait_skipped_backlog") == []
    assert len(event_recorder.named("imagebed_url_wait_timeout")) == 1

def test_inflight_slow_upload_does_not_trigger_age_skip(
    tmp_path,
    monkeypatch,
    event_recorder,
    async_imagebed_store,
) -> None:
    service = _service(tmp_path)
    async_imagebed_store["imagebed_delivery_max_edge"] = 0
    monkeypatch.setattr(storage_module, "IMAGEBED_URL_WAIT_SECS", 0.1)
    monkeypatch.setattr(storage_module, "IMAGEBED_URL_WAIT_LARGE_SECS", 0.2)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_SECONDS", raising=False)
    monkeypatch.delenv("IMAGEBED_URL_WAIT_LARGE_SECONDS", raising=False)
    # A large upload that has been running for minutes still has attempts == None
    # (attempts are only recorded on failure); it must not be mistaken for a stuck
    # unattempted queue entry.
    _seed_backlog(service, 1, age_secs=300.0)
    with service._imagebed_upload_condition:
        service._imagebed_upload_inflight.add("2026/12/16/backlog-0.png")
    rel = "2026/12/16/target-inflight.png"
    _seed_imagebed_index_item(service, rel, size=1024 * 1024)

    result = service._wait_for_imagebed_remote(rel)

    assert result is not None and not result.get("remote_url")
    assert event_recorder.named("imagebed_url_wait_skipped_backlog") == []
    assert len(event_recorder.named("imagebed_url_wait_timeout")) == 1
