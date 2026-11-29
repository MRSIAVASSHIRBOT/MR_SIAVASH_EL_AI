"""Private daily habit tracking with per-user timezones and bounded streak history."""

from __future__ import annotations

import json
import os
import re
import stat
import tempfile
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from uuid import UUID, uuid4

MAX_USERS = 2048
MAX_HABITS_PER_USER = 30
MAX_CHECKINS_PER_HABIT = 1095
MAX_STATE_BYTES = 2 * 1024 * 1024
MAX_OWNER_ID = 9_223_372_036_854_775_807
MAX_HABIT_NAME_LENGTH = 80
MAX_TIMEZONE_LENGTH = 128
_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class HabitError(RuntimeError):
    """Raised when stored habit state is invalid or cannot be safely persisted."""


@dataclass(frozen=True, slots=True)
class Habit:
    habit_id: str
    name: str
    created_at: int
    checkins: tuple[date, ...]

    def total_checkins(self) -> int:
        return len(self.checkins)

    def longest_streak(self) -> int:
        return _longest_streak(self.checkins)

    def current_streak(self, today: date) -> int:
        return _current_streak(self.checkins, today)


@dataclass(frozen=True, slots=True)
class _UserState:
    telegram_user_id: int
    timezone_name: str
    habits: tuple[Habit, ...]


def _longest_streak(days: tuple[date, ...]) -> int:
    longest = 0
    current = 0
    previous: date | None = None
    for day in days:
        if previous is not None and day == previous + timedelta(days=1):
            current += 1
        else:
            current = 1
        longest = max(longest, current)
        previous = day
    return longest


def _current_streak(days: tuple[date, ...], today: date) -> int:
    if not days:
        return 0
    last_day = days[-1]
    if last_day not in {today, today - timedelta(days=1)}:
        return 0
    count = 0
    expected = last_day
    for day in reversed(days):
        if day != expected:
            break
        count += 1
        expected -= timedelta(days=1)
    return count


