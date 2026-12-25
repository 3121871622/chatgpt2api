"""1.9.64: parsed image-index cache keyed by (mtime_ns, size).

``/api/images`` reads the 11MB image index on every call.  The raw JSON parse
is now cached; ``_load_clean_index`` still returns an isolated copy of every
item so existing mutation-then-save paths keep working.  These tests pin cache
hits, disk-change reload, save invalidation and snapshot isolation.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

import services.image_storage_service as storage_service
from services.image_storage_service import ImageStorageService


def _item(rel: str, *, size: int = 100, storage: str = "imagebed") -> dict[str, object]:
    return {
        "rel": rel,
        "path": rel,
        "name": rel.rsplit("/", 1)[-1],
        "date": rel[:10],
        "size": size,
        "created_at": "2026-12-16 07:00:00",
        "storage": storage,
        "local": True,
        "imagebed": storage == "imagebed",
        "webdav": False,
    }


def _write_index(path: Path, items: dict[str, dict[str, object]]) -> None:
    path.write_text(json.dumps({"items": items}), encoding="utf-8")


@pytest.fixture()
def index_path(tmp_path: Path) -> Path:
    path = tmp_path / "image_index.json"
    _write_index(path, {"2026/12/16/a.png": _item("2026/12/16/a.png")})
    return path


def test_parse_cache_hits_and_disk_change_reloads(
    index_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[Path] = []
    real_reader = storage_service._read_json_object

    def counting_reader(path: Path) -> dict[str, object]:
        calls.append(path)
        return real_reader(path)

    monkeypatch.setattr(storage_service, "_read_json_object", counting_reader)
    service = ImageStorageService(index_path)

    first = service._load_clean_index()
    assert list(first) == ["2026/12/16/a.png"]
    assert len(calls) == 1

    # Same file signature: parsed raw records are reused.
    second = service._load_clean_index()
    assert list(second) == ["2026/12/16/a.png"]
    assert len(calls) == 1

    # Rewriting the file changes size/mtime and must be picked up.
    _write_index(
        index_path,
        {
            "2026/12/16/a.png": _item("2026/12/16/a.png"),
            "2026/12/16/b.jpg": _item("2026/12/16/b.jpg", storage="local"),
        },
    )
    later = time.time() + 2
    os.utime(index_path, (later, later))
    third = service._load_clean_index()
    assert sorted(third) == ["2026/12/16/a.png", "2026/12/16/b.jpg"]
    assert len(calls) == 2


def test_mutating_snapshot_does_not_corrupt_cache(index_path: Path) -> None:
    service = ImageStorageService(index_path)
    first = service._load_clean_index()
    first["2026/12/16/a.png"]["size"] = 999
    first["2026/12/16/a.png"]["storage"] = "local"
    second = service._load_clean_index()
    assert second["2026/12/16/a.png"]["size"] == 100
    assert second["2026/12/16/a.png"]["storage"] == "imagebed"
    # The returned top-level mapping is a fresh dict each time as well.
    assert first is not second


def test_save_index_invalidates_parse_cache(index_path: Path) -> None:
    service = ImageStorageService(index_path)
    loaded = service._load_clean_index()
    loaded["2026/12/16/c.webp"] = _item("2026/12/16/c.webp", storage="local")
    service._save_index(loaded)
    reloaded = service._load_clean_index()
    assert "2026/12/16/c.webp" in reloaded
    assert reloaded["2026/12/16/c.webp"]["storage"] == "local"


def test_missing_index_starts_empty_and_loads_after_creation(tmp_path: Path) -> None:
    path = tmp_path / "missing_index.json"
    service = ImageStorageService(path)
    assert service._load_clean_index() == {}
    _write_index(path, {"2026/12/16/d.png": _item("2026/12/16/d.png")})
    assert list(service._load_clean_index()) == ["2026/12/16/d.png"]
