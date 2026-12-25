from services.task_scheduler import TaskScheduler


def test_scheduler_reserves_foreground_and_shrinks_background(monkeypatch) -> None:
    scheduler = TaskScheduler()
    monkeypatch.setattr(scheduler, "total_slots", lambda: 100)
    monkeypatch.setattr(scheduler, "active_foreground", lambda: 70)
    snapshot = scheduler.snapshot()
    assert snapshot["foreground_reserve"] == 20
    assert snapshot["active_foreground"] == 70
    assert snapshot["background_budget"] == 10
    assert snapshot["memory_workers"] == 5


def test_scheduler_keeps_at_least_one_background_slot(monkeypatch) -> None:
    scheduler = TaskScheduler()
    monkeypatch.setattr(scheduler, "total_slots", lambda: 20)
    monkeypatch.setattr(scheduler, "active_foreground", lambda: 1000)
    snapshot = scheduler.snapshot()
    assert snapshot["background_budget"] == 1
    assert snapshot["queue_workers"] == 1
