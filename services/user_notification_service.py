"""Event switches for user-portal e-mail notifications (1.9.90).

The SMTP transport and master switch live in ``user_email_service``; this
small file only decides which notification events are eligible to send.
It is independent from the mail settings so changing a switch can never lose
the SMTP password.  Missing file means all events are enabled.
"""
from __future__ import annotations

import json
import os
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from services.application_database import DEFAULT_DATA_DIR
from utils.timezone import beijing_now_str

FILENAME = "user_notification_settings.json"
EVENT_FIELDS = (
    "welcome_enabled",
    "order_paid_enabled",
    "subscription_started_enabled",
    "verification_code_enabled",
)
DEFAULTS: dict[str, bool] = {field: True for field in EVENT_FIELDS}


class UserNotificationError(ValueError):
    pass


class UserNotificationService:
    def __init__(self, data_dir: Path | str | None = None) -> None:
        self._data_dir = Path(data_dir) if data_dir is not None else Path(DEFAULT_DATA_DIR)
        self._path = self._data_dir / FILENAME
        self._lock = threading.RLock()

    def _defaults(self) -> dict[str, Any]:
        return {**DEFAULTS, "updated_at": ""}

    def _load(self) -> dict[str, Any]:
        state = self._defaults()
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return state
        if isinstance(raw, Mapping):
            for field in EVENT_FIELDS:
                if field in raw:
                    state[field] = bool(raw.get(field))
            if raw.get("updated_at"):
                state["updated_at"] = str(raw["updated_at"])
        return state

    def settings(self) -> dict[str, Any]:
        with self._lock:
            return self._load()

    def is_event_enabled(self, kind: str) -> bool:
        key = f"{str(kind or '').strip()}_enabled"
        if key not in EVENT_FIELDS:
            return True
        return bool(self.settings().get(key, True))

    def update_settings(self, patch: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(patch, Mapping):
            raise UserNotificationError("通知配置必须是 JSON 对象")
        allowed = set(EVENT_FIELDS) | {"updated_at"}
        updates = {key: value for key, value in patch.items() if key in allowed}
        with self._lock:
            state = self._load()
            for field in EVENT_FIELDS:
                if field in updates:
                    if isinstance(updates[field], bool):
                        state[field] = updates[field]
                    elif isinstance(updates[field], (int, float)) and not isinstance(updates[field], bool):
                        state[field] = bool(updates[field])
                    else:
                        raise UserNotificationError(f"{field} 必须是布尔值")
            state["updated_at"] = beijing_now_str()
            self._data_dir.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(self._path.suffix + ".tmp")
            tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp, self._path)
            return dict(state)


user_notification_service = UserNotificationService()


def is_event_enabled(kind: str) -> bool:
    return user_notification_service.is_event_enabled(kind)


def get_settings() -> dict[str, Any]:
    return user_notification_service.settings()


def update_settings(patch: Mapping[str, Any]) -> dict[str, Any]:
    return user_notification_service.update_settings(patch)
