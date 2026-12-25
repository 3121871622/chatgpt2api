"""1.9.68: gallery URLs fall back to the local copy once the image bed expired.

The PHP image bed removes files after ``imagebed_retention_hours`` (10h) while
the local fallback copy is kept longer (24h image retention).  Rows that still
have a local file used to keep returning the now-dead image-bed URL; listing
now serves ``/images/...`` for those rows so gallery links stay valid.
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
    local: bool = True,
    imagebed: bool = True,
    r2: bool = False,
    pending: bool = False,
) -> dict[str, object]:
    remote = (
        f"https://r2.example.com/{rel}"
        if r2
        else (f"https://image.317ak.com/i/{rel}" if imagebed and not pending else "")
    )
    item: dict[str, object] = {
        "rel": rel,
        "path": rel,
        "name": rel.rsplit("/", 1)[-1],
        "date": rel[:10],
        "size": 100,
        "created_at": _stamp(hours_ago),
        "storage": "imagebed" if imagebed else "local",
        "local": local,
        "imagebed": imagebed and not pending,
        "webdav": False,
        "remote_url": remote,
        "imagebed_pending": pending,
    }
    if r2:
        item["r2"] = True
        item["r2_storage_id"] = "target-1"
    return item


def _service(tmp_path: Path, items: dict[str, dict[str, object]], *, retention: int) -> ImageStorageService:
    path = tmp_path / "image_index.json"
    path.write_text(json.dumps({"items": items}), encoding="utf-8")
    service = ImageStorageService(path)
    service.settings = lambda: {  # type: ignore[method-assign]
        "public_base_url": "",
        "imagebed_retention_hours": retention,
    }
    return service


def _urls(service: ImageStorageService) -> dict[str, str]:
    items = service.list_items(
        "https://free.example.com",
        refresh_index=False,
        verify_existing=False,
    )
    return {str(item["rel"]): str(item["url"]) for item in items}


def test_expired_imagebed_rows_with_local_copy_use_local_url(tmp_path: Path) -> None:
    items = {
        "2026/12/15/old-both.png": _item("2026/12/15/old-both.png", 12),
        "2026/12/16/fresh-both.png": _item("2026/12/16/fresh-both.png", 2),
        "2026/12/15/old-local-only.png": _item(
            "2026/12/15/old-local-only.png", 12, imagebed=False
        ),
        "2026/12/15/old-r2.png": _item("2026/12/15/old-r2.png", 12, imagebed=False, r2=True),
        "2026/12/15/old-pending.png": _item(
            "2026/12/15/old-pending.png", 12, imagebed=True, pending=True
        ),
    }
    service = _service(tmp_path, items, retention=10)
    urls = _urls(service)

    # Remote expired (>10h + 30min grace) but local copy exists -> local URL.
    assert urls["2026/12/15/old-both.png"] == "https://free.example.com/images/2026/12/15/old-both.png"
    # Remote still within retention -> keep the image-bed URL.
    assert urls["2026/12/16/fresh-both.png"].startswith("https://image.317ak.com/i/")
    # Local-only / R2 / pending rows are unaffected.
    assert urls["2026/12/15/old-local-only.png"] == "https://free.example.com/images/2026/12/15/old-local-only.png"
    assert urls["2026/12/15/old-r2.png"] == "https://r2.example.com/2026/12/15/old-r2.png"
    assert urls["2026/12/15/old-pending.png"].startswith("https://free.example.com/images/")


def test_fallback_disabled_when_retention_zero(tmp_path: Path) -> None:
    items = {"2026/12/15/old-both.png": _item("2026/12/15/old-both.png", 48)}
    service = _service(tmp_path, items, retention=0)
    urls = _urls(service)
    assert urls["2026/12/15/old-both.png"].startswith("https://image.317ak.com/i/")
