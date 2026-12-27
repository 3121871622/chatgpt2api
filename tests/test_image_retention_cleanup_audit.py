"""task-50: read-only retention-cleanup audit + reference protection.

These tests intentionally avoid the global services / app DB:
* config.DATA_DIR and ImageStorageService are pointed at tmp_path;
* the user-asset reference lookup is monkeypatched to a fixed set, mirroring
  the hook ``user_asset_service.referenced_paths()``.
"""
from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import pytest

import services.config as config_module
from services.image_storage_service import ImageStorageService
from utils.timezone import beijing_now


def _stamp(hours_ago: float) -> str:
    return (beijing_now().replace(tzinfo=None) - timedelta(hours=hours_ago)).strftime(
        "%Y-%m-%d %H:%M:%S"
    )


def _item(
    rel: str,
    *,
    hours_ago: float,
    size: int,
    local: bool = True,
    pending: bool = False,
    imagebed: bool = False,
) -> dict[str, object]:
    return {
        "rel": rel,
        "path": rel,
        "name": rel.rsplit("/", 1)[-1],
        "date": rel[:10],
        "size": size,
        "created_at": _stamp(hours_ago),
        "storage": "imagebed" if not local else "local",
        "local": local,
        "webdav": False,
        "imagebed": imagebed and not pending,
        "imagebed_pending": pending,
        "remote_url": f"https://image.example/i/{rel}" if imagebed else "",
    }


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    images = tmp_path / "images"
    images.mkdir(parents=True)
    monkeypatch.setattr(config_module, "DATA_DIR", tmp_path)
    index = tmp_path / "image_index.json"
    return tmp_path, images, index


def _write(images: Path, rel: str, size: int) -> None:
    target = images / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"x" * size)


def test_audit_is_read_only_and_mirrors_protection(env, monkeypatch):
    tmp_path, images, index = env
    rows = {
        "2026/12/20/old-candidate.png": _item("2026/12/20/old-candidate.png", hours_ago=30, size=32),
        "2026/12/20/old-referenced.png": _item("2026/12/20/old-referenced.png", hours_ago=30, size=32),
        "2026/12/20/old-pending.png": _item(
            "2026/12/20/old-pending.png", hours_ago=30, size=32, pending=True
        ),
        "2026/12/20/old-missing.png": _item("2026/12/20/old-missing.png", hours_ago=30, size=32),
        "2026/12/26/new.png": _item("2026/12/26/new.png", hours_ago=1, size=32),
        "2026/12/20/old-remote.png": _item(
            "2026/12/20/old-remote.png", hours_ago=30, size=32, local=False, imagebed=True
        ),
    }
    index.write_text(json.dumps({"items": rows}), encoding="utf-8")
    for rel in rows:
        if rel != "2026/12/20/old-missing.png":
            _write(images, rel, 32)
    # An orphan file on disk (not in the index).
    _write(images, "2026/12/20/orphan.png", 5)

    service = ImageStorageService(index)
    referenced = {"2026/12/20/old-referenced.png"}
    monkeypatch.setattr(service, "_referenced_local_paths_for_cleanup", lambda: referenced)

    before = index.read_bytes()
    audit = service.retention_cleanup_audit(24)
    after = index.read_bytes()

    assert before == after, "audit must not rewrite image_index.json"
    assert (images / "2026/12/20/old-candidate.png").is_file(), "audit must not delete files"
    assert audit["read_only"] is True
    assert audit["retention_hours"] == 24
    assert audit["index_items"] == 6
    assert audit["local_items"] == 5
    assert audit["expired_local"] == 4
    assert audit["candidate_count"] == 1
    assert audit["candidate_bytes"] == 32
    assert [row["rel"] for row in audit["candidates"]] == ["2026/12/20/old-candidate.png"]
    protected = audit["protected"]
    assert protected["pending_upload"] == 1
    assert protected["pending_upload_bytes"] == 32
    assert protected["user_asset_reference"] == 1
    assert protected["user_asset_reference_bytes"] == 32
    assert protected["missing_local_file"] == 1
    assert audit["pending_uploads"]["count"] == 1
    assert audit["pending_uploads"]["oldest_at"]
    assert audit["index_consistency"]["local_missing_files"] == 1
    assert audit["index_consistency"]["files_not_in_index"] == 1
    assert audit["index_consistency"]["size_mismatch"] == 0
    assert audit["reference_lookup_ok"] is True


