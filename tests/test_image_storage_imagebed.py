"""Integration tests for ``mode == "imagebed"`` image storage.

The PHP image bed itself is tested over HTTP in ``test_imagebed_client.py``;
here a fake client exercises the catalog/fallback/delete paths plus the
settings, usage, cleanup and background-scheduler wiring.

Two upload paths are covered:

* ``imagebed_async_upload=False`` keeps the legacy synchronous behaviour
  (the default test configuration disables async to pin that contract);
* ``imagebed_async_upload=True`` (the 1.9.50 default) returns a local URL
  immediately and lets the ``imagebed-upload-worker`` daemon push a
  compressed delivery copy afterwards.
"""

from __future__ import annotations

import io
import os
import time
from threading import Barrier, Event, Lock

import pytest
from PIL import Image

from contracts.settings import ImagebedSettingsPatch, ImageStoragePatch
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


def test_async_save_wait_for_remote_times_out_to_local_url(
    uploading_service,
    fake_imagebed,
    monkeypatch,
) -> None:
    """A stalled imagebed must not hang the response: fall back to the local URL."""
    monkeypatch.setenv("IMAGEBED_URL_WAIT_SECONDS", "0.4")
    fake_imagebed.upload_started = Event()
    fake_imagebed.upload_release = Event()
    image = _png_bytes((48, 32))
    started = time.monotonic()
    stored = uploading_service.save(image, wait_for_remote=True)
    elapsed = time.monotonic() - started

    assert fake_imagebed.upload_started.wait(10.0) is True
    assert elapsed < 5.0
    assert stored.storage == "local"
    assert stored.url == uploading_service._public_url(stored.rel)
    fake_imagebed.upload_release.set()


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

