import json
import os
from datetime import date, datetime, time as datetime_time, timedelta, timezone
from pathlib import Path

import pytest

from el_ai.telegram.gamification import (
    ACHIEVEMENTS,
    MAX_DAILY_XP,
    GamificationError,
    GamificationStore,
    format_achievements,
    format_leaderboard,
    format_profile,
    handle_gamification_command,
)


def _timestamp(day: date) -> int:
    return int(datetime.combine(day, datetime_time(12, 0), tzinfo=timezone.utc).timestamp())


def test_xp_level_streak_and_profile_are_updated_once_per_update(tmp_path: Path):
    path = tmp_path / "private" / "gamification.json"
    store = GamificationStore(path)
    today = date(2026, 11, 29)
    award = store.record_activity(123, 1, now=_timestamp(today))
    assert award.xp_awarded == 10
    assert award.progress.total_xp == 10
    assert award.progress.level == 1
    assert award.progress.current_streak == 1
    assert "first_activity" in award.newly_unlocked
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600

    duplicate = store.record_activity(123, 1, now=_timestamp(today))
    assert duplicate.duplicate is True
    assert duplicate.xp_awarded == 0
    assert duplicate.progress.activity_count == 1
    assert format_profile(duplicate.progress).startswith("پروفایل بازی‌وارسازی")


def test_daily_xp_has_a_hard_cap_and_daily_streak_is_idempotent(tmp_path: Path):
    store = GamificationStore(tmp_path / "gamification.json")
    now = _timestamp(date(2026, 11, 29))
    results = [
        store.record_activity(123, update_id, now=now)
        for update_id in range(1, 12)
    ]
    progress = results[-1].progress
    assert progress.total_xp == MAX_DAILY_XP
    assert progress.daily_xp == MAX_DAILY_XP
    assert progress.current_streak == 1
    next_event_same_day = store.record_activity(123, 12, now=now)
    assert next_event_same_day.progress.current_streak == 1
    assert next_event_same_day.xp_awarded == 0


def test_consecutive_day_streak_and_missed_day_reset(tmp_path: Path):
    store = GamificationStore(tmp_path / "gamification.json")
    days = [date(2026, 11, 27), date(2026, 11, 28), date(2026, 11, 29)]
    for index, day in enumerate(days, start=1):
        result = store.record_activity(123, index, now=_timestamp(day))
    assert result.progress.current_streak == 3
    assert result.progress.longest_streak == 3
    assert "streak_3" in result.progress.achievements

    missed = store.record_activity(123, 4, now=_timestamp(date(2026, 12, 1)))
    assert missed.progress.current_streak == 1
    assert missed.progress.longest_streak == 3


def test_achievements_unlock_at_xp_and_streak_milestones(tmp_path: Path):
    store = GamificationStore(tmp_path / "gamification.json")
    base = date(2026, 1, 1)
    result = None
    for offset in range(30):
        for daily_event in range(5):
            result = store.record_activity(
                123,
                offset * 5 + daily_event + 1,
                now=_timestamp(base + timedelta(days=offset)),
            )
    assert result is not None
    assert result.progress.current_streak == 30
    assert result.progress.longest_streak == 30
    assert result.progress.level >= 5
    assert {"streak_3", "streak_7", "streak_30", "xp_100", "xp_500", "level_5"} <= set(result.progress.achievements)
    assert "تعهد پایدار" in format_achievements(result.progress)


def test_leaderboard_is_ranked_and_never_exposes_telegram_ids(tmp_path: Path):
    store = GamificationStore(tmp_path / "gamification.json")
    now = _timestamp(date(2026, 11, 29))
    store.record_activity(123456789, 1, now=now)
    store.record_activity(987654321, 2, now=now)
    rows = store.leaderboard()
    rendered = format_leaderboard(rows)
    assert len(rows) == 2
    assert rows[0][1].telegram_user_id in {123456789, 987654321}
    assert "123456789" not in rendered
    assert "987654321" not in rendered
    assert "Player-" in rendered


def test_read_only_commands_are_scoped_to_calling_user(tmp_path: Path):
    store = GamificationStore(tmp_path / "gamification.json")
    now = _timestamp(date(2026, 11, 29))
    store.record_activity(123, 1, now=now)
    own = handle_gamification_command(store, 123, "/profile")
    other = handle_gamification_command(store, 456, "/profile")
    assert "XP: 10" in own
    assert "XP: 0" in other
    assert handle_gamification_command(store, 123, "/achievements") is not None
    assert handle_gamification_command(store, 123, "/leaderboard") is not None


def test_corrupt_gamification_state_fails_closed(tmp_path: Path):
    path = tmp_path / "gamification.json"
    path.write_text(json.dumps({"version": True, "users": []}), encoding="utf-8")
    with pytest.raises(GamificationError):
        GamificationStore(path).load()


def test_invalid_update_ids_and_profile_limits_are_rejected(tmp_path: Path):
    store = GamificationStore(tmp_path / "gamification.json")
    for update_id in (True, -1, 1.2, "1"):
        with pytest.raises(ValueError):
            store.record_activity(123, update_id, now=_timestamp(date(2026, 11, 29)))
    with pytest.raises(ValueError):
        store.leaderboard(limit=0)
    with pytest.raises(ValueError):
        store.leaderboard(limit=26)


def test_achievement_catalogue_and_level_math_are_stable(tmp_path: Path):
    store = GamificationStore(tmp_path / "gamification.json")
    now = _timestamp(date(2026, 11, 29))
    profile = store.get(123)
    assert profile.level == 1
    assert profile.xp_to_next_level == 100
    assert len(ACHIEVEMENTS) == 7
    store.record_activity(123, 1, now=now)
    assert store.get(123).xp_to_next_level == 90
