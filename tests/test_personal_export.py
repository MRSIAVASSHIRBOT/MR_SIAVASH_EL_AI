import json
from datetime import date, datetime, time as datetime_time, timezone
from pathlib import Path

from el_ai.telegram.bookmarks import BookmarkStore
from el_ai.telegram.gamification import GamificationStore
from el_ai.telegram.habits import HabitStore
from el_ai.telegram.pomodoro import PomodoroStore
from el_ai.telegram.reminders import ReminderStore
from el_ai.telegram.wordle import WordleStore
from el_ai.telegram.personal_export import build_personal_export


def _timestamp(day: date) -> int:
    return int(datetime.combine(day, datetime_time(12, 0), tzinfo=timezone.utc).timestamp())


def test_personal_export_contains_only_the_requesting_users_records(tmp_path: Path):
    stores = {
        "bookmarks": BookmarkStore(tmp_path / "bookmarks.json"),
        "habits": HabitStore(tmp_path / "habits.json"),
        "reminders": ReminderStore(tmp_path / "reminders.json"),
        "pomodoro": PomodoroStore(tmp_path / "pomodoro.json"),
        "gamification": GamificationStore(tmp_path / "gamification.json"),
        "wordle": WordleStore(tmp_path / "wordle.json"),
    }
    now = _timestamp(date(2026, 11, 29))
    stores["bookmarks"].add(123, "https://example.com", ["work"], now=now)
    stores["bookmarks"].add(456, "https://private.example", ["private"], now=now)
    stores["habits"].add(123, "مطالعه", now=now)
    stores["habits"].check_in(123, "مطالعه", now=now)
    stores["habits"].add(456, "راز", now=now)
    stores["reminders"].add(123, now + 3600, "UTC", "تماس", now=now)
    stores["reminders"].add(456, now + 3600, "UTC", "متن خصوصی دیگر", now=now)
    stores["pomodoro"].start(123, 25, now=now)
    stores["pomodoro"].start(456, 25, now=now)
    stores["gamification"].record_activity(123, 1, now=now)
    stores["gamification"].record_activity(456, 2, now=now)
    stores["wordle"].get_or_start(123, now=now)
    stores["wordle"].get_or_start(456, now=now)

    exported = build_personal_export(
        123,
        bookmarks=stores["bookmarks"],
        habits=stores["habits"],
        reminders=stores["reminders"],
        pomodoro=stores["pomodoro"],
        gamification=stores["gamification"],
        wordle=stores["wordle"],
        now=now,
    )
    assert "https://example.com" in exported
    assert "https://private.example" not in exported
    assert "متن خصوصی دیگر" not in exported
    assert "مطالعه" in exported
    assert "Player-" not in exported
    assert "telegram_user_id" not in exported


def test_personal_export_is_versioned_and_json_parseable(tmp_path: Path):
    stores = {
        "bookmarks": BookmarkStore(tmp_path / "bookmarks.json"),
        "habits": HabitStore(tmp_path / "habits.json"),
        "reminders": ReminderStore(tmp_path / "reminders.json"),
        "pomodoro": PomodoroStore(tmp_path / "pomodoro.json"),
        "gamification": GamificationStore(tmp_path / "gamification.json"),
        "wordle": WordleStore(tmp_path / "wordle.json"),
    }
    now = _timestamp(date(2026, 11, 29))
    encoded = build_personal_export(
        123,
        bookmarks=stores["bookmarks"],
        habits=stores["habits"],
        reminders=stores["reminders"],
        pomodoro=stores["pomodoro"],
        gamification=stores["gamification"],
        wordle=stores["wordle"],
        now=now,
    )
    payload = json.loads(encoded)
    assert payload["schema"] == "mr-siavash-el-ai.personal-export.v1"
    assert "Hub private memory" in payload["scope"]["excluded"]
    assert "local preferences and consent profile" in payload["scope"]["excluded"]
    assert set(payload["data"]) == {
        "bookmarks", "habits", "reminders", "pomodoro", "gamification", "wordle"
    }


def test_personal_export_rejects_invalid_owner(tmp_path: Path):
    stores = {
        "bookmarks": BookmarkStore(tmp_path / "bookmarks.json"),
        "habits": HabitStore(tmp_path / "habits.json"),
        "reminders": ReminderStore(tmp_path / "reminders.json"),
        "pomodoro": PomodoroStore(tmp_path / "pomodoro.json"),
        "gamification": GamificationStore(tmp_path / "gamification.json"),
        "wordle": WordleStore(tmp_path / "wordle.json"),
    }
    try:
        build_personal_export(
            True,
            bookmarks=stores["bookmarks"],
            habits=stores["habits"],
            reminders=stores["reminders"],
            pomodoro=stores["pomodoro"],
            gamification=stores["gamification"],
            wordle=stores["wordle"],
            now=1_800_000_000,
        )
    except ValueError:
        pass
    else:
        raise AssertionError("Boolean user IDs must not be accepted")
