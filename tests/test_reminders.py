import json
import time
from datetime import date, datetime, time as datetime_time
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from el_ai.telegram.reminders import (
    ReminderError,
    ReminderStore,
    handle_reminder_command,
    parse_natural_reminder_time,
)


def _timestamp(day: date, hour: int = 12, timezone_name: str = "Asia/Baku") -> int:
    local = datetime.combine(day, datetime_time(hour, 0), tzinfo=ZoneInfo(timezone_name))
    return int(local.timestamp())


def test_parse_relative_english_and_persian_times():
    now = 1_800_000_000
    assert parse_natural_reminder_time("in 15 minutes", "UTC", now=now) == now + 900
    assert parse_natural_reminder_time("۱۵ دقیقه دیگه", "UTC", now=now) == now + 900
    assert parse_natural_reminder_time("in 2 hours", "UTC", now=now) == now + 7200
    assert parse_natural_reminder_time("یادم بنداز ۱ روز دیگر", "UTC", now=now) == now + 86400


def test_parse_today_tomorrow_and_iso_times_in_user_timezone():
    now = _timestamp(date(2026, 11, 29), hour=10)
    tomorrow = parse_natural_reminder_time("فردا ساعت ۱۵:۳۰", "Asia/Baku", now=now)
    expected = int(datetime(2026, 11, 30, 15, 30, tzinfo=ZoneInfo("Asia/Baku")).timestamp())
    assert tomorrow == expected

    iso = parse_natural_reminder_time("2026-12-01 15:30", "Asia/Baku", now=now)
    expected_iso = int(datetime(2026, 12, 1, 15, 30, tzinfo=ZoneInfo("Asia/Baku")).timestamp())
    assert iso == expected_iso


def test_parser_rejects_ambiguous_past_or_unsupported_times():
    now = _timestamp(date(2026, 11, 29), hour=10)
    with pytest.raises(ValueError):
        parse_natural_reminder_time("فردا ساعت ۳", "Asia/Baku", now=now)
    with pytest.raises(ValueError):
        parse_natural_reminder_time("امروز ساعت ۰۹:۳۰", "Asia/Baku", now=now)
    with pytest.raises(ValueError):
        parse_natural_reminder_time("in 0 minutes", "UTC", now=now)
    with pytest.raises(ValueError):
        parse_natural_reminder_time("in 400 days", "UTC", now=now)


def test_add_cancel_and_persist_owner_reminders(tmp_path: Path):
    path = tmp_path / "private" / "reminders.json"
    store = ReminderStore(path)
    now = int(time.time()) + 100
    item = store.add(123, now + 3600, "Asia/Baku", "تماس با خانواده", now=now)
    if path.stat().st_mode & 0o777 != 0o600:
        pytest.skip("POSIX private file permissions are not available")
    reloaded = ReminderStore(path)
    assert reloaded.load() == (item,)
    assert reloaded.list_for_user(456) == ()
    assert reloaded.cancel(456, item.reminder_id) is False
    assert reloaded.cancel(123, item.reminder_id) is True
    assert reloaded.cancel(123, item.reminder_id) is False
    assert reloaded.list_for_user(123)[0].status == "cancelled"


def test_due_batch_and_one_shot_delivery_state(tmp_path: Path):
    store = ReminderStore(tmp_path / "reminders.json")
    now = int(time.time())
    item = store.add(123, now - 1, "UTC", "تماس", now=now - 120)
    assert store.due(now) == (item,)
    assert store.mark_sent(item.reminder_id) is True
    assert store.mark_sent(item.reminder_id) is False
    assert store.due(now + 10) == ()


def test_reminder_state_rejects_corrupt_payload(tmp_path: Path):
    path = tmp_path / "reminders.json"
    path.write_text(json.dumps({"version": True, "reminders": []}), encoding="utf-8")
    with pytest.raises(ReminderError):
        ReminderStore(path).load()


def test_reminder_commands_create_list_and_cancel(tmp_path: Path):
    store = ReminderStore(tmp_path / "reminders.json")
    now = int(time.time()) + 100
    created = handle_reminder_command(
        store, 123, "/remind in 15 minutes | تماس", "UTC", now=now
    )
    assert "یادآور ثبت شد" in created
    listing = handle_reminder_command(store, 123, "/reminders", "UTC", now=now)
    assert "تماس" in listing
    reminder_id = store.list_for_user(123)[0].reminder_id
    cancelled = handle_reminder_command(
        store, 123, f"/remind cancel {reminder_id}", "UTC", now=now
    )
    assert "لغو شد" in cancelled
    assert "یادآور فعالی نداری" in handle_reminder_command(
        store, 123, "/reminders", "UTC", now=now
    )


def test_reminder_command_rejects_ambiguous_time_without_saving(tmp_path: Path):
    store = ReminderStore(tmp_path / "reminders.json")
    now = _timestamp(date(2026, 11, 29), hour=10)
    response = handle_reminder_command(
        store, 123, "/remind فردا ساعت ۳ | تماس", "Asia/Baku", now=now
    )
    assert "زمان یا متن" in response
    assert store.list_for_user(123) == ()
