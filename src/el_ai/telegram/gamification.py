"""Private, bounded gamification ledger with idempotent XP awards and anonymous rankings."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

MAX_USERS = 4096
MAX_STATE_BYTES = 2 * 1024 * 1024
MAX_RECENT_UPDATES = 512
MAX_DAILY_XP = 50
XP_PER_ACTIVITY = 10
XP_PER_LEVEL = 100
MAX_OWNER_ID = 9_223_372_036_854_775_807
MAX_TIMESTAMP = 253_402_300_799

ACHIEVEMENTS: dict[str, tuple[str, str]] = {
    "first_activity": ("شروع خوب", "اولین فعالیت ثبت‌شده"),
    "streak_3": ("پیوستگی", "سه روز فعالیت پیاپی"),
    "streak_7": ("هفتهٔ طلایی", "هفت روز فعالیت پیاپی"),
    "streak_30": ("تعهد پایدار", "سی روز فعالیت پیاپی"),
    "xp_100": ("تلاشگر", "کسب ۱۰۰ امتیاز تجربه"),
    "xp_500": ("حرفه‌ای", "کسب ۵۰۰ امتیاز تجربه"),
    "level_5": ("سطح پنج", "رسیدن به سطح پنجم"),
}
ACHIEVEMENT_KEYS = frozenset(ACHIEVEMENTS)


class GamificationError(RuntimeError):
    """Raised when gamification state is invalid or cannot be safely persisted."""


@dataclass(frozen=True, slots=True)
class UserProgress:
    telegram_user_id: int
    total_xp: int
    activity_count: int
    current_streak: int
    longest_streak: int
    last_active_day: str | None
    daily_xp_day: str | None
    daily_xp: int
    achievements: tuple[str, ...]
    recent_update_ids: tuple[int, ...]

    @property
    def level(self) -> int:
        return (self.total_xp // XP_PER_LEVEL) + 1

    @property
    def xp_to_next_level(self) -> int:
        return XP_PER_LEVEL - (self.total_xp % XP_PER_LEVEL)


@dataclass(frozen=True, slots=True)
class ActivityAward:
    progress: UserProgress
    xp_awarded: int
    duplicate: bool
    newly_unlocked: tuple[str, ...]


def _parse_optional_day(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise GamificationError("Stored gamification date is invalid")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise GamificationError("Stored gamification date is invalid") from exc
    if parsed.isoformat() != value:
        raise GamificationError("Stored gamification date is not canonical")
    return value


class GamificationStore:
    """Persist bounded progress for each account; no message text or profile data is stored."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._users: list[UserProgress] | None = None

    def load(self) -> tuple[UserProgress, ...]:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            descriptor = os.open(self._path, flags)
        except FileNotFoundError:
            self._users = []
            return ()
        except OSError as exc:
            raise GamificationError("Could not safely open gamification state") from exc

        try:
            metadata = os.fstat(descriptor)
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > MAX_STATE_BYTES:
                raise GamificationError("Gamification state is not a bounded regular file")
            with os.fdopen(descriptor, "r", encoding="utf-8") as handle:
                descriptor = -1
                raw = handle.read(MAX_STATE_BYTES + 1)
            if len(raw.encode("utf-8")) > MAX_STATE_BYTES:
                raise GamificationError("Gamification state exceeds its size limit")
            payload = json.loads(raw)
        except GamificationError:
            raise
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise GamificationError("Stored gamification state is invalid") from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)

        if (
            not isinstance(payload, dict)
            or set(payload) != {"version", "users"}
            or type(payload.get("version")) is not int
            or payload.get("version") != 1
            or not isinstance(payload.get("users"), list)
            or len(payload["users"]) > MAX_USERS
        ):
            raise GamificationError("Stored gamification state has an unsupported schema")

        users: list[UserProgress] = []
        seen_users: set[int] = set()
        required = {
            "telegram_user_id",
            "total_xp",
            "activity_count",
            "current_streak",
            "longest_streak",
            "last_active_day",
            "daily_xp_day",
            "daily_xp",
            "achievements",
            "recent_update_ids",
        }
        for item in payload["users"]:
            if not isinstance(item, dict) or set(item) != required:
                raise GamificationError("Stored gamification profile is invalid")
            user_id = item["telegram_user_id"]
            total_xp = item["total_xp"]
            activity_count = item["activity_count"]
            current_streak = item["current_streak"]
            longest_streak = item["longest_streak"]
            daily_xp = item["daily_xp"]
            raw_achievements = item["achievements"]
            raw_updates = item["recent_update_ids"]
            if (
                isinstance(user_id, bool)
                or not isinstance(user_id, int)
                or not 1 <= user_id <= MAX_OWNER_ID
                or user_id in seen_users
                or any(
                    isinstance(value, bool) or not isinstance(value, int) or value < 0
                    for value in (total_xp, activity_count, current_streak, longest_streak, daily_xp)
                )
                or activity_count > 10_000_000
                or current_streak > activity_count
                or longest_streak < current_streak
                or daily_xp > MAX_DAILY_XP
                or not isinstance(raw_achievements, list)
                or len(raw_achievements) > len(ACHIEVEMENTS)
                or any(not isinstance(key, str) or key not in ACHIEVEMENT_KEYS for key in raw_achievements)
                or len(set(raw_achievements)) != len(raw_achievements)
                or not isinstance(raw_updates, list)
                or len(raw_updates) > MAX_RECENT_UPDATES
                or any(
                    isinstance(value, bool)
                    or not isinstance(value, int)
                    or not 0 <= value <= 9_223_372_036_854_775_807
                    for value in raw_updates
                )
                or len(set(raw_updates)) != len(raw_updates)
            ):
                raise GamificationError("Stored gamification profile failed validation")

            last_day = _parse_optional_day(item["last_active_day"])
            xp_day = _parse_optional_day(item["daily_xp_day"])
            if (daily_xp == 0) != (xp_day is None):
                if daily_xp == 0 and xp_day is not None:
                    # Zero daily XP is valid after the cap was reached and the day rolled;
                    # the day marker must still be retained for idempotence.
                    pass
                elif daily_xp > 0 and xp_day is None:
                    raise GamificationError("Stored daily XP date is missing")
            if last_day is None and (current_streak or longest_streak or activity_count):
                raise GamificationError("Stored streak metadata is inconsistent")
            if current_streak and last_day is None:
                raise GamificationError("Stored active streak has no date")

            seen_users.add(user_id)
            users.append(
                UserProgress(
                    telegram_user_id=user_id,
                    total_xp=total_xp,
                    activity_count=activity_count,
                    current_streak=current_streak,
                    longest_streak=longest_streak,
                    last_active_day=last_day,
                    daily_xp_day=xp_day,
                    daily_xp=daily_xp,
                    achievements=tuple(raw_achievements),
                    recent_update_ids=tuple(raw_updates),
                )
            )

        self._users = users
        return tuple(users)

    def get(self, telegram_user_id: int) -> UserProgress:
        self._validate_user_id(telegram_user_id)
        for item in self._ensure_loaded():
            if item.telegram_user_id == telegram_user_id:
                return item
        return self._empty_progress(telegram_user_id)

    def record_activity(
        self,
        telegram_user_id: int,
        update_id: int,
        *,
        now: int | None = None,
    ) -> ActivityAward:
        self._validate_user_id(telegram_user_id)
        self._validate_update_id(update_id)
        current = int(time.time()) if now is None else now
        self._validate_timestamp(current)
        today = datetime.fromtimestamp(current, tz=timezone.utc).date()
        users = self._ensure_loaded()
        existing = next(
            (item for item in users if item.telegram_user_id == telegram_user_id),
            None,
        )
        progress = existing or self._empty_progress(telegram_user_id)
        if update_id in progress.recent_update_ids:
            return ActivityAward(progress, 0, True, ())

        daily_xp = progress.daily_xp if progress.daily_xp_day == today.isoformat() else 0
        xp_awarded = min(XP_PER_ACTIVITY, max(0, MAX_DAILY_XP - daily_xp))
        total_xp = progress.total_xp + xp_awarded

        if progress.last_active_day == today.isoformat():
            current_streak = progress.current_streak
        elif progress.last_active_day == (today - timedelta(days=1)).isoformat():
            current_streak = progress.current_streak + 1
        else:
            current_streak = 1
        longest_streak = max(progress.longest_streak, current_streak)

        unlocked = set(progress.achievements)
        candidates = {
            "first_activity": progress.activity_count == 0,
            "streak_3": current_streak >= 3,
            "streak_7": current_streak >= 7,
            "streak_30": current_streak >= 30,
            "xp_100": total_xp >= 100,
            "xp_500": total_xp >= 500,
            "level_5": (total_xp // XP_PER_LEVEL) + 1 >= 5,
        }
        newly_unlocked = tuple(
            key for key, eligible in candidates.items()
            if eligible and key not in unlocked
        )
        unlocked.update(newly_unlocked)

        update_ids = (*progress.recent_update_ids, update_id)[-MAX_RECENT_UPDATES:]
        updated = UserProgress(
            telegram_user_id=telegram_user_id,
            total_xp=total_xp,
            activity_count=progress.activity_count + 1,
            current_streak=current_streak,
            longest_streak=longest_streak,
            last_active_day=today.isoformat(),
            daily_xp_day=today.isoformat(),
            daily_xp=daily_xp + xp_awarded,
            achievements=tuple(sorted(unlocked)),
            recent_update_ids=tuple(update_ids),
        )
        if existing is None and len(users) >= MAX_USERS:
            raise GamificationError("Gamification user limit has been reached")
        replacement = [
            updated if item.telegram_user_id == telegram_user_id else item
            for item in users
        ]
        if existing is None:
            replacement.append(updated)
        self._replace(replacement)
        return ActivityAward(updated, xp_awarded, False, newly_unlocked)

    def leaderboard(self, *, limit: int = 10) -> tuple[tuple[str, UserProgress], ...]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 25:
            raise ValueError("Leaderboard limit must be between 1 and 25")
        ranked = sorted(
            self._ensure_loaded(),
            key=lambda item: (
                -item.total_xp,
                -item.longest_streak,
                -item.current_streak,
                item.telegram_user_id,
            ),
        )[:limit]
        result = []
        for item in ranked:
            digest = hashlib.sha256(
                f"MR_SIAVASH_GAMIFICATION:{item.telegram_user_id}".encode("ascii")
            ).hexdigest()[:6].upper()
            result.append((f"Player-{digest}", item))
        return tuple(result)

    def _ensure_loaded(self) -> list[UserProgress]:
        if self._users is None:
            self.load()
        return self._users if self._users is not None else []

    def _replace(self, users: list[UserProgress]) -> None:
        previous = self._users
        self._users = users
        try:
            self._save()
        except GamificationError:
            self._users = previous
            raise

    def _save(self) -> None:
        temporary_path: str | None = None
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            payload = {
                "version": 1,
                "users": [
                    {
                        "telegram_user_id": item.telegram_user_id,
                        "total_xp": item.total_xp,
                        "activity_count": item.activity_count,
                        "current_streak": item.current_streak,
                        "longest_streak": item.longest_streak,
                        "last_active_day": item.last_active_day,
                        "daily_xp_day": item.daily_xp_day,
                        "daily_xp": item.daily_xp,
                        "achievements": list(item.achievements),
                        "recent_update_ids": list(item.recent_update_ids),
                    }
                    for item in self._ensure_loaded()
                ],
            }
            raw = json.dumps(
                payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ) + "\n"
            if len(raw.encode("utf-8")) > MAX_STATE_BYTES:
                raise GamificationError("Gamification state exceeds its size limit")
            descriptor, temporary_path = tempfile.mkstemp(
                prefix=f".{self._path.name}.",
                suffix=".tmp",
                dir=self._path.parent,
            )
            if hasattr(os, "fchmod"):
                os.fchmod(descriptor, 0o600)
            else:
                os.chmod(temporary_path, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_path, self._path)
            temporary_path = None
            if hasattr(os, "O_DIRECTORY"):
                directory_fd = os.open(self._path.parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
        except GamificationError:
            raise
        except (OSError, UnicodeError) as exc:
            raise GamificationError("Could not persist gamification state") from exc
        finally:
            if temporary_path is not None:
                try:
                    os.unlink(temporary_path)
                except FileNotFoundError:
                    pass

    @staticmethod
    def _empty_progress(telegram_user_id: int) -> UserProgress:
        return UserProgress(
            telegram_user_id=telegram_user_id,
            total_xp=0,
            activity_count=0,
            current_streak=0,
            longest_streak=0,
            last_active_day=None,
            daily_xp_day=None,
            daily_xp=0,
            achievements=(),
            recent_update_ids=(),
        )

    @staticmethod
    def _validate_user_id(value: int) -> None:
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or not 1 <= value <= MAX_OWNER_ID
        ):
            raise ValueError("Telegram user ID is outside the supported range")

    @staticmethod
    def _validate_update_id(value: int) -> None:
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or not 0 <= value <= 9_223_372_036_854_775_807
        ):
            raise ValueError("Telegram update ID is outside the supported range")

    @staticmethod
    def _validate_timestamp(value: int) -> None:
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or not 1 <= value <= MAX_TIMESTAMP
        ):
            raise ValueError("Gamification timestamp is outside the supported range")