def test_delete_local_copies_skips_referenced_and_pending(env, monkeypatch):
    tmp_path, images, index = env
    rows = {
        "2026/12/20/old-candidate.png": _item("2026/12/20/old-candidate.png", hours_ago=30, size=32),
        "2026/12/20/old-referenced.png": _item("2026/12/20/old-referenced.png", hours_ago=30, size=32),
        "2026/12/20/old-pending.png": _item(
            "2026/12/20/old-pending.png", hours_ago=30, size=32, pending=True
        ),
    }
    index.write_text(json.dumps({"items": rows}), encoding="utf-8")
    for rel in rows:
        _write(images, rel, 32)

    service = ImageStorageService(index)
    referenced = {"2026/12/20/old-referenced.png"}
    monkeypatch.setattr(service, "_referenced_local_paths_for_cleanup", lambda: referenced)

    removed = service.delete_local_copies(list(rows))
    assert set(removed) == {"2026/12/20/old-candidate.png"}
    assert (images / "2026/12/20/old-candidate.png").is_file() is False
    assert (images / "2026/12/20/old-referenced.png").is_file() is True
    assert (images / "2026/12/20/old-pending.png").is_file() is True
    remaining = json.loads(index.read_text(encoding="utf-8"))["items"]
    assert "2026/12/20/old-candidate.png" not in remaining
    assert "2026/12/20/old-referenced.png" in remaining
    assert "2026/12/20/old-pending.png" in remaining


def test_delete_local_copies_dry_run_respects_protection(env, monkeypatch):
    tmp_path, images, index = env
    rows = {
        "2026/12/20/old-candidate.png": _item("2026/12/20/old-candidate.png", hours_ago=30, size=32),
        "2026/12/20/old-referenced.png": _item("2026/12/20/old-referenced.png", hours_ago=30, size=32),
    }
    index.write_text(json.dumps({"items": rows}), encoding="utf-8")
    for rel in rows:
        _write(images, rel, 32)
    service = ImageStorageService(index)
    monkeypatch.setattr(
        service,
        "_referenced_local_paths_for_cleanup",
        lambda: {"2026/12/20/old-referenced.png"},
    )
    removals = service.delete_local_copies_until(list(rows), 1024, dry_run=True)
    assert [removal.rel for removal in removals] == ["2026/12/20/old-candidate.png"]
    assert (images / "2026/12/20/old-candidate.png").is_file() is True
    assert (images / "2026/12/20/old-referenced.png").is_file() is True


def test_audit_reports_reference_lookup_failure(env, monkeypatch):
    tmp_path, images, index = env
    index.write_text(
        json.dumps({"items": {"2026/12/20/old.png": _item("2026/12/20/old.png", hours_ago=30, size=32)}}),
        encoding="utf-8",
    )
    _write(images, "2026/12/20/old.png", 32)
    service = ImageStorageService(index)

    def boom() -> set[str]:
        raise RuntimeError("asset db unavailable")

    monkeypatch.setattr(service, "_referenced_local_paths_for_cleanup", boom)
    audit = service.retention_cleanup_audit(24)
    assert audit["reference_lookup_ok"] is False
    assert "asset db unavailable" in audit["reference_lookup_error"]
    # Diagnostics still work; the caller must not treat candidates as safe
    # when the reference lookup failed (the endpoint surfaces this flag).
    assert audit["candidate_count"] == 1