class HabitStore:
    """Persist per-owner habits, check-ins and IANA timezone preferences."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._users: list[_UserState] | None = None

    def load(self) -> tuple[_UserState, ...]:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            descriptor = os.open(self._path, flags)
        except FileNotFoundError:
            self._users = []
            return ()
        except OSError as exc:
            raise HabitError("Could not safely open habit state") from exc

        try:
            metadata = os.fstat(descriptor)
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_size > MAX_STATE_BYTES
            ):
                raise HabitError("Habit state is not a bounded regular file")
            with os.fdopen(descriptor, "r", encoding="utf-8") as handle:
                descriptor = -1
                raw = handle.read(MAX_STATE_BYTES + 1)
            if len(raw.encode("utf-8")) > MAX_STATE_BYTES:
                raise HabitError("Habit state exceeds its size limit")
            payload = json.loads(raw)
        except HabitError:
            raise
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise HabitError("Stored habit state is invalid") from exc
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
            raise HabitError("Stored habit state has an unsupported schema")

        users: list[_UserState] = []
        seen_users: set[int] = set()
        seen_habit_ids: set[str] = set()
        required_user = {"telegram_user_id", "timezone", "habits"}
        required_habit = {"habit_id", "name", "created_at", "checkins"}
        for user_item in payload["users"]:
            if not isinstance(user_item, dict) or set(user_item) != required_user:
                raise HabitError("Stored habit owner entry is invalid")
            user_id = user_item["telegram_user_id"]
            timezone_name = user_item["timezone"]
            raw_habits = user_item["habits"]
            if (
                isinstance(user_id, bool)
                or not isinstance(user_id, int)
                or not 1 <= user_id <= MAX_OWNER_ID
                or user_id in seen_users
                or not isinstance(raw_habits, list)
                or len(raw_habits) > MAX_HABITS_PER_USER
            ):
                raise HabitError("Stored habit owner fields failed validation")
            try:
                self._validate_timezone(timezone_name)
            except ValueError as exc:
                raise HabitError("Stored habit timezone is invalid") from exc
            seen_users.add(user_id)
            habits: list[Habit] = []
            seen_names: set[str] = set()
            for habit_item in raw_habits:
                if not isinstance(habit_item, dict) or set(habit_item) != required_habit:
                    raise HabitError("Stored habit entry is invalid")
                try:
                    habit_id = str(UUID(habit_item["habit_id"]))
                except (ValueError, TypeError, AttributeError) as exc:
                    raise HabitError("Stored habit ID is invalid") from exc
                name = habit_item["name"]
                created_at = habit_item["created_at"]
                raw_checkins = habit_item["checkins"]
                if (
                    habit_id != habit_item["habit_id"]
                    or habit_id in seen_habit_ids
                    or isinstance(created_at, bool)
                    or not isinstance(created_at, int)
                    or not 1 <= created_at <= 253_402_300_799
                    or not isinstance(raw_checkins, list)
                    or len(raw_checkins) > MAX_CHECKINS_PER_HABIT
                ):
                    raise HabitError("Stored habit fields failed validation")
                try:
                    canonical_name = self._validate_name(name)
                    checkins = self._parse_checkins(raw_checkins)
                except ValueError as exc:
                    raise HabitError("Stored habit content failed validation") from exc
                name_key = canonical_name.casefold()
                if name_key in seen_names:
                    raise HabitError("Stored habit names are duplicated")
                seen_names.add(name_key)
                seen_habit_ids.add(habit_id)
                habits.append(
                    Habit(
                        habit_id=habit_id,
                        name=canonical_name,
                        created_at=created_at,
                        checkins=checkins,
                    )
                )
            users.append(
                _UserState(
                    telegram_user_id=user_id,
                    timezone_name=timezone_name,
                    habits=tuple(habits),
                )
            )
        self._users = users
        return tuple(users)

    def add(
        self,
        telegram_user_id: int,
        name: str,
        *,
        now: int | None = None,
    ) -> tuple[Habit, bool]:
        self._validate_owner_id(telegram_user_id)
        canonical_name = self._validate_name(name)
        timestamp = int(time.time()) if now is None else now
        self._validate_timestamp(timestamp)
        users = self._ensure_loaded()
        user = self._get_or_create_user(users, telegram_user_id)
        name_key = canonical_name.casefold()
        for habit in user.habits:
            if habit.name.casefold() == name_key:
                return habit, False
        if len(user.habits) >= MAX_HABITS_PER_USER:
            raise HabitError("The per-user habit limit has been reached")
        habit = Habit(
            habit_id=str(uuid4()),
            name=canonical_name,
            created_at=timestamp,
            checkins=(),
        )
        replacement = _UserState(
            telegram_user_id=user.telegram_user_id,
            timezone_name=user.timezone_name,
            habits=user.habits + (habit,),
        )
        self._replace(self._replace_user(users, replacement))
        return habit, True

    def check_in(
        self,
        telegram_user_id: int,
        name: str,
        *,
        now: int | None = None,
    ) -> tuple[Habit, bool, date]:
        self._validate_owner_id(telegram_user_id)
        name_key = self._validate_name(name).casefold()
        timestamp = int(time.time()) if now is None else now
        self._validate_timestamp(timestamp)
        users = self._ensure_loaded()
        user = self._find_user(users, telegram_user_id)
        if user is None:
            raise ValueError("Habit was not found")
        today = datetime.fromtimestamp(
            timestamp, tz=ZoneInfo(user.timezone_name)
        ).date()
        updated_habits: list[Habit] = []
        result: Habit | None = None
        added = False
        for habit in user.habits:
            if habit.name.casefold() != name_key:
                updated_habits.append(habit)
                continue
            result = habit
            if today not in habit.checkins:
                checkins = tuple(sorted((*habit.checkins, today)))
                if len(checkins) > MAX_CHECKINS_PER_HABIT:
                    checkins = checkins[-MAX_CHECKINS_PER_HABIT:]
                result = Habit(
                    habit_id=habit.habit_id,
                    name=habit.name,
                    created_at=habit.created_at,
                    checkins=checkins,
                )
                added = True
            updated_habits.append(result)
        if result is None:
            raise ValueError("Habit was not found")
        if added:
            replacement = _UserState(
                telegram_user_id=user.telegram_user_id,
                timezone_name=user.timezone_name,
                habits=tuple(updated_habits),
            )
            self._replace(self._replace_user(users, replacement))
        return result, added, today

    def list_for_user(
        self,
        telegram_user_id: int,
        *,
        now: int | None = None,
    ) -> tuple[tuple[Habit, int], ...]:
        self._validate_owner_id(telegram_user_id)
        timestamp = int(time.time()) if now is None else now
        self._validate_timestamp(timestamp)
        user = self._find_user(self._ensure_loaded(), telegram_user_id)
        if user is None:
            return ()
        today = datetime.fromtimestamp(
            timestamp, tz=ZoneInfo(user.timezone_name)
        ).date()
        return tuple(
            (habit, habit.current_streak(today))
            for habit in sorted(user.habits, key=lambda item: item.name.casefold())
        )

    def stats(
        self,
        telegram_user_id: int,
        name: str,
        *,
        now: int | None = None,
    ) -> tuple[Habit, int, int, date | None, date]:
        self._validate_owner_id(telegram_user_id)
        name_key = self._validate_name(name).casefold()
        timestamp = int(time.time()) if now is None else now
        self._validate_timestamp(timestamp)
        user = self._find_user(self._ensure_loaded(), telegram_user_id)
        if user is None:
            raise ValueError("Habit was not found")
        today = datetime.fromtimestamp(
            timestamp, tz=ZoneInfo(user.timezone_name)
        ).date()
        for habit in user.habits:
            if habit.name.casefold() == name_key:
                last_checkin = habit.checkins[-1] if habit.checkins else None
                return (
                    habit,
                    habit.current_streak(today),
                    habit.longest_streak(),
                    last_checkin,
                    today,
                )
        raise ValueError("Habit was not found")

    def delete(self, telegram_user_id: int, name: str) -> bool:
        self._validate_owner_id(telegram_user_id)
        name_key = self._validate_name(name).casefold()
        users = self._ensure_loaded()
        user = self._find_user(users, telegram_user_id)
        if user is None:
            return False
        updated_habits = tuple(
            habit for habit in user.habits if habit.name.casefold() != name_key
        )
        if len(updated_habits) == len(user.habits):
            return False
        replacement = _UserState(
            telegram_user_id=user.telegram_user_id,
            timezone_name=user.timezone_name,
            habits=updated_habits,
        )
        self._replace(self._replace_user(users, replacement))
        return True

    def set_timezone(self, telegram_user_id: int, timezone_name: str) -> bool:
        self._validate_owner_id(telegram_user_id)
        self._validate_timezone(timezone_name)
        users = self._ensure_loaded()
        user = self._get_or_create_user(users, telegram_user_id)
        if user.timezone_name == timezone_name:
            return False
        replacement = _UserState(
            telegram_user_id=user.telegram_user_id,
            timezone_name=timezone_name,
            habits=user.habits,
        )
        self._replace(self._replace_user(users, replacement))
        return True

    def timezone_for_user(self, telegram_user_id: int) -> str:
        self._validate_owner_id(telegram_user_id)
        user = self._find_user(self._ensure_loaded(), telegram_user_id)
        return user.timezone_name if user is not None else "UTC"

    def _ensure_loaded(self) -> list[_UserState]:
        if self._users is None:
            self.load()
        return self._users if self._users is not None else []

    @staticmethod
    def _find_user(users: list[_UserState], telegram_user_id: int) -> _UserState | None:
        return next(
            (user for user in users if user.telegram_user_id == telegram_user_id),
            None,
        )

    @classmethod
    def _get_or_create_user(
        cls,
        users: list[_UserState],
        telegram_user_id: int,
    ) -> _UserState:
        existing = cls._find_user(users, telegram_user_id)
        if existing is not None:
            return existing
        if len(users) >= MAX_USERS:
            raise HabitError("The habit user limit has been reached")
        return _UserState(telegram_user_id, "UTC", ())

    @staticmethod
    def _replace_user(
        users: list[_UserState],
        replacement: _UserState,
    ) -> list[_UserState]:
        updated = [
            user for user in users
            if user.telegram_user_id != replacement.telegram_user_id
        ]
        updated.append(replacement)
        return updated

    def _replace(self, users: list[_UserState]) -> None:
        previous = self._users
        self._users = users
        try:
            self._save()
        except HabitError:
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
                        "telegram_user_id": user.telegram_user_id,
                        "timezone": user.timezone_name,
                        "habits": [
                            {
                                "habit_id": habit.habit_id,
                                "name": habit.name,
                                "created_at": habit.created_at,
                                "checkins": [day.isoformat() for day in habit.checkins],
                            }
                            for habit in user.habits
                        ],
                    }
                    for user in self._ensure_loaded()
                ],
            }
            raw = json.dumps(
                payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ) + "\n"
            if len(raw.encode("utf-8")) > MAX_STATE_BYTES:
                raise HabitError("Habit state exceeds its size limit")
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
        except HabitError:
            raise
        except (OSError, UnicodeError) as exc:
            raise HabitError("Could not persist habit state") from exc
        finally:
            if temporary_path is not None:
                try:
                    os.unlink(temporary_path)
                except FileNotFoundError:
                    pass

    @staticmethod
    def _validate_owner_id(value: int) -> None:
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or not 1 <= value <= MAX_OWNER_ID
        ):
            raise ValueError("Telegram user ID is outside the supported range")

    @staticmethod
    def _validate_timestamp(value: int) -> None:
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or not 1 <= value <= 253_402_300_799
        ):
            raise ValueError("Habit timestamp is outside the supported date range")

    @staticmethod
    def _validate_timezone(value: str) -> None:
        if (
            not isinstance(value, str)
            or not 1 <= len(value) <= MAX_TIMEZONE_LENGTH
            or value != value.strip()
            or any(ord(character) < 0x20 or ord(character) == 0x7F for character in value)
        ):
            raise ValueError("IANA timezone name is invalid")
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("IANA timezone name is unknown") from exc

    @staticmethod
    def _validate_name(value: str) -> str:
        if (
            not isinstance(value, str)
            or not 1 <= len(value) <= MAX_HABIT_NAME_LENGTH
            or value != value.strip()
            or any(ord(character) < 0x20 or ord(character) == 0x7F for character in value)
        ):
            raise ValueError("Habit name must contain 1 to 80 printable characters")
        return value

    @staticmethod
    def _parse_checkins(values: list[str]) -> tuple[date, ...]:
        parsed: list[date] = []
        for value in values:
            if not isinstance(value, str) or not _DATE_PATTERN.fullmatch(value):
                raise ValueError("Habit check-in date is invalid")
            day = date.fromisoformat(value)
            if day.isoformat() != value:
                raise ValueError("Habit check-in date is not canonical")
            parsed.append(day)
        if parsed != sorted(set(parsed)):
            raise ValueError("Habit check-in dates must be unique and sorted")
        return tuple(parsed)


def handle_habit_command(
    store: HabitStore,
    telegram_user_id: int,
    text: str,
    *,
    now: int | None = None,
) -> str:
    """Handle owner-only daily habit commands without external side effects."""
    if not isinstance(text, str):
        return "متن فرمان عادت معتبر نیست."
    parts = text.strip().split(maxsplit=2)
    if not parts or parts[0].split("@", 1)[0].lower() != "/habit":
        return "فرمان عادت معتبر نیست."
    action = parts[1].lower() if len(parts) > 1 else "help"
    argument = parts[2].strip() if len(parts) > 2 else ""

    if action == "help":
        return (
            "پیگیری عادت‌های شخصی\n"
            "/habit add NAME — افزودن عادت\n"
            "/habit check NAME — ثبت انجام امروز\n"
            "/habit list — فهرست و زنجیرهٔ فعلی\n"
            "/habit stats NAME — آمار و طولانی‌ترین زنجیره\n"
            "/habit delete NAME — حذف عادت\n"
            "/habit timezone IANA — تنظیم منطقهٔ زمانی، مانند Asia/Baku"
        )
    if action == "add":
        if not argument:
            return "روش استفاده: /habit add نام عادت"
        try:
            habit, created = store.add(telegram_user_id, argument, now=now)
        except ValueError:
            return "نام عادت باید بین ۱ تا ۸۰ نویسهٔ قابل‌چاپ باشد."
        except HabitError:
            return "عادت ذخیره نشد؛ ممکن است تعداد عادت‌ها یا ظرفیت ذخیره‌سازی تکمیل شده باشد."
        return (
            f"عادت «{habit.name}» اضافه شد."
            if created
            else f"عادت «{habit.name}» از قبل ثبت شده است."
        )
    if action == "check":
        if not argument:
            return "روش استفاده: /habit check نام عادت"
        try:
            habit, added, today = store.check_in(
                telegram_user_id, argument, now=now
            )
        except ValueError:
            return "عادت پیدا نشد یا نام آن معتبر نیست؛ ابتدا /habit list را ببین."
        except HabitError:
            return "ثبت امروز ذخیره نشد؛ وضعیت تغییری نکرد."
        if not added:
            return f"عادت «{habit.name}» امروز قبلاً ثبت شده است. ({today.isoformat()})"
        return f"ثبت شد: «{habit.name}» در {today.isoformat()} ✅"
    if action == "list":
        if argument:
            return "روش استفاده: /habit list"
        try:
            items = store.list_for_user(telegram_user_id, now=now)
            timezone_name = store.timezone_for_user(telegram_user_id)
        except (HabitError, ValueError):
            return "فهرست عادت‌ها در دسترس نیست."
        if not items:
            return "هنوز عادتی ثبت نشده است. با /habit add شروع کن."
        lines = [f"عادت‌ها · منطقه زمانی: {timezone_name}"]
        for habit, streak in items:
            lines.append(
                f"• {habit.name} — زنجیره فعلی: {streak} روز "
                f"— ثبت کل: {habit.total_checkins()}"
            )
        return "\n".join(lines)
    if action == "stats":
        if not argument:
            return "روش استفاده: /habit stats نام عادت"
        try:
            habit, current, longest, last_day, today = store.stats(
                telegram_user_id, argument, now=now
            )
        except ValueError:
            return "عادت پیدا نشد یا نام آن معتبر نیست."
        except HabitError:
            return "آمار عادت در دسترس نیست."
        last_label = last_day.isoformat() if last_day else "هنوز ثبت نشده"
        return (
            f"آمار عادت: {habit.name}\n"
            f"ثبت امروز: {today.isoformat()}\n"
            f"زنجیره فعلی: {current} روز\n"
            f"طولانی‌ترین زنجیره: {longest} روز\n"
            f"مجموع روزهای ثبت‌شده: {habit.total_checkins()}\n"
            f"آخرین ثبت: {last_label}"
        )
    if action == "delete":
        if not argument:
            return "روش استفاده: /habit delete نام عادت"
        try:
            removed = store.delete(telegram_user_id, argument)
        except ValueError:
            return "نام عادت معتبر نیست."
        except HabitError:
            return "حذف عادت ذخیره نشد؛ وضعیت تغییری نکرد."
        return "عادت حذف شد." if removed else "عادت پیدا نشد."
    if action == "timezone":
        if not argument:
            return "روش استفاده: /habit timezone Asia/Baku"
        try:
            changed = store.set_timezone(telegram_user_id, argument)
        except ValueError:
            return "نام منطقهٔ زمانی IANA معتبر نیست؛ مانند Asia/Baku یا UTC."
        except HabitError:
            return "منطقهٔ زمانی ذخیره نشد."
        return (
            f"منطقهٔ زمانی روی {argument} تنظیم شد."
            if changed
            else f"منطقهٔ زمانی از قبل {argument} است."
        )
    return "عملیات نامعتبر است؛ از add، check، list، stats، delete یا timezone استفاده کن."