def format_profile(progress: UserProgress) -> str:
    return (
        "پروفایل بازی‌وارسازی\n"
        f"سطح: {progress.level}\n"
        f"XP: {progress.total_xp} · تا سطح بعدی: {progress.xp_to_next_level}\n"
        f"زنجیره فعلی: {progress.current_streak} روز\n"
        f"بهترین زنجیره: {progress.longest_streak} روز\n"
        f"فعالیت ثبت‌شده: {progress.activity_count}\n"
        f"XP امروز: {progress.daily_xp}/{MAX_DAILY_XP}"
    )


def format_achievements(progress: UserProgress) -> str:
    if not progress.achievements:
        return "هنوز نشان دستاوردی باز نشده است. با استفادهٔ معمول از ربات شروع کن."
    lines = ["دستاوردهای بازشده"]
    for key in progress.achievements:
        title, description = ACHIEVEMENTS[key]
        lines.append(f"🏅 {title} — {description}")
    return "\n".join(lines)


def format_leaderboard(
    rows: tuple[tuple[str, UserProgress], ...],
) -> str:
    if not rows:
        return "جدول رتبه‌بندی هنوز داده‌ای ندارد."
    lines = ["رتبه‌بندی کاربران · نام‌ها ناشناس هستند"]
    for rank, (label, progress) in enumerate(rows, start=1):
        lines.append(
            f"{rank}. {label} — سطح {progress.level} · "
            f"{progress.total_xp} XP · بهترین زنجیره {progress.longest_streak} روز"
        )
    return "\n".join(lines)


def handle_gamification_command(
    store: GamificationStore,
    telegram_user_id: int,
    text: str,
) -> str | None:
    """Read-only public profile, achievements and anonymous leaderboard commands."""
    if not isinstance(text, str):
        return None
    command = text.strip().split(maxsplit=1)[0].split("@", 1)[0].lower() if text.strip() else ""
    try:
        if command == "/profile":
            return format_profile(store.get(telegram_user_id))
        if command == "/achievements":
            return format_achievements(store.get(telegram_user_id))
        if command == "/leaderboard":
            return format_leaderboard(store.leaderboard())
    except (GamificationError, ValueError):
        return "اطلاعات بازی‌وارسازی در دسترس نیست."
    return None
