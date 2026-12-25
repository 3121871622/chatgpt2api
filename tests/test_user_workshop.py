"""Creative workshop (1.2.1): curated items, import and P0 publication flow."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

import services.prompt_library_service as prompt_module
import services.user_workshop_service as workshop_module
from contracts.prompts import PromptLibraryItem
from services.user_billing_service import UserBillingService
from services.user_workshop_service import UserWorkshopService, WorkshopError


def _service(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'workshop.db').as_posix()}"
    billing = UserBillingService(url)
    monkeypatch.setattr(workshop_module, "user_billing_service", billing)
    return UserWorkshopService()


def test_workshop_crud_draft_publish_delete(tmp_path, monkeypatch):
    service = _service(tmp_path, monkeypatch)
    created = service.create_item({
        "title": "海边玻璃小屋",
        "prompt": "清晨海边的玻璃小屋，暖色阳光，电影感，超清细节",
        "cover_url": "https://example.test/cover.jpg",
        "tags": "海边, 建筑",
        "model": "gpt-image-2",
        "image_mode": "edit",
    })
    assert created["status"] == "draft"
    assert created["image_mode"] == "edit"
    assert created["tags"] == ["海边", "建筑"]
    assert service.list_items(published_only=True) == []
    assert len(service.list_items()) == 1

    updated = service.update_item(created["id"], {"status": "published", "sort_weight": 3})
    assert updated and updated["status"] == "published"
    assert updated["sort_weight"] == 3
    public = service.list_items(published_only=True)
    assert [item["id"] for item in public] == [created["id"]]
    assert public[0]["prompt"] == created["prompt"]

    with pytest.raises(WorkshopError):
        service.update_item(created["id"], {"status": "unknown"})
    with pytest.raises(WorkshopError):
        service.create_item({"title": "", "prompt": "x"})
    assert service.delete_item(created["id"]) is True
    assert service.get_item(created["id"]) is None
    assert service.delete_item(created["id"]) is False


def test_workshop_import_snapshots_prompt_item_and_skips_duplicates(tmp_path, monkeypatch):
    service = _service(tmp_path, monkeypatch)
    item = PromptLibraryItem(
        id="source:item-1",
        source_id="source",
        source_name="Prompt Source",
        title="电影感人像",
        prompt="a cinematic portrait of a traveler, golden hour, 85mm",
        description="示例说明",
        preview="https://example.test/preview.jpg",
        author="alice",
        tags=("portrait", "film"),
        image_model="gpt-image-2",
        image_size="4:3",
        image_mode="edit",
        link="https://example.test/source/item-1",
    )
    fake_view = SimpleNamespace(revision="rev-42", items=(item,))
    monkeypatch.setattr(prompt_module, "prompt_library_service", SimpleNamespace(view=lambda: fake_view))

    result = service.import_from_prompt_library(limit=1)
    assert result == {"imported": 1, "skipped": 0, "total_prompts": 1}
    public = service.list_items(published_only=True)
    assert len(public) == 1
    saved = public[0]
    assert saved["prompt_item_id"] == "source:item-1"
    assert saved["prompt_revision"] == "rev-42"
    assert saved["prompt"] == item.prompt
    assert saved["cover_url"] == item.preview
    assert saved["tags"] == ["portrait", "film"]
    assert saved["image_mode"] == "edit"
    assert saved["source_name"] == "Prompt Source"

    again = service.import_from_prompt_library(limit=1)
    assert again["imported"] == 0
    assert len(service.list_items()) == 1

    # Deleting the source prompt does not break the workshop snapshot.
    monkeypatch.setattr(prompt_module, "prompt_library_service", SimpleNamespace(view=lambda: SimpleNamespace(revision="rev-43", items=())))
    assert service.list_items(published_only=True)[0]["prompt"] == item.prompt


def test_workshop_first_visit_seeds_from_preview_prompts(tmp_path, monkeypatch):
    service = _service(tmp_path, monkeypatch)
    item = PromptLibraryItem(
        id="seed:item-1",
        source_id="seed",
        source_name="Seed Source",
        title="Seed 作品",
        prompt="a quiet lighthouse at dawn",
        preview="https://example.test/seed.jpg",
    )
    monkeypatch.setattr(
        prompt_module,
        "prompt_library_service",
        SimpleNamespace(view=lambda: SimpleNamespace(revision="rev-1", items=(item,))),
    )
    items = service.list_items(published_only=True)
    assert len(items) == 1
    assert items[0]["title"] == "Seed 作品"
    assert items[0]["cover_url"] == item.preview
    # The same first-visit call must not duplicate content.
    assert len(service.list_items(published_only=True)) == 1


def test_workshop_backfills_edit_mode_from_prompt_library(tmp_path, monkeypatch):
    service = _service(tmp_path, monkeypatch)
    created = service.create_item({
        "title": "旧条目", "prompt": "old prompt", "params": {"size": "1024x1024"},
        "prompt_item_id": "old:1",
    })
    assert created["image_mode"] == ""
    item = PromptLibraryItem(
        id="old:1", source_id="old", source_name="Old", title="旧条目",
        prompt="old prompt", preview="https://example.test/old.jpg", image_mode="edit",
    )
    monkeypatch.setattr(
        prompt_module,
        "prompt_library_service",
        SimpleNamespace(view=lambda: SimpleNamespace(revision="r", items=(item,))),
    )
    result = service.backfill_prompt_modes()
    assert result["updated"] == 1
    updated = service.get_item(created["id"], published_only=False)
    assert updated and updated["image_mode"] == "edit"
    assert updated["params"]["size"] == "1024x1024"


def test_workshop_assistant_parses_json_and_fenced_json():
    from api.user_workshop import _parse_assistant_payload

    reply, prompt = _parse_assistant_payload('{"reply":"已经整理好了","prompt":"a cat at night"}')
    assert reply == "已经整理好了"
    assert prompt == "a cat at night"

    reply, prompt = _parse_assistant_payload('```json\n{"reply":"好","prompt":"watercolor forest"}\n```')
    assert reply == "好"
    assert prompt == "watercolor forest"


def test_workshop_assistant_keeps_plain_reply_without_a_prompt():
    from api.user_workshop import _assistant_reply_text, _parse_assistant_payload

    result = {"choices": [{"message": {"role": "assistant", "content": "可以再具体一点吗？"}}]}
    reply, prompt = _parse_assistant_payload(_assistant_reply_text(result))
    assert reply == "可以再具体一点吗？"
    assert prompt == ""
