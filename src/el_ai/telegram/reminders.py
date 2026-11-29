"""Private timezone-aware reminders and a deliberately bounded natural-language parser."""

from __future__ import annotations

import json
import os
import re
import stat
import tempfile
import time
from dataclasses import dataclass
from datetime import date, datetime, time as datetime_time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from uuid import UUID, uuid4

MAX_REMINDERS = 4096
MAX_ACTIVE_PER_USER = 100
MAX_STATE_BYTES = 2 * 1024 * 1024
MAX_OWNER_ID = 9_223_372_036_854_775_807
MAX_MESSAGE_LENGTH = 1000
MAX_HORIZON_SECONDS = 365 * 24 * 60 * 60
MAX_TIMESTAMP = 253_402_300_799
NOTIFICATION_STATES = frozenset({"scheduled", "sent", "cancelled", "quarantined"})
_PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_RELATIVE_EN = re.compile(
    r"^in\s+(\d{1,6})\s+(minutes?|mins?|hours?|hrs?|days?)$",
    re.IGNORECASE,
)
_RELATIVE_FA = re.compile(
    r"^(\d{1,6})\s*(دقیقه|ساعت|روز)\s*(?:بعد|دیگر|دیگه)$"
)
_DAY_TIME = re.compile(
    r"^(today|tomorrow|امروز|فردا)\s+(?:(?:at|ساعت)\s+)?(\d{1,2}):(\d{2})$",
    re.IGNORECASE,
)
_ISO_TIME = re.compile(r"^(\d{4}-\d{2}-\d{2})[ T](\d{1,2}):(\d{2})$")
_PREFIXES = ("یادم بنداز", "یادآوری کن", "remind me")


class ReminderError(RuntimeError):
    """Raised when reminder state is invalid or cannot be safely persisted."""


@dataclass(frozen=True, slots=True)
class Reminder:
    reminder_id: str
    telegram_user_id: int
    due_at: int
    timezone_name: str
    message: str
    created_at: int
    notification_update_id: int
    status: str = "scheduled"


def parse_natural_reminder_time(
    value: str,
    timezone_name: str,
    *,
    now: int | None = None,
) -> int:
    """Parse a small, explicit English/Persian grammar into a future UTC timestamp."""
    if (
        not isinstance(value, str)
        or not 1 <= len(value.strip()) <= 160
        or any(ord(character) < 0x20 and character not in "\t" for character in value)
    ):
        raise ValueError("Reminder time expression is invalid")
    try:
        zone = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, TypeError, ValueError) as exc:
        raise ValueError("Reminder timezone is invalid") from exc

    current = int(time.time()) if now is None else now
    if isinstance(current, bool) or not isinstance(current, int) or not 1 <= current <= MAX_TIMESTAMP:
        raise ValueError("Reminder base timestamp is invalid")

    expression = value.translate(_PERSIAN_DIGITS).strip()
    lowered = expression.casefold()
    for prefix in _PREFIXES:
        if lowered.startswith(prefix):
            expression = expression[len(prefix):].strip()
            lowered = expression.casefold()
            break

    relative = _RELATIVE_EN.fullmatch(lowered)
    if relative is not None:
        amount = int(relative.group(1))
        unit = relative.group(2).casefold()
        multiplier = 60 if unit.startswith(("minute", "min")) else (
            3600 if unit.startswith(("hour", "hr")) else 86400
        )
        return _validate_future_timestamp(current + amount * multiplier, current)

    relative_fa = _RELATIVE_FA.fullmatch(expression)
    if relative_fa is not None:
        amount = int(relative_fa.group(1))
        unit = relative_fa.group(2)
        multiplier = {"دقیقه": 60, "ساعت": 3600, "روز": 86400}[unit]
        return _validate_future_timestamp(current + amount * multiplier, current)

    day_match = _DAY_TIME.fullmatch(expression)
    if day_match is not None:
        day_label = day_match.group(1).casefold()
        local_now = datetime.fromtimestamp(current, tz=timezone.utc).astimezone(zone)
        offset_days = 0 if day_label in {"today", "امروز"} else 1
        target_day = local_now.date() + timedelta(days=offset_days)
        hour = int(day_match.group(2))
        minute = int(day_match.group(3))
        return _local_datetime_to_timestamp(target_day, hour, minute, zone, current)

    iso_match = _ISO_TIME.fullmatch(expression)
    if iso_match is not None:
        try:
            target_day = date.fromisoformat(iso_match.group(1))
        except ValueError as exc:
            raise ValueError("Reminder calendar date is invalid") from exc
        hour = int(iso_match.group(2))
        minute = int(iso_match.group(3))
        return _local_datetime_to_timestamp(target_day, hour, minute, zone, current)

    raise ValueError(
        "Unsupported reminder time. Use 'in 15 minutes', '۱۵ دقیقه دیگه', "
        "'tomorrow 15:30', 'فردا ساعت ۱۵:۳۰', or '2026-12-01 15:30'."
    )


