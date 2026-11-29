"""Durable owner-scoped Pomodoro timers with retry-safe completion notifications."""

from __future__ import annotations

import json
import os
import stat
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

MAX_POMODORO_SESSIONS = 100
MAX_STATE_BYTES = 32 * 1024
MIN_DURATION_MINUTES = 1
MAX_DURATION_MINUTES = 120
MAX_SQLITE_INTEGER = 9_223_372_036_854_775_807
NOTIFICATION_STATES = frozenset({"pending", "sent", "quarantined"})
SESSION_STATES = frozenset({"running", "completed", "cancelled"})


class PomodoroError(RuntimeError):
    """Raised when Pomodoro state is invalid or cannot be safely persisted."""


@dataclass(frozen=True, slots=True)
class PomodoroSession:
    session_id: str
    telegram_user_id: int
    duration_minutes: int
    started_at: int
    deadline_at: int
    notification_update_id: int
    status: str = "running"
    notification_state: str = "pending"

    def remaining_seconds(self, now: int) -> int:
        return max(0, self.deadline_at - now)


class PomodoroStore:
    """Persist owner timers in a bounded private file with atomic replacement."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._sessions: list[PomodoroSession] | None = None

    def load(self) -> tuple[PomodoroSession, ...]:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            descriptor = os.open(self._path, flags)
        except FileNotFoundError:
            self._sessions = []
            return ()
        except OSError as exc:
            raise PomodoroError("Could not safely open Pomodoro state") from exc

        try:
            metadata = os.fstat(descriptor)
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_size > MAX_STATE_BYTES
            ):
                raise PomodoroError("Pomodoro state is not a bounded regular file")
            with os.fdopen(descriptor, "r", encoding="utf-8") as handle:
                descriptor = -1
                raw = handle.read(MAX_STATE_BYTES + 1)
            if len(raw.encode("utf-8")) > MAX_STATE_BYTES:
                raise PomodoroError("Pomodoro state exceeds its size limit")
            payload = json.loads(raw)
        except PomodoroError:
            raise
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise PomodoroError("Stored Pomodoro state is invalid") from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)

        if (
            not isinstance(payload, dict)
            or set(payload) != {"version", "sessions"}
            or isinstance(payload.get("version"), bool)
            or type(payload.get("version")) is not int
            or payload.get("version") != 1
            or not isinstance(payload.get("sessions"), list)
            or len(payload["sessions"]) > MAX_POMODORO_SESSIONS
        ):
            raise PomodoroError("Stored Pomodoro state has an unsupported schema")

        sessions: list[PomodoroSession] = []
        seen_ids: set[str] = set()
        seen_notifications: set[int] = set()
        running_users: set[int] = set()
        required = {
            "session_id",
            "telegram_user_id",
            "duration_minutes",
            "started_at",
            "deadline_at",
            "notification_update_id",
            "status",
            "notification_state",
        }
        for item in payload["sessions"]:
            if not isinstance(item, dict) or set(item) != required:
                raise PomodoroError("Stored Pomodoro session is invalid")
            try:
                session_id = str(UUID(item["session_id"]))
            except (ValueError, TypeError, AttributeError) as exc:
                raise PomodoroError("Stored Pomodoro session ID is invalid") from exc
            user_id = item["telegram_user_id"]
            duration = item["duration_minutes"]
            started = item["started_at"]
            deadline = item["deadline_at"]
            notification_id = item["notification_update_id"]
            status = item["status"]
            notification_state = item["notification_state"]
            if (
                session_id != item["session_id"]
                or isinstance(user_id, bool)
                or not isinstance(user_id, int)
                or not 1 <= user_id <= MAX_SQLITE_INTEGER
                or isinstance(duration, bool)
                or not isinstance(duration, int)
                or not MIN_DURATION_MINUTES <= duration <= MAX_DURATION_MINUTES
                or isinstance(started, bool)
                or not isinstance(started, int)
                or started <= 0
                or isinstance(deadline, bool)
                or not isinstance(deadline, int)
                or deadline != started + duration * 60
                or isinstance(notification_id, bool)
                or not isinstance(notification_id, int)
                or not 1 <= notification_id <= MAX_SQLITE_INTEGER
                or not isinstance(status, str)
                or status not in SESSION_STATES
                or not isinstance(notification_state, str)
                or notification_state not in NOTIFICATION_STATES
                or session_id in seen_ids
                or notification_id in seen_notifications
            ):
                raise PomodoroError("Stored Pomodoro session failed validation")
            if status == "running":
                if user_id in running_users or notification_state != "pending":
                    raise PomodoroError("Stored Pomodoro running-session state is inconsistent")
                running_users.add(user_id)
            elif status == "cancelled" and notification_state != "pending":
                raise PomodoroError("Cancelled Pomodoro session has an invalid notification state")
            seen_ids.add(session_id)
            seen_notifications.add(notification_id)
            sessions.append(
                PomodoroSession(
                    session_id=session_id,
                    telegram_user_id=user_id,
                    duration_minutes=duration,
                    started_at=started,
                    deadline_at=deadline,
                    notification_update_id=notification_id,
                    status=status,
                    notification_state=notification_state,
                )
            )
        self._sessions = sessions
        return tuple(sessions)

    def start(
        self,
        telegram_user_id: int,
        duration_minutes: int = 25,
        *,
        now: int | None = None,
    ) -> PomodoroSession:
        self._validate_user_id(telegram_user_id)
        if (
            isinstance(duration_minutes, bool)
            or not isinstance(duration_minutes, int)
            or not MIN_DURATION_MINUTES <= duration_minutes <= MAX_DURATION_MINUTES
        ):
            raise ValueError("Pomodoro duration must be between 1 and 120 minutes")
        started = int(time.time()) if now is None else now
        self._validate_timestamp(started)
        sessions = self._ensure_loaded()
        if any(
            item.telegram_user_id == telegram_user_id and item.status == "running"
            for item in sessions
        ):
            raise PomodoroError("An active Pomodoro session already exists")

        # Retain recent history but discard resolved records older than 30 days.
        cutoff = started - 30 * 24 * 60 * 60
        sessions = [
            item for item in sessions
            if not (
                item.status in {"completed", "cancelled"}
                and item.notification_state != "pending"
                and item.started_at < cutoff
            )
        ]
        if len(sessions) >= MAX_POMODORO_SESSIONS:
            raise PomodoroError("Pomodoro history is full; no session was created")

        used_notifications = {item.notification_update_id for item in sessions}
        notification_id = 0
        session_id = ""
        for _ in range(16):
            generated = uuid4()
            candidate = (1 << 62) | (generated.int & ((1 << 62) - 1))
            if candidate and candidate not in used_notifications:
                session_id = str(generated)
                notification_id = candidate
                break
        if not notification_id:
            raise PomodoroError("Could not allocate a unique Pomodoro notification ID")

        session = PomodoroSession(
            session_id=session_id,
            telegram_user_id=telegram_user_id,
            duration_minutes=duration_minutes,
            started_at=started,
            deadline_at=started + duration_minutes * 60,
            notification_update_id=notification_id,
        )
        self._replace(sessions + [session])
        return session

    def get_for_user(
        self,
        telegram_user_id: int,
        *,
        now: int | None = None,
    ) -> PomodoroSession | None:
        self._validate_user_id(telegram_user_id)
        current = int(time.time()) if now is None else now
        self.complete_due(current)
        matches = [
            item for item in self._ensure_loaded()
            if item.telegram_user_id == telegram_user_id
        ]
        return matches[-1] if matches else None

    def stop(self, telegram_user_id: int) -> PomodoroSession | None:
        self._validate_user_id(telegram_user_id)
        self.complete_due(int(time.time()))
        sessions = self._ensure_loaded()
        updated: list[PomodoroSession] = []
        stopped: PomodoroSession | None = None
        for item in sessions:
            if item.telegram_user_id == telegram_user_id and item.status == "running":
                stopped = PomodoroSession(
                    session_id=item.session_id,
                    telegram_user_id=item.telegram_user_id,
                    duration_minutes=item.duration_minutes,
                    started_at=item.started_at,
                    deadline_at=item.deadline_at,
                    notification_update_id=item.notification_update_id,
                    status="cancelled",
                    notification_state="pending",
                )
                updated.append(stopped)
            else:
                updated.append(item)
        if stopped is not None:
            self._replace(updated)
        return stopped

    def complete_due(self, now: int) -> tuple[PomodoroSession, ...]:
        self._validate_timestamp(now)
        sessions = self._ensure_loaded()
        updated: list[PomodoroSession] = []
        changed = False
        for item in sessions:
            if item.status == "running" and item.deadline_at <= now:
                item = PomodoroSession(
                    session_id=item.session_id,
                    telegram_user_id=item.telegram_user_id,
                    duration_minutes=item.duration_minutes,
                    started_at=item.started_at,
                    deadline_at=item.deadline_at,
                    notification_update_id=item.notification_update_id,
                    status="completed",
                    notification_state="pending",
                )
                changed = True
            updated.append(item)
        if changed:
            self._replace(updated)
        return tuple(
            item for item in updated
            if item.status == "completed" and item.notification_state == "pending"
        )

    def set_notification_state(self, session_id: str, state: str) -> bool:
        try:
            canonical_id = str(UUID(session_id))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("Pomodoro session ID must be a UUID") from exc
        if (
            canonical_id != session_id
            or not isinstance(state, str)
            or state not in {"sent", "quarantined"}
        ):
            raise ValueError("Pomodoro notification state is invalid")
        sessions = self._ensure_loaded()
        updated: list[PomodoroSession] = []
        changed = False
        for item in sessions:
            if item.session_id == canonical_id:
                if item.status != "completed":
                    raise PomodoroError("Only a completed session can be notified")
                if item.notification_state == state:
                    return False
                if item.notification_state != "pending":
                    return False
                updated.append(
                    PomodoroSession(
                        session_id=item.session_id,
                        telegram_user_id=item.telegram_user_id,
                        duration_minutes=item.duration_minutes,
                        started_at=item.started_at,
                        deadline_at=item.deadline_at,
                        notification_update_id=item.notification_update_id,
                        status=item.status,
                        notification_state=state,
                    )
                )
                changed = True
            else:
                updated.append(item)
        if changed:
            self._replace(updated)
        return changed

    def list_for_user(self, telegram_user_id: int) -> tuple[PomodoroSession, ...]:
        self._validate_user_id(telegram_user_id)
        return tuple(
            item for item in self._ensure_loaded()
            if item.telegram_user_id == telegram_user_id
        )

    def _ensure_loaded(self) -> list[PomodoroSession]:
        if self._sessions is None:
            self.load()
        return self._sessions if self._sessions is not None else []

    def _replace(self, sessions: list[PomodoroSession]) -> None:
        previous = self._sessions
        self._sessions = sessions
        try:
            self._save()
        except PomodoroError:
            self._sessions = previous
            raise

    def _save(self) -> None:
        temporary_path: str | None = None
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            payload = {
                "version": 1,
                "sessions": [
                    {
                        "session_id": item.session_id,
                        "telegram_user_id": item.telegram_user_id,
                        "duration_minutes": item.duration_minutes,
                        "started_at": item.started_at,
                        "deadline_at": item.deadline_at,
                        "notification_update_id": item.notification_update_id,
                        "status": item.status,
                        "notification_state": item.notification_state,
                    }
                    for item in self._ensure_loaded()
                ],
            }
            raw = json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n"
            if len(raw.encode("utf-8")) > MAX_STATE_BYTES:
                raise PomodoroError("Pomodoro state exceeds its size limit")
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
        except PomodoroError:
            raise
        except OSError as exc:
            raise PomodoroError("Could not persist Pomodoro state") from exc
        finally:
            if temporary_path is not None:
                try:
                    os.unlink(temporary_path)
                except FileNotFoundError:
                    pass

    @staticmethod
    def _validate_user_id(value: int) -> None:
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or not 1 <= value <= MAX_SQLITE_INTEGER
        ):
            raise ValueError("Telegram user ID must be a positive integer within the supported range")

    @staticmethod
    def _validate_timestamp(value: int) -> None:
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError("Pomodoro timestamp must be a positive integer")


def handle_pomodoro_command(
    store: PomodoroStore,
    telegram_user_id: int,
    text: str,
    *,
    now: int | None = None,
) -> str:
    """Handle owner-only /pomodoro commands without external side effects."""
    if not isinstance(text, str):
        return "متن فرمان پومودورو معتبر نیست."
    parts = text.strip().split(maxsplit=2)
    if not parts or parts[0].split("@", 1)[0].lower() != "/pomodoro":
        return "فرمان پومودورو معتبر نیست."
    action = parts[1].lower() if len(parts) > 1 else "help"
    argument = parts[2].strip() if len(parts) > 2 else ""
    current = int(time.time()) if now is None else now

    if action == "help":
        if argument:
            return "روش استفاده: /pomodoro start [دقیقه] | /pomodoro status | /pomodoro stop"
        return (
            "تایمر پومودورو\n"
            "/pomodoro start [دقیقه] — شروع تایمر (پیش‌فرض ۲۵ دقیقه، بازه ۱ تا ۱۲۰)\n"
            "/pomodoro status — مشاهده زمان باقی‌مانده\n"
            "/pomodoro stop — توقف تایمر فعال"
        )
    if action == "start":
        duration = 25
        if len(parts) == 3:
            raw_duration = parts[2].strip()
            if not raw_duration.isascii() or not raw_duration.isdigit():
                return "مدت باید یک عدد صحیح بین ۱ تا ۱۲۰ دقیقه باشد."
            duration = int(raw_duration)
        if not MIN_DURATION_MINUTES <= duration <= MAX_DURATION_MINUTES:
            return "مدت تایمر باید بین ۱ تا ۱۲۰ دقیقه باشد."
        try:
            session = store.start(telegram_user_id, duration, now=current)
        except PomodoroError:
            return "یک تایمر فعال وجود دارد یا ذخیره‌سازی در دسترس نیست؛ ابتدا وضعیت را ببین یا تایمر را متوقف کن."
        except ValueError:
            return "شناسه کاربر یا زمان شروع معتبر نیست."
        return (
            f"تایمر پومودورو برای {session.duration_minutes} دقیقه شروع شد. 🍅\n"
            "هنگام پایان، ربات در همین گفت‌وگوی خصوصی اعلان می‌فرستد."
        )
    if action == "status":
        if argument:
            return "روش استفاده: /pomodoro status"
        try:
            session = store.get_for_user(telegram_user_id, now=current)
        except (PomodoroError, ValueError):
            return "وضعیت تایمر در دسترس نیست."
        if session is None:
            return "هنوز تایمری ثبت نشده است. برای شروع: /pomodoro start"
        if session.status == "running":
            remaining = session.remaining_seconds(current)
            minutes, seconds = divmod(remaining, 60)
            return f"تایمر فعال است؛ زمان باقی‌مانده: {minutes:02d}:{seconds:02d}."
        if session.status == "completed":
            return "زمان تایمر پایان یافته است. اعلان پایان در صف ارسال یا بررسی وضعیت تحویل است."
        return "آخرین تایمر متوقف شده است."
    if action == "stop":
        if argument:
            return "روش استفاده: /pomodoro stop"
        try:
            session = store.stop(telegram_user_id)
        except (PomodoroError, ValueError):
            return "توقف تایمر ذخیره نشد؛ وضعیت تغییری نکرد."
        if session is None:
            return "تایمر فعالی برای توقف وجود ندارد."
        return "تایمر پومودورو متوقف شد."
    return "عملیات نامعتبر است؛ از start، status یا stop استفاده کن."
