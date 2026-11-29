import json
import os
from datetime import date, datetime, time as datetime_time
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from el_ai.telegram.habits import HabitError, HabitStore, handle_habit_command


def _timestamp(day: date, timezone_name: str = "Asia/Baku") -> int:
    local = datetime.combine(day, datetime_time(12, 0), tzinfo=ZoneInfo(timezone_name))
    return int(local.timestamp())


def test_add_checkin_and_reload_with_private_permissions(tmp_path: Path):
    path = tmp_path / "private" / "habits.json"
    store = HabitStore(path)
    habit, created = store.add(123, "مطالعه", now=_timestamp(date(2026, 11, 27)))
    assert created is True
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600

    reloaded = HabitStore(path)
    assert reloaded.load()[0].habits == (habit,)
    checked, added, today = reloaded.check_in(
        123, "مطالعه", now=_timestamp(date(2026, 11, 27))
    )
    assert checked.checkins == (date(2026, 11, 27),)
    assert added is True
    assert today == date(2026, 11, 27)


def test_streaks_are_calculated_from_consecutive_calendar_days(tmp_path: Path):
    store = HabitStore(tmp_path / "habits.json")
    store.add(123, "مطالعه", now=_timestamp(date(2026, 11, 27)))
    for day in (27, 28, 29):
        store.check_in(123, "مطالعه", now=_timestamp(date(2026, 11, day)))

    habit, current, longest, last_day, today = store.stats(
        123, "مطالعه", now=_timestamp(date(2026, 11, 29))
    )
    assert current == 3
    assert longest == 3
    assert habit.total_checkins() == 3
    assert last_day == date(2026, 11, 29)
    assert today == date(2026, 11, 29)

    _, added, _ = store.check_in(
        123, "مطالعه", now=_timestamp(date(2026, 11, 29))
    )
    assert added is False


def test_current_streak_expires_but_longest_streak_is_retained(tmp_path: Path):
    store = HabitStore(tmp_path / "habits.json")
    store.add(123, "پیاده‌روی", now=_timestamp(date(2026, 11, 25)))
    for day in (25, 26, 27):
        store.check_in(123, "پیاده‌روی", now=_timestamp(date(2026, 11, day)))
    _, current, longest, _, _ = store.stats(
        123, "پیاده‌روی", now=_timestamp(date(2026, 11, 29))
    )
    assert current == 0
    assert longest == 3


def test_user_timezones_are_independent_and_affect_checkin_date(tmp_path: Path):
    store = HabitStore(tmp_path / "habits.json")
    store.add(123, "مطالعه", now=1_800_000_000)
    store.set_timezone(123, "Asia/Baku")
    store.add(456, "مطالعه", now=1_800_000_000)

    shared_instant = int(datetime(2026, 11, 28, 22, 30, tzinfo=ZoneInfo("UTC")).timestamp())
    _, _, baku_day = store.check_in(123, "مطالعه", now=shared_instant)
    _, _, utc_day = store.check_in(456, "مطالعه", now=shared_instant)

    assert baku_day == date(2026, 11, 29)
    assert utc_day == date(2026, 11, 28)
    assert store.timezone_for_user(123) == "Asia/Baku"
    assert store.timezone_for_user(456) == "UTC"


def test_duplicate_habits_and_owner_isolation(tmp_path: Path):
    store = HabitStore(tmp_path / "habits.json")
    first, created = store.add(123, "مطالعه", now=1_800_000_000)
    second, duplicate = store.add(123, "مطالعه", now=1_800_000_010)
    assert created is True
    assert duplicate is False
    assert first == second
    assert store.list_for_user(456) == ()
    with pytest.raises(ValueError):
        store.check_in(456, "مطالعه", now=1_800_000_020)


@pytest.mark.parametrize("timezone_name", ["", "Not/AZone", "../UTC", "UTC "])
def test_invalid_timezones_are_rejected(tmp_path: Path, timezone_name: str):
    with pytest.raises(ValueError):
        HabitStore(tmp_path / "habits.json").set_timezone(123, timezone_name)


def test_command_lifecycle_and_timezone_configuration(tmp_path: Path):
    store = HabitStore(tmp_path / "habits.json")
    now = _timestamp(date(2026, 11, 29))
    assert "/habit add NAME" in handle_habit_command(store, 123, "/habit", now=now)
    assert "اضافه شد" in handle_habit_command(store, 123, "/habit add مطالعه", now=now)
    assert "ثبت شد" in handle_habit_command(store, 123, "/habit check مطالعه", now=now)
    assert "قبلاً ثبت شده" in handle_habit_command(store, 123, "/habit check مطالعه", now=now)
    assert "طولانی‌ترین زنجیره" in handle_habit_command(store, 123, "/habit stats مطالعه", now=now)
    assert "مطالعه" in handle_habit_command(store, 123, "/habit list", now=now)
    assert "Asia/Baku" in handle_habit_command(store, 123, "/habit timezone Asia/Baku", now=now)
    assert "حذف شد" in handle_habit_command(store, 123, "/habit delete مطالعه", now=now)


def test_corrupt_state_fails_closed(tmp_path: Path):
    path = tmp_path / "habits.json"
    path.write_text(json.dumps({"version": True, "users": []}), encoding="utf-8")
    with pytest.raises(HabitError):
        HabitStore(path).load()


def test_unsorted_or_duplicate_checkin_dates_are_rejected(tmp_path: Path):
    path = tmp_path / "habits.json"
    path.write_text(
        json.dumps({
            "version": 1,
            "users": [{
                "telegram_user_id": 123,
                "timezone": "UTC",
                "habits": [{
                    "habit_id": "00000000-0000-4000-8000-000000000001",
                    "name": "مطالعه",
                    "created_at": 1_800_000_000,
                    "checkins": ["2026-11-28", "2026-11-27"],
                }],
            }],
        }),
        encoding="utf-8",
    )
    with pytest.raises(HabitError):
        HabitStore(path).load()


def test_unknown_timezone_in_persisted_state_fails_closed(tmp_path: Path):
    path = tmp_path / "habits.json"
    path.write_text(
        json.dumps({
            "version": 1,
            "users": [{
                "telegram_user_id": 123,
                "timezone": "Not/AZone",
                "habits": [],
            }],
        }),
        encoding="utf-8",
    )
    with pytest.raises(HabitError):
        HabitStore(path).load()
