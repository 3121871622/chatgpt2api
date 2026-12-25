"""Model vendor metadata / local icon binding tests (1.9.100)."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

import services.model_profile_service as profile_module
import services.model_vendor_service as vendor_module
import services.user_billing_service as billing_module
import services.user_portal_service as portal_module
from services.model_profile_service import ModelProfileService
from services.user_billing_service import UserBillingService
from services.user_portal_service import UserPortalService


def test_provider_icons_keep_native_aspect_ratio():
    """Regression for the 1.2.0 24x260 viewBox bug (logos rendered as a bar)."""
    icons_dir = Path(__file__).resolve().parents[1] / "web-vue" / "src" / "user" / "assets" / "provider-icons"
    files = sorted(icons_dir.glob("*.svg"))
    assert len(files) >= 30
    for path in files:
        match = re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', path.read_text(encoding="utf-8"))
        assert match, path.name
        width, height = float(match.group(1)), float(match.group(2))
        # Wordmarks such as NVIDIA are naturally wide; the old 24x260 bug
        # produced ratios above 10, so 8 still catches it without rejecting
        # legitimate horizontal logos.
        assert max(width / height, height / width) <= 8.0, f"{path.name} is squeezed: {width}x{height}"


def test_vendor_seed_icon_metadata_model_counts_and_rename_sync(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'vendors.db').as_posix()}"
    portal = UserPortalService(data_dir=tmp_path, database_url=url, password_iterations=10_000)
    billing = UserBillingService(url)
    monkeypatch.setattr(portal_module, "user_portal_service", portal)
    monkeypatch.setattr(billing_module, "user_billing_service", billing)
    monkeypatch.setattr(vendor_module, "user_billing_service", billing)
    service = vendor_module.ModelVendorService()
    profile = ModelProfileService()

    vendors = service.list_vendors(include_counts=True)
    assert len(vendors) >= 30
    meta = service.vendor_meta()
    assert meta["deepseek"]["icon"] == "deepseek"
    assert meta["deepseek harness"]["icon"] == "deepseek"
    assert "openai" in {item["icon"] for item in vendors}

    profile.save_profile("gpt-6", {"vendor": "DeepSeek"})
    vendor_by_name = {item["name"]: item for item in service.list_vendors(include_counts=True)}
    assert "gpt-6" in vendor_by_name["DeepSeek"]["models"]
    assert vendor_by_name["DeepSeek"]["model_count"] >= 1

    updated = service.update_vendor(vendor_by_name["DeepSeek"]["id"], {
        "name": "DeepSeek 2",
        "icon": "deepseek",
        "color": "#123456",
    })
    assert updated["name"] == "DeepSeek 2"
    assert updated["icon"] == "deepseek"
    assert profile.get_detail("gpt-6")["vendor"] == "DeepSeek 2"

    with pytest.raises(vendor_module.ModelVendorError):
        service.delete_vendor(updated["id"])
    empty = next(item for item in vendors if item["model_count"] == 0)
    assert service.delete_vendor(empty["id"])["deleted"] is True
