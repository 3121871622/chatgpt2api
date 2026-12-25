"""1.9.67: prune dead image-bed rows from the local image index after cleanup.

The PHP image bed deletes files older than its retention window, but the local
index used to keep those rows forever (10,995 indexed assets while the bed only
held ~300).  ``prune_expired_imagebed_index`` removes image-bed-only rows older
than retention + a grace window while keeping local fallbacks, pending uploads
and fresh entries.
"""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

from services.image_storage_service import ImageStorageService
from utils.timezone import beijing_now


def _stamp(hours_ago: float) -> str:
    return (beijing_now().replace(tzinfo=None) - timedelta(hours=hours_ago)).strftime(
        "%Y-%m-%d %H:%M:%S"
    )


def _item(
    rel: str,
    hours_ago: float,
    *,
    imagebed: bool = True,
    local: bool = False,
    pending: bool = False,
    created_at: str | None = None,
) -> dict[str, object]:
    return {
        "rel": rel,
        "path": rel,
        "name": rel.rsplit("/", 1)[-1],
        "date": rel[:10],
        "size": 100,
        "created_at": _stamp(hours_ago) if created_at is None else created_at,
        "storage": "imagebed" if imagebed and not local else ("both" if imagebed else "local"),
        "local": local,
        "imagebed": imagebed,
        "webdav": False,
        "imagebed_pending": pending,
    }


def _service(tmp_path: Path, items: dict[str, dict[str, object]]) -> ImageStorageService:
    path = tmp_path / "image_index.json"
    path.write_text(json.dumps({"items": items}), encoding="utf-8")
    return ImageStorageService(path)


def test_prunes_only_old_imagebed_only_rows(tmp_path: Path) -> None:
    items = {
        "2026/12/15/dead-old.png": _item("2026/12/15/dead-old.png", 12),
        "2026/12/15/dead-grace.png": _item("2026/12/15/dead-grace.png", 10 + 40 / 60),
        "2026/12/15/within-grace.png": _item("2026/12/15/within-grace.png", 10 + 20 / 60),
        "2026/12/16/recent.png": _item("2026/12/16/recent.png", 2),
        "2026/12/15/local-fallback.png": _item(
            "2026/12/15/local-fallback.png", 12, local=True
        ),
        "2026/12/15/local-only.png": _item(
            "2026/12/15/local-only.png", 12, imagebed=False, local=True
        ),
        "2026/12/15/pending.png": _item("2026/12/15/pending.png", 12, pending=True),
        "2026/12/15/bad-time.png": _item(
            "2026/12/15/bad-time.png", 0, created_at="not-a-date"
        ),
    }
    service = _service(tmp_path, items)

    removed = service.prune_expired_imagebed_index(10)
    assert removed == 2
    remaining = set(service._load_clean_index())
    assert "2026/12/15/dead-old.png" not in remaining
    assert "2026/12/15/dead-grace.png" not in remaining
    assert remaining == {
        "2026/12/15/within-grace.png",
        "2026/12/16/recent.png",
        "2026/12/15/local-fallback.png",
        "2026/12/15/local-only.png",
        "2026/12/15/pending.png",
        "2026/12/15/bad-time.png",
    }

    # Persisted: a fresh service instance sees the pruned index, and a second
    # pass is a no-op.
    reloaded = ImageStorageService(tmp_path / "image_index.json")
    assert set(reloaded._load_clean_index()) == remaining
    assert reloaded.prune_expired_imagebed_index(10) == 0


def test_retention_disabled_or_missing_leaves_index_untouched(tmp_path: Path) -> None:
    items = {"2026/12/15/dead-old.png": _item("2026/12/15/dead-old.png", 48)}
    service = _service(tmp_path, items)
    assert service.prune_expired_imagebed_index(0) == 0
    assert set(service._load_clean_index()) == set(items)

    empty = ImageStorageService(tmp_path / "empty_index.json")
    assert empty.prune_expired_imagebed_index(10) == 0


def test_local_cleanup_prunes_imagebed_index_when_mode_is_imagebed(
    monkeypatch,
) -> None:
    import services.image_service as image_service

    calls: list[int] = []
    monkeypatch.setattr(
        image_service.config,
        "get_image_storage_settings",
        lambda: {"mode": "imagebed", "imagebed_retention_hours": 10},
    )
    monkeypatch.setattr(
        image_service.image_storage_service,
        "prune_expired_imagebed_index",
        lambda hours: calls.append(hours) or 3,
    )
    image_service._prune_imagebed_index_after_local_cleanup()
    assert calls == [10]

    # Other storage modes (or disabled retention) must not touch the index.
    calls.clear()
    monkeypatch.setattr(
        image_service.config,
        "get_image_storage_settings",
        lambda: {"mode": "local", "imagebed_retention_hours": 10},
    )
    image_service._prune_imagebed_index_after_local_cleanup()
    monkeypatch.setattr(
        image_service.config,
        "get_image_storage_settings",
        lambda: {"mode": "imagebed", "imagebed_retention_hours": 0},
    )
    image_service._prune_imagebed_index_after_local_cleanup()
    assert calls == []
