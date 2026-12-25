from __future__ import annotations

from services.user_notification_service import (
    EVENT_FIELDS,
    UserNotificationError,
    UserNotificationService,
)


def test_notification_event_switches_default_on_and_persist(tmp_path):
    service = UserNotificationService(tmp_path)
    initial = service.settings()
    assert all(initial[field] is True for field in EVENT_FIELDS)
    assert service.is_event_enabled("welcome") is True

    saved = service.update_settings({"welcome_enabled": False, "order_paid_enabled": False})
    assert saved["welcome_enabled"] is False
    assert saved["order_paid_enabled"] is False
    assert saved["subscription_started_enabled"] is True
    assert service.is_event_enabled("welcome") is False
    assert service.is_event_enabled("unknown_kind") is True

    reloaded = UserNotificationService(tmp_path)
    assert reloaded.settings()["welcome_enabled"] is False
    assert (tmp_path / "user_notification_settings.json").exists()


def test_notification_event_switches_validate_types(tmp_path):
    service = UserNotificationService(tmp_path)
    try:
        service.update_settings({"welcome_enabled": "false"})
    except UserNotificationError:
        pass
    else:
        raise AssertionError("string boolean should be rejected")
    assert service.settings()["welcome_enabled"] is True