def _validate_future_timestamp(timestamp: int, current: int) -> int:
    if (
        timestamp <= current
        or timestamp - current > MAX_HORIZON_SECONDS
        or timestamp > MAX_TIMESTAMP
    ):
        raise ValueError("Reminder must be scheduled within the next 365 days")
    return timestamp


def _local_datetime_to_timestamp(
    target_day: date,
    hour: int,
    minute: int,
    zone: ZoneInfo,
    current: int,
) -> int:
    if not 0 <= hour <= 23 or not 0 <= minute <= 59:
        raise ValueError("Reminder local time is invalid")
    local_naive = datetime.combine(target_day, datetime_time(hour, minute))
    first = local_naive.replace(tzinfo=zone, fold=0)
    second = local_naive.replace(tzinfo=zone, fold=1)
    first_round_trip = first.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None)
    second_round_trip = second.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None)
    if first_round_trip != local_naive or second_round_trip != local_naive:
        raise ValueError("That local time does not exist because of a timezone clock change")
    if first.utcoffset() != second.utcoffset():
        raise ValueError("That local time is ambiguous because clocks change; choose another time")
    return _validate_future_timestamp(int(first.timestamp()), current)


class ReminderStore:
    """Persist private reminders in a bounded file with safe atomic replacement."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._reminders: list[Reminder] | None = None

    def load(self) -> tuple[Reminder, ...]:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            descriptor = os.open(self._path, flags)
        except FileNotFoundError:
            self._reminders = []
            return ()
        except OSError as exc:
            raise ReminderError("Could not safely open reminder state") from exc

        try:
            metadata = os.fstat(descriptor)
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_size > MAX_STATE_BYTES
            ):
                raise ReminderError("Reminder state is not a bounded regular file")
            with os.fdopen(descriptor, "r", encoding="utf-8") as handle:
                descriptor = -1
                raw = handle.read(MAX_STATE_BYTES + 1)
            if len(raw.encode("utf-8")) > MAX_STATE_BYTES:
                raise ReminderError("Reminder state exceeds its size limit")
            payload = json.loads(raw)
        except ReminderError:
            raise
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ReminderError("Stored reminder state is invalid") from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)

        if (
            not isinstance(payload, dict)
            or set(payload) != {"version", "reminders"}
            or type(payload.get("version")) is not int
            or payload.get("version") != 1
            or not isinstance(payload.get("reminders"), list)
            or len(payload["reminders"]) > MAX_REMINDERS
        ):
            raise ReminderError("Stored reminder state has an unsupported schema")

        reminders: list[Reminder] = []
        seen_ids: set[str] = set()
        seen_updates: set[int] = set()
        active_by_owner: dict[int, int] = {}
        required = {
            "reminder_id",
            "telegram_user_id",
            "due_at",
            "timezone_name",
            "message",
            "created_at",
            "notification_update_id",
            "status",
        }
        for item in payload["reminders"]:
            if not isinstance(item, dict) or set(item) != required:
                raise ReminderError("Stored reminder entry is invalid")
            try:
                reminder_id = str(UUID(item["reminder_id"]))
            except (ValueError, TypeError, AttributeError) as exc:
                raise ReminderError("Stored reminder ID is invalid") from exc
            user_id = item["telegram_user_id"]
            due_at = item["due_at"]
            timezone_name = item["timezone_name"]
            message = item["message"]
            created_at = item["created_at"]
            notification_id = item["notification_update_id"]
            status = item["status"]
            if (
                reminder_id != item["reminder_id"]
                or reminder_id in seen_ids
                or isinstance(user_id, bool)
                or not isinstance(user_id, int)
                or not 1 <= user_id <= MAX_OWNER_ID
                or isinstance(due_at, bool)
                or not isinstance(due_at, int)
                or not 1 <= due_at <= MAX_TIMESTAMP
                or isinstance(created_at, bool)
                or not isinstance(created_at, int)
                or not 1 <= created_at <= MAX_TIMESTAMP
                or due_at <= created_at
                or due_at - created_at > MAX_HORIZON_SECONDS
                or isinstance(notification_id, bool)
                or not isinstance(notification_id, int)
                or not 1 <= notification_id <= 9_223_372_036_854_775_807
                or notification_id in seen_updates
                or not isinstance(status, str)
                or status not in NOTIFICATION_STATES
            ):
                raise ReminderError("Stored reminder fields failed validation")
            try:
                self._validate_timezone(timezone_name)
                canonical_message = self._validate_message(message)
            except ValueError as exc:
                raise ReminderError("Stored reminder content failed validation") from exc
            if canonical_message != message:
                raise ReminderError("Stored reminder message is not canonical")
            if status == "scheduled":
                active_by_owner[user_id] = active_by_owner.get(user_id, 0) + 1
                if active_by_owner[user_id] > MAX_ACTIVE_PER_USER:
                    raise ReminderError("Stored owner reminder limit has been exceeded")
            seen_ids.add(reminder_id)
            seen_updates.add(notification_id)
            reminders.append(
                Reminder(
                    reminder_id=reminder_id,
                    telegram_user_id=user_id,
                    due_at=due_at,
                    timezone_name=timezone_name,
                    message=message,
                    created_at=created_at,
                    notification_update_id=notification_id,
                    status=status,
                )
            )
        self._reminders = reminders
        return tuple(reminders)

    def add(
        self,
        telegram_user_id: int,
        due_at: int,
        timezone_name: str,
        message: str,
        *,
        now: int | None = None,
    ) -> Reminder:
        self._validate_owner_id(telegram_user_id)
        current = int(time.time()) if now is None else now
        self._validate_timestamp(current)
        self._validate_timestamp(due_at)
        self._validate_timezone(timezone_name)
        canonical_message = self._validate_message(message)
        _validate_future_timestamp(due_at, current)
        reminders = self._ensure_loaded()
        owner_active = sum(
            item.telegram_user_id == telegram_user_id and item.status == "scheduled"
            for item in reminders
        )
        if owner_active >= MAX_ACTIVE_PER_USER:
            raise ReminderError("The per-owner reminder limit has been reached")

        cutoff = current - 30 * 24 * 60 * 60
        reminders = [
            item for item in reminders
            if not (
                item.status in {"sent", "cancelled", "quarantined"}
                and item.created_at < cutoff
            )
        ]
        if len(reminders) >= MAX_REMINDERS:
            raise ReminderError("Reminder storage is full")

        used_updates = {item.notification_update_id for item in reminders}
        reminder_id = ""
        notification_id = 0
        for _ in range(16):
            generated = uuid4()
            candidate = (1 << 62) | (generated.int & ((1 << 62) - 1))
            if candidate not in used_updates:
                reminder_id = str(generated)
                notification_id = candidate
                break
        if not notification_id:
            raise ReminderError("Could not allocate a unique reminder notification ID")
        reminder = Reminder(
            reminder_id=reminder_id,
            telegram_user_id=telegram_user_id,
            due_at=due_at,
            timezone_name=timezone_name,
            message=canonical_message,
            created_at=current,
            notification_update_id=notification_id,
        )
        self._replace(reminders + [reminder])
        return reminder

    def due(self, now: int, *, limit: int = 20) -> tuple[Reminder, ...]:
        self._validate_timestamp(now)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("Reminder batch limit is invalid")
        return tuple(
            sorted(
                (
                    item for item in self._ensure_loaded()
                    if item.status == "scheduled" and item.due_at <= now
                ),
                key=lambda item: (item.due_at, item.created_at, item.reminder_id),
            )[:limit]
        )

    def list_for_user(self, telegram_user_id: int) -> tuple[Reminder, ...]:
        self._validate_owner_id(telegram_user_id)
        return tuple(
            sorted(
                (
                    item for item in self._ensure_loaded()
                    if item.telegram_user_id == telegram_user_id
                ),
                key=lambda item: (item.due_at, item.created_at, item.reminder_id),
            )
        )

    def cancel(self, telegram_user_id: int, reminder_id: str) -> bool:
        self._validate_owner_id(telegram_user_id)
        try:
            canonical_id = str(UUID(reminder_id))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("Reminder ID must be a UUID") from exc
        if canonical_id != reminder_id:
            raise ValueError("Reminder ID must be a canonical UUID")
        reminders = self._ensure_loaded()
        updated: list[Reminder] = []
        changed = False
        for item in reminders:
            if (
                item.reminder_id == canonical_id
                and item.telegram_user_id == telegram_user_id
                and item.status == "scheduled"
            ):
                updated.append(
                    Reminder(
                        reminder_id=item.reminder_id,
                        telegram_user_id=item.telegram_user_id,
                        due_at=item.due_at,
                        timezone_name=item.timezone_name,
                        message=item.message,
                        created_at=item.created_at,
                        notification_update_id=item.notification_update_id,
                        status="cancelled",
                    )
                )
                changed = True
            else:
                updated.append(item)
        if changed:
            self._replace(updated)
        return changed

    def mark_sent(self, reminder_id: str) -> bool:
        return self._mark_status(reminder_id, "sent")

    def mark_quarantined(self, reminder_id: str) -> bool:
        return self._mark_status(reminder_id, "quarantined")

    def _mark_status(self, reminder_id: str, status: str) -> bool:
        try:
            canonical_id = str(UUID(reminder_id))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("Reminder ID must be a UUID") from exc
        if canonical_id != reminder_id or status not in {"sent", "quarantined"}:
            raise ValueError("Reminder delivery state is invalid")
        reminders = self._ensure_loaded()
        updated: list[Reminder] = []
        changed = False
        for item in reminders:
            if item.reminder_id == canonical_id:
                if item.status != "scheduled":
                    return False
                updated.append(
                    Reminder(
                        reminder_id=item.reminder_id,
                        telegram_user_id=item.telegram_user_id,
                        due_at=item.due_at,
                        timezone_name=item.timezone_name,
                        message=item.message,
                        created_at=item.created_at,
                        notification_update_id=item.notification_update_id,
                        status=status,
                    )
                )
                changed = True
            else:
                updated.append(item)
        if changed:
            self._replace(updated)
        return changed

    def _ensure_loaded(self) -> list[Reminder]:
        if self._reminders is None:
            self.load()
        return self._reminders if self._reminders is not None else []

    def _replace(self, reminders: list[Reminder]) -> None:
        previous = self._reminders
        self._reminders = reminders
        try:
            self._save()
        except ReminderError:
            self._reminders = previous
            raise

    def _save(self) -> None:
        temporary_path: str | None = None
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            payload = {
                "version": 1,
                "reminders": [
                    {
                        "reminder_id": item.reminder_id,
                        "telegram_user_id": item.telegram_user_id,
                        "due_at": item.due_at,
                        "timezone_name": item.timezone_name,
                        "message": item.message,
                        "created_at": item.created_at,
                        "notification_update_id": item.notification_update_id,
                        "status": item.status,
                    }
                    for item in self._ensure_loaded()
                ],
            }
            raw = json.dumps(
                payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ) + "\n"
            if len(raw.encode("utf-8")) > MAX_STATE_BYTES:
                raise ReminderError("Reminder state exceeds its size limit")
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
        except ReminderError:
            raise
        except (OSError, UnicodeError) as exc:
            raise ReminderError("Could not persist reminder state") from exc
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
            or not 1 <= value <= MAX_TIMESTAMP
        ):
            raise ValueError("Reminder timestamp is outside the supported range")

    @staticmethod
    def _validate_timezone(value: str) -> None:
        if (
            not isinstance(value, str)
            or not 1 <= len(value) <= 128
            or value != value.strip()
            or any(ord(character) < 0x20 or ord(character) == 0x7F for character in value)
        ):
            raise ValueError("IANA timezone name is invalid")
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("IANA timezone name is unknown") from exc

    @staticmethod
    def _validate_message(value: str) -> str:
        if (
            not isinstance(value, str)
            or not 1 <= len(value.strip()) <= MAX_MESSAGE_LENGTH
            or not value.strip()
            or any(
                ord(character) < 0x20 and character not in "\n\t"
                or ord(character) == 0x7F
                for character in value
            )
        ):
            raise ValueError("Reminder message must contain 1 to 1000 printable characters")
        return value.strip()


def handle_reminder_command(
    store: ReminderStore,
    telegram_user_id: int,
    text: str,
    timezone_name: str,
    *,
    now: int | None = None,
) -> str:
    """Handle /remind and /reminders for the authenticated owner only."""
    if not isinstance(text, str):
        return "متن فرمان یادآور معتبر نیست."
    current = int(time.time()) if now is None else now
    parts = text.strip().split(maxsplit=1)
    command = parts[0].split("@", 1)[0].lower() if parts else ""
    if command not in {"/remind", "/reminders"}:
        return "فرمان یادآور معتبر نیست."
    argument = parts[1].strip() if len(parts) > 1 else ""

    if command == "/reminders" or argument.lower() in {"list", "فهرست"}:
        if command == "/remind" and argument and argument.lower() not in {"list", "فهرست"}:
            return "روش استفاده: /reminders"
        try:
            items = store.list_for_user(telegram_user_id)
        except (ReminderError, ValueError):
            return "فهرست یادآورها در دسترس نیست."
        active = [item for item in items if item.status == "scheduled"]
        if not active:
            return "یادآور فعالی نداری. برای ساخت: /remind in 15 minutes | متن یادآور"
        lines = [f"یادآورهای فعال · منطقه زمانی: {timezone_name}"]
        for item in sorted(active, key=lambda entry: (entry.due_at, entry.created_at))[:15]:
            local_due = datetime.fromtimestamp(
                item.due_at, tz=timezone.utc
            ).astimezone(ZoneInfo(item.timezone_name))
            lines.append(
                f"\n{local_due.strftime('%Y-%m-%d %H:%M')} — {item.message}"
                f"\nشناسه لغو: {item.reminder_id}"
            )
        if len(active) > 15:
            lines.append(f"\nنمایش ۱۵ مورد از {len(active)} یادآور فعال.")
        return "\n".join(lines)

    if argument.lower() in {"help", "راهنما", ""}:
        return (
            "یادآور شخصی\n"
            "/remind WHEN | MESSAGE — ساخت یادآور\n"
            "/reminders — فهرست یادآورهای فعال\n"
            "/remind cancel ID — لغو یادآور\n\n"
            "زمان‌های پشتیبانی‌شده:\n"
            "• in 15 minutes یا 2 hours\n"
            "• ۱۵ دقیقه دیگه یا ۲ ساعت دیگر\n"
            "• tomorrow 15:30 یا فردا ساعت ۱۵:۳۰\n"
            "• 2026-12-01 15:30\n"
            "منطقه زمانی همان مقدار تنظیم‌شده با /habit timezone است."
        )

    if argument.lower().startswith("cancel "):
        reminder_id = argument[7:].strip()
        if not reminder_id:
            return "روش استفاده: /remind cancel ID"
        try:
            cancelled = store.cancel(telegram_user_id, reminder_id)
        except ValueError:
            return "شناسه یادآور معتبر نیست."
        except ReminderError:
            return "لغو یادآور ذخیره نشد؛ وضعیت تغییری نکرد."
        return "یادآور لغو شد." if cancelled else "یادآور فعال پیدا نشد یا متعلق به این حساب نیست."

    when_text, separator, message = argument.partition("|")
    if not separator or not when_text.strip() or not message.strip():
        return "روش استفاده: /remind فردا ساعت ۱۵:۳۰ | متن یادآور"
    try:
        due_at = parse_natural_reminder_time(
            when_text.strip(),
            timezone_name,
            now=current,
        )
        reminder = store.add(
            telegram_user_id,
            due_at,
            timezone_name,
            message,
            now=current,
        )
    except ValueError:
        return (
            "زمان یا متن یادآور معتبر نیست. نمونه: "
            "/remind ۱۵ دقیقه دیگه | تماس با خانواده"
        )
    except ReminderError:
        return "یادآور ذخیره نشد؛ ممکن است به سقف یادآورها رسیده باشی."
    local_due = datetime.fromtimestamp(
        reminder.due_at, tz=timezone.utc
    ).astimezone(ZoneInfo(timezone_name))
    return (
        f"یادآور ثبت شد ✅\n"
        f"زمان: {local_due.strftime('%Y-%m-%d %H:%M')} ({timezone_name})\n"
        f"متن: {reminder.message}\n"
        f"شناسه: {reminder.reminder_id}"
    )
