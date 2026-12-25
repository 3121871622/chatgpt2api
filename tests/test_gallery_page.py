"""1.9.63: gallery page filtering/projection semantics + image-extension fast path.

``/api/images`` used to build a full gallery row (expiry parse, tag cleanup,
genbox state, thumbnail URL) for every indexed asset (~11k) before slicing the
requested page.  The page now filters raw items first and projects only the
page window; these tests pin pagination/filter/size semantics and that row
projection is bounded by the page size.  ``_is_image_rel`` gained a fast path
for normalized relative keys; parity with the full validator is asserted.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Mapping

import pytest
from fastapi import HTTPException

import services.gallery_view as gallery_view
import services.image_storage_service as storage_service
from utils.timezone import beijing_now


def _created(hours_ago: float) -> str:
    return (beijing_now().replace(tzinfo=None) - timedelta(hours=hours_ago)).strftime(
        "%Y-%m-%d %H:%M:%S"
    )


def _items() -> list[dict[str, Any]]:
    return [
        {
            "rel": "2026/12/16/a.png",
            "path": "2026/12/16/a.png",
            "name": "a.png",
            "created_at": _created(1),
            "size": 100,
            "date": "2026-12-16",
            "storage": "imagebed",
            "local": True,
            "imagebed": True,
            "remote_url": "https://image.317ak.com/i/2026/12/16/a.png",
            "url": "https://image.317ak.com/i/2026/12/16/a.png",
            "width": 1024,
            "height": 1024,
        },
        {
            "rel": "2026/12/16/b.jpg",
            "path": "2026/12/16/b.jpg",
            "name": "b.jpg",
            "created_at": _created(48),
            "size": 250,
            "date": "2026-12-16",
            "storage": "local",
            "local": True,
            "imagebed": False,
            "url": "https://free.example.com/images/2026/12/16/b.jpg",
            "width": 512,
            "height": 512,
        },
        {
            "rel": "2026/12/15/c.webp",
            "path": "2026/12/15/c.webp",
            "name": "c.webp",
            "created_at": _created(2),
            "size": 50,
            "date": "2026-12-15",
            "storage": "both",
            "local": True,
            "webdav": True,
            "imagebed": False,
            "remote_url": "https://r2.example.com/c.webp",
            "url": "https://cdn.example.com/c.webp",
        },
    ]


TAGS = {
    "2026/12/16/a.png": ["cat", "cat", " "],
    "2026/12/16/b.jpg": ["dog"],
}


def _page(**overrides: Any) -> dict[str, Any]:
    params: dict[str, Any] = {
        "base_url": "https://free.example.com",
        "tags_by_path": TAGS,
        "retention_hours": 10,
        "limit": 2,
        "offset": 0,
        "media_type": "all",
    }
    params.update(overrides)
    return gallery_view.gallery_page(_items(), **params)


def test_page_only_projects_requested_window(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    real_row = gallery_view.gallery_row

    def counting_row(item: Mapping[str, object], **kwargs: Any) -> dict[str, Any]:
        calls.append(str(item.get("rel")))
        return real_row(item, **kwargs)

    monkeypatch.setattr(gallery_view, "gallery_row", counting_row)
    page = _page(limit=2, offset=0)
    assert [row["id"] for row in page["items"]] == [
        "2026/12/16/a.png",
        "2026/12/16/b.jpg",
    ]
    assert calls == ["2026/12/16/a.png", "2026/12/16/b.jpg"]

    calls.clear()
    page2 = _page(limit=2, offset=2)
    assert [row["id"] for row in page2["items"]] == ["2026/12/15/c.webp"]
    assert calls == ["2026/12/15/c.webp"]


def test_page_meta_totals_and_facets() -> None:
    page = _page()
    assert page["total"] == 3
    assert page["page"] == 1
    assert page["page_size"] == 2
    assert page["page_count"] == 2
    assert page["has_more"] is True
    assert page["total_size_bytes"] == 400
    assert page["facets"]["media_types"] == {"all": 3, "image": 3}
    assert page["facets"]["tags"] == ["cat", "dog"]
    assert page["schema_version"] == 1
    assert page["retention_hours"] == 10

    second = _page(offset=2)
    assert second["page"] == 2
    assert second["has_more"] is False
    assert second["total_size_bytes"] == 400


def test_tag_and_search_filters_apply_before_projection() -> None:
    tag_page = _page(tag="cat", limit=10)
    assert [row["id"] for row in tag_page["items"]] == ["2026/12/16/a.png"]
    assert tag_page["total"] == 1
    assert tag_page["total_size_bytes"] == 100
    assert tag_page["facets"]["media_types"] == {"all": 1, "image": 1}

    dog_page = _page(tag="dog", limit=10)
    assert [row["id"] for row in dog_page["items"]] == ["2026/12/16/b.jpg"]

    by_name = _page(search="c.webp", limit=10)
    assert [row["id"] for row in by_name["items"]] == ["2026/12/15/c.webp"]

    by_storage = _page(search="both", limit=10)
    assert [row["id"] for row in by_storage["items"]] == ["2026/12/15/c.webp"]

    by_tag = _page(search="DOG", limit=10)
    assert [row["id"] for row in by_tag["items"]] == ["2026/12/16/b.jpg"]

    none = _page(search="no-such-asset", limit=10)
    assert none["total"] == 0
    assert none["items"] == []
    assert none["total_size_bytes"] == 0
    assert none["page_count"] == 1


def test_media_type_filters_and_row_fields() -> None:
    page = _page(media_type="image", limit=10)
    assert page["total"] == 3
    assert page["total_size_bytes"] == 400

    # Only image assets exist; an unknown requested media type selects nothing.
    unknown = _page(media_type="video", limit=10)  # type: ignore[arg-type]
    assert unknown["total"] == 0
    assert unknown["items"] == []
    assert unknown["total_size_bytes"] == 0

    rows = {row["id"]: row for row in page["items"]}
    a = rows["2026/12/16/a.png"]
    assert a["tags"] == ["cat"]
    assert a["storage"] == "imagebed"
    assert a["url"] == "https://image.317ak.com/i/2026/12/16/a.png"
    assert a["expired"] is False
    assert a["available"] is True
    assert a["width"] == 1024
    assert a["thumbnail_url"].endswith("/image-thumbnails/2026/12/16/a.png")

    # Local row older than the 10h retention window is marked expired.
    b = rows["2026/12/16/b.jpg"]
    assert b["storage"] == "local"
    assert b["expired"] is True
    assert b["expires_in_seconds"] == 0
    assert b["expires_at"]

    # Both-storage rows keep the URL produced by list_items (no local fallback
    # rewrite here).
    c = rows["2026/12/15/c.webp"]
    assert c["storage"] == "both"
    assert c["url"] == "https://cdn.example.com/c.webp"
    assert c["local"] is True
    assert c["webdav"] is True
    assert c["imagebed"] is False
    assert c["tags"] == []


def test_empty_and_unbounded_page() -> None:
    empty = gallery_view.gallery_page(
        [],
        base_url="https://free.example.com",
        tags_by_path={},
        retention_hours=10,
        limit=24,
        offset=0,
        media_type="all",
    )
    assert empty["total"] == 0
    assert empty["items"] == []
    assert empty["page"] == 1
    assert empty["page_size"] == 24
    assert empty["page_count"] == 1
    assert empty["total_size_bytes"] == 0
    assert empty["facets"]["tags"] == []

    unbounded = _page(limit=0)
    assert unbounded["total"] == 3
    assert len(unbounded["items"]) == 3
    # _page_meta reports the effective window (all items) when limit is omitted.
    assert unbounded["page_size"] == 3
    assert unbounded["has_more"] is False


def _reference_is_image_rel(path: str) -> bool:
    try:
        safe = storage_service.normalize_image_relative_path(path)
    except HTTPException:
        return False
    from pathlib import Path

    return Path(safe).suffix.lower() in storage_service.IMAGE_EXTENSIONS


@pytest.mark.parametrize(
    "path",
    [
        "2026/12/16/a.png",
        "2026/12/16/a.JPG",
        "2026/12/16/a.jpeg",
        "2026/12/16/a.webp",
        "2026/12/16/a.gif",
        "a/b/c.png",
        "2026/12/16/a.png ",
        " 2026/12/16/a.png",
        "a/../b.png",
        "../a.png",
        "/2026/12/16/a.png",
        "C:/2026/12/16/a.png",
        "2026//12/16/a.png",
        "2026/./12/16/a.png",
        "2026/12/16/a.txt",
        "2026/12/16/a",
        "",
        "   ",
        "2026/12/16/a\n.png",
        "2026/12/16/图.png",
        "2026/12/16/a.png/evil.php",
        "2026/12/16/a.PNG",
    ],
)
def test_is_image_rel_fast_path_matches_full_validator(path: str) -> None:
    assert storage_service._is_image_rel(path) is _reference_is_image_rel(path)
