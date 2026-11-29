import json
import os
import time
from pathlib import Path

import pytest

from el_ai.telegram.pomodoro import (
    PomodoroError,
    PomodoroStore,
    handle_pomodoro_command,
)


def test_start_status_stop_and_restart_persistence(tmp_path: Path):
    path = tmp_path / "state" / "pomodoro.json"
    store = PomodoroStore(path)
    now = int(time.time()) + 3_600
    session = store.start(123, 25, now=now)

    assert session.deadline_at == now + 1_500
    assert path.exists()
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600

    restarted = PomodoroStore(path)
    loaded = restarted.load()
    assert loaded == (session,)
    status = handle_pomodoro_command(
        restarted, 123, "/pomodoro status", now=now + 10
    )
    assert "24:50" in status

    stopped = restarted.stop(123)
    assert stopped is not None
    assert stopped.status == "cancelled"
    assert handle_pomodoro_command(
        restarted, 123, "/pomodoro status", now=now + 11
    ) == "آخرین تایمر متوقف شده است."


def test_only_one_running_timer_per_user(tmp_path: Path):
    store = PomodoroStore(tmp_path / "pomodoro.json")
    store.start(123, now=1_800_000_000)
    with pytest.raises(PomodoroError):
        store.start(123, 5, now=1_800_000_001)
    # A different owner has isolated state.
    second = store.start(456, 5, now=1_800_000_001)
    assert second.telegram_user_id == 456


def test_duration_validation_rejects_invalid_values(tmp_path: Path):
    store = PomodoroStore(tmp_path / "pomodoro.json")
    for value in (0, 121, True, 1.5, "25"):
        with pytest.raises(ValueError):
            store.start(123, value, now=1_800_000_000)


def test_due_completion_is_persisted_and_notification_is_one_shot(tmp_path: Path):
    path = tmp_path / "pomodoro.json"
    store = PomodoroStore(path)
    session = store.start(123, 1, now=1_800_000_000)

    due = store.complete_due(1_800_000_060)
    assert len(due) == 1
    assert due[0].session_id == session.session_id
    assert due[0].status == "completed"
    assert due[0].notification_state == "pending"

    restarted = PomodoroStore(path)
    assert restarted.complete_due(1_800_000_061) == due
    assert restarted.set_notification_state(session.session_id, "sent") is True
    assert restarted.set_notification_state(session.session_id, "sent") is False
    assert restarted.complete_due(1_800_000_062) == ()


def test_quarantined_notification_is_not_retried(tmp_path: Path):
    store = PomodoroStore(tmp_path / "pomodoro.json")
    session = store.start(123, 1, now=1_800_000_000)
    due = store.complete_due(1_800_000_060)
    assert due
    assert store.set_notification_state(session.session_id, "quarantined")
    assert store.complete_due(1_800_000_100) == ()


def test_command_validation_and_help(tmp_path: Path):
    store = PomodoroStore(tmp_path / "pomodoro.json")
    now = int(time.time()) + 3_600
    assert "۲۵ دقیقه" in handle_pomodoro_command(store, 123, "/pomodoro", now=now)
    assert "عدد صحیح" in handle_pomodoro_command(
        store, 123, "/pomodoro start 2.5", now=now
    )
    assert "بین ۱ تا ۱۲۰" in handle_pomodoro_command(
        store, 123, "/pomodoro start 121", now=now
    )
    assert "شروع شد" in handle_pomodoro_command(
        store, 123, "/pomodoro start 1", now=now
    )
    assert "فعال است" in handle_pomodoro_command(
        store, 123, "/pomodoro status", now=now + 10
    )
    assert "متوقف شد" in handle_pomodoro_command(
        store, 123, "/pomodoro stop", now=now + 11
    )


def test_corrupt_state_fails_closed(tmp_path: Path):
    path = tmp_path / "pomodoro.json"
    path.write_text(json.dumps({"version": 999, "sessions": []}), encoding="utf-8")
    with pytest.raises(PomodoroError):
        PomodoroStore(path).load()


def test_oversized_or_invalid_session_state_fails_closed(tmp_path: Path):
    path = tmp_path / "pomodoro.json"
    path.write_text(
        json.dumps({
            "version": 1,
            "sessions": [{
                "session_id": "bad",
                "telegram_user_id": 123,
                "duration_minutes": 1,
                "started_at": 1_800_000_000,
                "deadline_at": 1_800_000_060,
                "notification_update_id": 123,
                "status": "running",
                "notification_state": "pending",
            }],
        }),
        encoding="utf-8",
    )
    with pytest.raises(PomodoroError):
        PomodoroStore(path).load()
