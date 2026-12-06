"""Versioned, user-scoped JSON export assembled from local personal stores."""

from __future__ import annotations

import json
from datetime import datetime, timezone

from el_ai.telegram.bookmarks import BookmarkStore
from el_ai.telegram.gamification import GamificationStore
from el_ai.telegram.habits import HabitStore
from el_ai.telegram.pomodoro import PomodoroStore
from el_ai.telegram.reminders import ReminderStore
from el_ai.telegram.wordle import WordleStore

MAX_EXPORT_BYTES = 256 * 1024


class PersonalExportError(RuntimeError):
    """Raised when a personal export cannot be safely assembled."""


def build_personal_export(
    telegram_user_id: int,
    *,
    bookmarks: BookmarkStore,
    habits: HabitStore,
    reminders: ReminderStore,
    pomodoro: PomodoroStore,
    gamification: GamificationStore,
    wordle: WordleStore,
    now: int | None = None,
) -> str:
    """Return only the requesting user's local records; do not export private platform IDs."""
    if isinstance(telegram_user_id, bool) or not isinstance(telegram_user_id, int) or telegram_user_id <= 0:
        raise ValueError("Telegram user ID is invalid")
    timestamp = int(datetime.now(timezone.utc).timestamp()) if now is None else now
    if isinstance(timestamp, bool) or not isinstance(timestamp, int) or timestamp <= 0:
        raise ValueError("Export timestamp is invalid")

    try:
        bookmark_rows = bookmarks.list_for_user(telegram_user_id)
        habit_rows = habits.list_for_user(telegram_user_id, now=timestamp)
        timezone_name = habits.timezone_for_user(telegram_user_id)
        reminder_rows = reminders.list_for_user(telegram_user_id)
        pomodoro_rows = pomodoro.list_for_user(telegram_user_id)
        gamification_profile = gamification.get(telegram_user_id)
        wordle_rows = wordle.list_for_user(telegram_user_id)
    except (OSError, ValueError, RuntimeError) as exc:
        raise PersonalExportError("Personal data could not be safely read") from exc

    payload = {
        "schema": "mr-siavash-el-ai.personal-export.v1",
        "scope": {
            "included": ["bookmarks", "habits", "reminders", "pomodoro", "gamification", "wordle"],
            "excluded": ["Hub private memory", "Hub tasks", "conversation history", "local preferences and consent profile", "external accounts"],
        },
        "exported_at": datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat(),
        "data": {
            "bookmarks": [
                {
                    "id": item.bookmark_id,
                    "url": item.url,
                    "title": item.title,
                    "tags": list(item.tags),
                    "created_at": item.created_at,
                }
                for item in bookmark_rows
            ],
            "habits": {
                "timezone": timezone_name,
                "items": [
                    {
                        "id": item.habit_id,
                        "name": item.name,
                        "created_at": item.created_at,
                        "checkins": [day.isoformat() for day in item.checkins],
                        "current_streak": streak,
                    }
                    for item, streak in habit_rows
                ],
            },
            "reminders": [
                {
                    "id": item.reminder_id,
                    "due_at": item.due_at,
                    "timezone": item.timezone_name,
                    "message": item.message,
                    "created_at": item.created_at,
                    "status": item.status,
                }
                for item in reminder_rows
            ],
            "pomodoro": [
                {
                    "id": item.session_id,
                    "duration_minutes": item.duration_minutes,
                    "started_at": item.started_at,
                    "deadline_at": item.deadline_at,
                    "status": item.status,
                    "notification_state": item.notification_state,
                }
                for item in pomodoro_rows
            ],
            "gamification": {
                "total_xp": gamification_profile.total_xp,
                "level": gamification_profile.level,
                "activity_count": gamification_profile.activity_count,
                "current_streak": gamification_profile.current_streak,
                "longest_streak": gamification_profile.longest_streak,
                "last_active_day": gamification_profile.last_active_day,
                "achievements": list(gamification_profile.achievements),
            },
            "wordle": [
                {
                    "date": item.game_date.isoformat(),
                    "guesses": list(item.guesses),
                    "status": item.status,
                    "target": item.target,
                }
                for item in wordle_rows
            ],
        },
    }
    try:
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    except (TypeError, ValueError) as exc:
        raise PersonalExportError("Personal data could not be serialized") from exc
    if len(encoded.encode("utf-8")) > MAX_EXPORT_BYTES:
        raise PersonalExportError("Personal export exceeds the size limit")
    return encoded