def test_audit_endpoint_is_admin_only_and_read_only(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import api.system as system_api

    monkeypatch.setattr(
        system_api.retention_cleanup_coordinator,
        "runtime_status",
        lambda: {"last_finished_at": "2026-12-27 14:10:04"},
    )
    monkeypatch.setattr(
        system_api.image_storage_service,
        "retention_cleanup_audit",
        lambda hours=None: {"read_only": True, "retention_hours": hours or 24, "candidate_count": 0},
    )
    app = FastAPI()
    app.include_router(system_api.create_router("test"))
    with TestClient(app) as client:
        assert client.get("/api/images/retention-cleanup/audit").status_code == 401
        response = client.get(
            "/api/images/retention-cleanup/audit?retention_hours=12",
            headers={"Authorization": "Bearer test-auth-key"},
        )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["read_only"] is True
    assert body["runtime"]["last_finished_at"] == "2026-12-27 14:10:04"
    assert body["image"]["retention_hours"] == 12
    assert body["image"]["read_only"] is True


def test_preview_is_read_only_and_uses_protected_counts(env, monkeypatch):
    """The legacy preview must not mutate the index and must not count
    pending / user-referenced images the real deletion path protects."""
    import services.image_service as image_service

    tmp_path, images, index = env
    rows = {
        "2026/12/20/old-candidate.png": _item("2026/12/20/old-candidate.png", hours_ago=30, size=32),
        "2026/12/20/old-referenced.png": _item("2026/12/20/old-referenced.png", hours_ago=30, size=32),
        "2026/12/20/old-pending.png": _item(
            "2026/12/20/old-pending.png", hours_ago=30, size=32, pending=True
        ),
        "2026/12/26/new.png": _item("2026/12/26/new.png", hours_ago=1, size=32),
    }
    index.write_text(json.dumps({"items": rows}), encoding="utf-8")
    for rel in rows:
        _write(images, rel, 32)
    service = ImageStorageService(index)
    monkeypatch.setattr(
        service,
        "_referenced_local_paths_for_cleanup",
        lambda: {"2026/12/20/old-referenced.png"},
    )
    monkeypatch.setattr(image_service, "image_storage_service", service)

    before_index = index.read_bytes()
    result = image_service.preview_image_retention_cleanup(24)

    assert index.read_bytes() == before_index, "preview must not rewrite image_index.json"
    assert all((images / rel).is_file() for rel in rows), "preview must not delete files"
    # Legacy flat fields for the existing /api/settings/retention-cleanup/preview.
    assert result["removed"] == 1
    assert result["removed_size_bytes"] == 32
    assert result["retention_hours"] == 24
    assert result["dry_run"] is True
    # New additive diagnostics.
    assert result["read_only"] is True
    assert result["protected"]["pending_upload"] == 1
    assert result["protected"]["user_asset_reference"] == 1
    assert result["pending_uploads"]["count"] == 1
    assert result["reference_lookup_ok"] is True
    assert result["index_consistency"]["local_missing_files"] == 0


def test_cleanup_image_retention_reports_kept(env, monkeypatch):
    import services.image_service as image_service

    tmp_path, images, index = env
    rows = {
        "2026/12/20/old-candidate.png": _item("2026/12/20/old-candidate.png", hours_ago=30, size=32),
        "2026/12/20/old-referenced.png": _item("2026/12/20/old-referenced.png", hours_ago=30, size=32),
        "2026/12/20/old-pending.png": _item(
            "2026/12/20/old-pending.png", hours_ago=30, size=32, pending=True
        ),
    }
    index.write_text(json.dumps({"items": rows}), encoding="utf-8")
    for rel in rows:
        _write(images, rel, 32)
    service = ImageStorageService(index)
    monkeypatch.setattr(
        service,
        "_referenced_local_paths_for_cleanup",
        lambda: {"2026/12/20/old-referenced.png"},
    )
    monkeypatch.setattr(image_service, "image_storage_service", service)
    # Do not touch the real repo data dir from the tag/thumbnail helpers.
    monkeypatch.setattr(image_service, "remove_tags", lambda rel: None)
    monkeypatch.setattr(image_service, "cleanup_image_thumbnails", lambda: 0)
    monkeypatch.setattr(image_service, "_prune_imagebed_index_after_local_cleanup", lambda: None)

    result = image_service.cleanup_image_retention(24)

    assert result["removed"] == 1
    assert result["kept"] == 2
    assert result["removed_size_bytes"] == 32
    assert result["retention_hours"] == 24
    assert result["dry_run"] is False
    assert (images / "2026/12/20/old-candidate.png").is_file() is False
    assert (images / "2026/12/20/old-referenced.png").is_file() is True
    assert (images / "2026/12/20/old-pending.png").is_file() is True


def test_image_cleanup_logs_every_success(monkeypatch):
    import services.retention_cleanup_service as rcs

    events: list[dict[str, object]] = []

    class _Logger:
        def info(self, event=None):
            events.append(dict(event or {}))

    monkeypatch.setattr(rcs, "logger", _Logger())
    monkeypatch.setattr(
        rcs,
        "cleanup_image_retention",
        lambda hours: {
            "removed": 2,
            "kept": 3,
            "removed_size_bytes": 100,
            "retention_hours": hours,
            "dry_run": False,
        },
    )
    rcs._run_image_cleanup(24, False)
    rcs._run_image_cleanup(24, False)
    assert len(events) == 2, "every successful image cleanup must log, even removed=0"
    first = events[0]
    assert first["event"] == "image_auto_cleanup_done"
    assert first["source"] == "image_retention"
    assert first["removed"] == 2
    assert first["kept"] == 3
    assert first["removed_size_bytes"] == 100
    assert first["retention_hours"] == 24

    # dry-run must not log a success event.
    events.clear()
    monkeypatch.setattr(
        rcs,
        "preview_image_retention_cleanup",
        lambda hours: {"removed": 1, "removed_size_bytes": 32, "retention_hours": hours, "dry_run": True},
    )
    rcs._run_image_cleanup(24, True)
    assert events == []


def test_scheduler_automatic_path_logs_image_cleanup(monkeypatch):
    import services.retention_cleanup_service as rcs

    events: list[dict[str, object]] = []

    class _Logger:
        def info(self, event=None):
            events.append(dict(event or {}))

        def error(self, event=None):
            events.append({"level": "error", **dict(event or {})})

    class _Config:
        log_retention_hours = 24
        image_retention_hours = 24

    monkeypatch.setattr(rcs, "logger", _Logger())
    monkeypatch.setattr(rcs, "config", _Config())
    monkeypatch.setattr(
        rcs,
        "cleanup_image_retention",
        lambda hours: {
            "removed": 0,
            "kept": 4,
            "removed_size_bytes": 0,
            "retention_hours": hours,
            "dry_run": False,
        },
    )
    coordinator = rcs.RetentionCleanupCoordinator(
        log_runner=lambda hours, dry_run: {"removed": 0, "removed_size_bytes": 0},
        image_runner=rcs._run_image_cleanup,
        image_space_runner=lambda: None,
    )
    coordinator.run_automatic(enforce_image_free_space=False)
    image_events = [e for e in events if e.get("event") == "image_auto_cleanup_done"]
    assert len(image_events) == 1
    assert image_events[0]["removed"] == 0
    assert image_events[0]["kept"] == 4
    assert image_events[0]["source"] == "image_retention"


def test_run_retention_preview_contract_accepts_new_image_fields():
    """The new preview payload sits inside the old run_retention response."""
    import services.retention_cleanup_service as rcs

    coordinator = rcs.RetentionCleanupCoordinator(
        log_runner=lambda hours, dry_run: {"removed": 2, "removed_size_bytes": 10},
        image_runner=lambda hours, dry_run: {
            "removed": 3,
            "removed_size_bytes": 20,
            "retention_hours": hours,
            "dry_run": True,
            "read_only": True,
            "protected": {"pending_upload": 1, "user_asset_reference": 1},
        },
    )
    payload = coordinator.run_retention(
        log_retention_hours=24, image_retention_hours=24, dry_run=True
    )
    assert payload["dry_run"] is True
    assert payload["logs"]["removed"] == 2
    assert payload["images"]["removed"] == 3
    assert payload["images"]["read_only"] is True
    assert payload["images"]["protected"]["pending_upload"] == 1
    assert payload["total_removed"] == 5
    assert payload["total_size_bytes"] == 30
