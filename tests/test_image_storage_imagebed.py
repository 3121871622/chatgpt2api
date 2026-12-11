"""Integration tests for ``mode == "imagebed"`` image storage.

The PHP image bed itself is tested over HTTP in ``test_imagebed_client.py``;
here a fake client exercises the catalog/fallback/delete paths plus the
settings, usage, cleanup and background-scheduler wiring.
"""

from __future__ import annotations

import io
import time
from threading import Event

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
    ImageStorageError,
    ImageStorageService,
    image_storage_service,
    image_local_path,
    imagebed_cleanup_interval_seconds,
    run_imagebed_cleanup_once,
    start_imagebed_cleanup_scheduler,
)
from services.imagebed_client import ImagebedError


def _png_bytes(size: tuple[int, int] = (2, 2)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, (255, 0, 0)).save(buffer, format="PNG")
    return buffer.getvalue()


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

    def __init__(self, settings=None, *, timeout=None) -> None:  # noqa: ANN001
        self.settings = dict(settings or {})
        self.timeout = timeout
        self.uploads: list[tuple[bytes, str, str]] = []
        self.deleted: list[tuple[str | None, str | None]] = []
        self.cleanup_calls: list[tuple[int, int]] = []
        FakeImagebedClient.instances.append(self)

    def upload_bytes(self, data: bytes, filename: str = "image.png", mime: str = "image/png"):
        if FakeImagebedClient.upload_error is not None:
            raise FakeImagebedClient.upload_error
        self.uploads.append((bytes(data), filename, mime))
        return dict(FakeImagebedClient.upload_payload)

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
        }
    )
    assert normalized["imagebed_max_mb"] == 0
    assert normalized["imagebed_retention_hours"] == 87_600
    assert normalized["imagebed_cleanup_interval_minutes"] == 5
    assert normalized["imagebed_timeout_seconds"] == 300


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
