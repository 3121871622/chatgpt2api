"""Vane Chinese workshop templates: data, idempotent import and backup/restore."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

import api.user_workshop as workshop_api
import services.user_workshop_service as workshop_module
from services.user_billing_service import UserBillingService
from services.user_workshop_service import UserWorkshopService

ROOT = Path(__file__).resolve().parents[1]
DATA_FILE = ROOT / "services" / "vane_workshop_skills.json"
CATALOG = json.loads(DATA_FILE.read_text(encoding="utf-8"))
CJK = re.compile(r"[\u4e00-\u9fff]")
COMMIT = "82cce89548afd91367e8a5286a2e37495ee27824"
REPO_BLOB = f"https://github.com/VaneAi888/vane-gpt-image-skills/blob/{COMMIT}/"


def _service(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'vane-workshop.db').as_posix()}"
    billing = UserBillingService(url)
    monkeypatch.setattr(workshop_module, "user_billing_service", billing)
    return UserWorkshopService()


def test_vane_data_is_complete_chinese_and_has_valid_local_covers():
    assert CATALOG["schema_version"] == 1
    source = CATALOG["source"]
    assert source["repo"] == "VaneAi888/vane-gpt-image-skills"
    assert source["commit"] == COMMIT
    assert source["license"] == "MIT" and source["author"] == "VaneAi888"
    assert source["license_url"].endswith(f"/blob/{COMMIT}/LICENSE")

    themes = CATALOG["themes"]
    items = CATALOG["items"]
    assert len(themes) == 7
    assert len({theme["skill"] for theme in themes}) == 7
    assert len({theme["category"] for theme in themes}) == 7
    # Target is 28±; this batch deliberately ships exactly 4 per theme.
    assert 21 <= len(items) <= 35 and len(items) == 28
    counts = {theme["skill"]: 0 for theme in themes}
    covers = {theme["skill"]: theme["cover_url"] for theme in themes}
    assert len(set(covers.values())) == 7

    for theme in themes:
        cover_name = theme["cover_url"].rsplit("/", 1)[-1]
        assert re.fullmatch(r"[a-f0-9]{32}\.webp", cover_name), cover_name
        cover_path = ROOT / "data" / "workshop_covers" / cover_name
        assert cover_path.is_file(), cover_path
        assert cover_path.stat().st_size < 200_000
        with Image.open(cover_path) as image:
            assert image.format == "WEBP"
            assert image.width == 480
        assert theme["cover_original_path"]
        assert theme["source_path"] and theme["doc_path"]
        assert CJK.search(theme["name"]) and CJK.search(theme["summary"])

    seen_ids: set[str] = set()
    seen_item_covers: set[str] = set()
    for item in items:
        counts[item["theme"]] += 1
        prompt_id = item["prompt_item_id"]
        assert prompt_id.startswith(f"vane:{item['theme']}:")
        assert prompt_id == f"vane:{item['theme']}:{item['slug']}"
        assert prompt_id not in seen_ids
        seen_ids.add(prompt_id)
        assert item["slug"] and "/" not in item["slug"] and " " not in item["slug"]

        # Titles, prompts and organisation labels are all Chinese.
        assert CJK.search(item["title"]) and CJK.search(item["prompt"])
        assert CJK.search(item["category"]) and any(CJK.search(tag) for tag in item["tags"])
        assert item["category"] in {theme["category"] for theme in themes}
        assert "适用场景：" in item["description"] and "说明：" in item["description"]
        assert item["theme"] in counts

        # Source / attribution / pinned commit / license fields.
        assert item["source_id"] == "vane-gpt-image-skills"
        assert item["source_name"]
        assert COMMIT in item["prompt_revision"]
        assert item["author"] == "VaneAi888"
        assert item["credit_url"].startswith(REPO_BLOB)
        assert item["credit_url"].endswith(item["original_path"])
        assert item["license"] == "MIT"
        assert item["license_url"].endswith(f"/blob/{COMMIT}/LICENSE")
        params = item["params"]
        assert params["source"] == "VaneAi888/vane-gpt-image-skills"
        assert params["source_commit"] == COMMIT
        assert params["original_path"] == item["original_path"]
        assert params["license"] == "MIT"
        assert params["image_mode"] == item["image_mode"]
        assert item["image_mode"] in {"generate", "edit"}
        assert item["type"] == "image" and item["status"] == "published"
        assert item["model"] == "gpt-image-2"
        # Every template has its own generated cover; the old theme-level
        # contact sheet made all four cards in a theme look identical.
        item_cover_name = item["cover_url"].rsplit("/", 1)[-1]
        assert re.fullmatch(r"[a-f0-9]{32}\.webp", item_cover_name), item_cover_name
        item_cover_path = ROOT / "data" / "workshop_covers" / item_cover_name
        assert item_cover_path.is_file(), item_cover_path
        assert item_cover_path.stat().st_size < 200_000
        with Image.open(item_cover_path) as image:
            assert image.format == "WEBP" and image.width == 480 and image.height == 480
        seen_item_covers.add(item["cover_url"])
        assert item["reference_image_urls"] == []
        assert set(item["params"]["slots"]) == set(re.findall(r"【[^【】]+】", item["prompt"]))

    assert all(count == 4 for count in counts.values()), counts
    assert len(seen_item_covers) == 28
    assert sum(counts.values()) == len(items) - 0


def test_import_vane_is_idempotent_and_upserts_by_prompt_item_id(tmp_path, monkeypatch):
    service = _service(tmp_path, monkeypatch)
    first = service.import_vane_workshop_skills()
    assert first["checked"] == 28
    assert first["imported"] == first["inserted"] == 28
    assert first["updated"] == 0 and first["deleted"] == 0
    assert first["total"] == 28
    assert first["source_commit"] == COMMIT

    seeded = service.list_items(published_only=False)
    assert len(seeded) == 28
    assert {item["prompt_item_id"] for item in seeded} == {item["prompt_item_id"] for item in CATALOG["items"]}
    assert all(item["status"] == "published" and item["cover_url"] for item in seeded)
    ids = {item["prompt_item_id"]: item["id"] for item in seeded}
    source_by_id = {item["prompt_item_id"]: item for item in CATALOG["items"]}
    for saved in seeded:
        source = source_by_id[saved["prompt_item_id"]]
        for key in (
            "title", "prompt", "description", "category", "tags", "credit_url",
            "source_name", "source_id", "prompt_revision", "cover_url", "image_mode", "params",
        ):
            assert saved[key] == source[key], (saved["prompt_item_id"], key)

    second = service.import_vane_workshop_skills()
    assert second["inserted"] == second["imported"] == 0
    assert second["updated"] == 0 and second["unchanged"] == 28
    assert second["total"] == 28
    assert {item["prompt_item_id"]: item["id"] for item in service.list_items(published_only=False)} == ids

    # A manual edit is restored by the next upsert (same row id, no duplicate).
    target = next(item for item in seeded if item["prompt_item_id"].endswith(":q-chibi-work"))
    service.update_item(target["id"], {"title": "被手动改掉的标题"})
    third = service.import_vane_workshop_skills()
    assert third["updated"] == 1 and third["unchanged"] == 27
    assert third["inserted"] == 0 and third["total"] == 28
    restored = service.get_item(target["id"], published_only=False)
    assert restored and restored["title"] == target["title"]


def test_replace_mode_removes_old_rows_and_keeps_existing_vane_ids(tmp_path, monkeypatch):
    service = _service(tmp_path, monkeypatch)
    old = service.create_item({
        "title": "旧英文案例", "prompt": "an old english prompt", "status": "published",
        "prompt_item_id": "old:english:1",
    })
    old2 = service.create_item({
        "title": "另一条旧英文案例", "prompt": "another old english prompt", "status": "published",
        "prompt_item_id": "old:english:2",
    })

    result = service.import_vane_workshop_skills(replace=True)
    assert result["deleted"] == 2
    assert result["inserted"] == 28
    assert result["total"] == 28
    remaining = service.list_items(published_only=False)
    assert len(remaining) == 28
    assert old["id"] not in {item["id"] for item in remaining}
    assert old2["id"] not in {item["id"] for item in remaining}
    vane_ids = {item["prompt_item_id"]: item["id"] for item in remaining}

    again = service.import_vane_workshop_skills(replace=True)
    assert again["deleted"] == 0
    assert again["inserted"] == 0 and again["updated"] == 0
    assert again["unchanged"] == 28 and again["total"] == 28
    assert {item["prompt_item_id"]: item["id"] for item in service.list_items(published_only=False)} == vane_ids


def test_export_snapshot_and_restore_roundtrip_preserves_ids_and_timestamps(tmp_path, monkeypatch):
    service = _service(tmp_path, monkeypatch)
    for index in range(2):
        service.create_item({
            "title": f"旧作品 {index}",
            "prompt": f"old prompt {index}",
            "status": "published",
            "prompt_item_id": f"old:backup:{index}",
            "sort_weight": index,
            "image_mode": "edit",
            "params": {"image_mode": "edit", "size": "1024x1024", "n": 1},
        })
    before = service.export_snapshot()
    assert before["count"] == 2
    before_items = before["items"]
    before_ids = [item["id"] for item in before_items]

    service.import_vane_workshop_skills(replace=True)
    assert len(service.list_items(published_only=False)) == 28

    restored = service.restore_snapshot(before)
    assert restored == {"restored": 2, "deleted": 28, "total": 2, "replaced": True}
    after_items = service.export_snapshot()["items"]
    assert [item["id"] for item in after_items] == before_ids
    assert after_items == before_items


def test_admin_import_vane_endpoint(tmp_path, monkeypatch):
    service = _service(tmp_path, monkeypatch)
    monkeypatch.setattr(workshop_api, "require_admin", lambda authorization=None: {"id": "admin", "role": "admin"})
    app = FastAPI()
    app.include_router(workshop_api.create_router())
    client = TestClient(app)

    response = client.post("/api/admin/workshop/import-vane", json={"replace": True})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["inserted"] == 28 and result["total"] == 28
    again = client.post("/api/admin/workshop/import-vane", json={})
    assert again.status_code == 200, again.text
    assert again.json()["inserted"] == 0 and again.json()["total"] == 28

    listed = client.get("/api/admin/workshop/items")
    assert listed.status_code == 200
    assert len(listed.json()["items"]) == 28
    assert all(CJK.search(row["title"]) for row in listed.json()["items"])


def _backup_path() -> Path | None:
    configured = os.environ.get("VANE_WORKSHOP_BACKUP", "").strip()
    candidates = []
    if configured:
        candidates.append(Path(configured))
    candidates.append(
        Path.home() / "Documents" / "deepseek-harness" / "default-workspace"
        / "migration_20261220" / "workshop_items_backup_before_vane.json"
    )
    for path in candidates:
        if path.is_file():
            return path
    return None


def test_real_pre_vane_backup_has_2536_items_and_is_restorable(tmp_path, monkeypatch):
    backup = _backup_path()
    if backup is None:
        pytest.skip("pre-Vane workshop backup is not present in this environment")
    payload = json.loads(backup.read_text(encoding="utf-8-sig"))
    raw = payload.get("items") if isinstance(payload, dict) else payload
    assert isinstance(raw, list) and len(raw) == 2536
    assert all(item.get("source_id") != "vane-gpt-image-skills" for item in raw[:20])

    service = _service(tmp_path, monkeypatch)
    result = service.restore_snapshot(payload, replace=True)
    assert result["restored"] == 2536
    assert result["total"] == 2536
    restored = service.list_items(published_only=False)
    assert len(restored) == 2536
    assert all(row["status"] == "published" for row in restored)
    assert {row["id"] for row in restored} == {int(item["id"]) for item in raw}
