from services.account_view import account_row


def _row(account: dict) -> dict:
    return account_row(account, available=True, unlimited_quota=False)


def test_memory_label_disabled() -> None:
    row = _row({
        "memory_disabled_at": 1,
        "memory_disable_result": "disabled",
        "memory_settings": {"m3m": False, "sunshine": False, "moonshine": False},
    })
    assert row["memory_state"] == "disabled"
    assert row["memory_label"] == "记忆关"


def test_memory_label_failed() -> None:
    row = _row({"memory_disable_result": "failed", "memory_disable_error": "401"})
    assert row["memory_state"] == "failed"
    assert row["memory_label"] == "记忆失败"


def test_memory_label_enabled_and_unknown() -> None:
    enabled = _row({"memory_settings": {"m3m": True, "sunshine": True, "moonshine": True}})
    assert enabled["memory_label"] == "记忆开"
    unknown = _row({})
    assert unknown["memory_label"] == "记忆未检测"
