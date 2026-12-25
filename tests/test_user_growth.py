"""Announcements and audit trail tests (1.9.92)."""
from __future__ import annotations

import services.user_portal_service as portal_module
from services.user_announcement_service import AnnouncementError, UserAnnouncementService
from services.user_audit_service import UserAuditService
from services.user_portal_service import UserPortalService


def _portal(tmp_path, monkeypatch):
    service = UserPortalService(
        data_dir=tmp_path,
        database_url=f"sqlite:///{(tmp_path / 'growth.db').as_posix()}",
        password_iterations=10_000,
    )
    monkeypatch.setattr(portal_module, "user_portal_service", service)
    return service


def test_announcement_lifecycle_and_public_filter(tmp_path, monkeypatch):
    _portal(tmp_path, monkeypatch)
    service = UserAnnouncementService()
    first = service.create({
        "title": "维护通知",
        "body": "今晚 23:00 维护。",
        "tone": "warning",
        "enabled": True,
        "pinned": True,
    })
    assert first["id"] > 0
    assert service.list_public()[0]["title"] == "维护通知"
    assert service.list_admin()[0]["pinned"] is True

    service.update(first["id"], {
        "title": "维护通知（改）",
        "body": "维护已取消。",
        "tone": "info",
        "enabled": False,
        "pinned": False,
        "starts_at": "",
        "expires_at": "",
    })
    assert service.list_public() == []
    assert service.list_admin()[0]["title"].endswith("（改）")

    created = service.create({"title": "第二条", "body": "正文", "enabled": True})
    deleted = service.delete(created["id"])
    assert deleted["deleted"] is True
    assert all(row["id"] != created["id"] for row in service.list_admin())

    for bad in (
        {"title": "", "body": "x"},
        {"title": "x", "body": "y", "tone": "danger"},
    ):
        try:
            service.create(bad)
        except AnnouncementError:
            pass
        else:
            raise AssertionError("invalid announcement accepted")


def test_audit_log_records_and_filters(tmp_path, monkeypatch):
    _portal(tmp_path, monkeypatch)
    service = UserAuditService()
    service.record(
        {"id": "admin", "name": "管理员"},
        "user_rate.set",
        target_type="user",
        target_id="u-1",
        summary="设置用户专属倍率 0.5 倍",
        detail={"multiplier_bp": 5000},
        ip="127.0.0.1",
    )
    service.record(
        {"id": "u-2", "email": "user@example.test"},
        "redemption.redeem",
        target_type="redemption",
        target_id="7",
        summary="用户兑换 500 分钱包金额",
    )
    rows = service.list_logs()
    assert len(rows) == 2 and rows[0]["action"] == "redemption.redeem"
    assert rows[0]["actor_label"] == "user@example.test"
    assert service.list_logs(action="user_rate.set")[0]["detail"]["multiplier_bp"] == 5000
    assert service.list_logs(query="500 分")[0]["action"] == "redemption.redeem"
    assert service.list_logs(query="管理员")[0]["actor_label"] == "管理员"
