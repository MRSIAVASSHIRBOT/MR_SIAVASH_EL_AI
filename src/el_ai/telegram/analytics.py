"""Privacy-safe daily aggregate analytics for Telegram bot usage."""

from __future__ import annotations

import json
import os
import stat
import tempfile
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

MAX_STATE_BYTES = 256 * 1024
MAX_DAYS = 366
MAX_EVENTS_PER_DAY = 10_000
CATEGORIES = frozenset({
    "productivity",
    "games",
    "media",
    "files",
    "monitoring",
    "language",
    "groups",
    "agent",
    "iran",
    "platform",
    "general",
})


class AnalyticsError(RuntimeError):
    """Raised when aggregate analytics state is invalid or cannot be persisted."""


@dataclass(frozen=True, slots=True)
class DailyAggregate:
    day: str
    category: str
    count: int


class AnalyticsStore:
    """Store only day/category counters; never persist user IDs, message text or update IDs."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._rows: list[DailyAggregate] | None = None

    def load(self) -> tuple[DailyAggregate, ...]:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            descriptor = os.open(self._path, flags)
        except FileNotFoundError:
            self._rows = []
            return ()
        except OSError as exc:
            raise AnalyticsError("Could not safely open analytics state") from exc

        try:
            metadata = os.fstat(descriptor)
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > MAX_STATE_BYTES:
                raise AnalyticsError("Analytics state is not a bounded regular file")
            with os.fdopen(descriptor, "r", encoding="utf-8") as handle:
                descriptor = -1
                raw = handle.read(MAX_STATE_BYTES + 1)
            if len(raw.encode("utf-8")) > MAX_STATE_BYTES:
                raise AnalyticsError("Analytics state exceeds its size limit")
            payload = json.loads(raw)
        except AnalyticsError:
            raise
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise AnalyticsError("Stored analytics state is invalid") from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)

        if (
            not isinstance(payload, dict)
            or set(payload) != {"version", "aggregates"}
            or type(payload.get("version")) is not int
            or payload.get("version") != 1
            or not isinstance(payload.get("aggregates"), list)
            or len(payload["aggregates"]) > MAX_DAYS * len(CATEGORIES)
        ):
            raise AnalyticsError("Stored analytics state has an unsupported schema")

        rows: list[DailyAggregate] = []
        seen: set[tuple[str, str]] = set()
        for item in payload["aggregates"]:
            if not isinstance(item, dict) or set(item) != {"day", "category", "count"}:
                raise AnalyticsError("Stored analytics aggregate is invalid")
            day_text = item["day"]
            category = item["category"]
            count = item["count"]
            if (
                not isinstance(day_text, str)
                or not isinstance(category, str)
                or category not in CATEGORIES
                or isinstance(count, bool)
                or not isinstance(count, int)
                or not 1 <= count <= MAX_EVENTS_PER_DAY
            ):
                raise AnalyticsError("Stored analytics aggregate failed validation")
            try:
                day = date.fromisoformat(day_text)
            except ValueError as exc:
                raise AnalyticsError("Stored analytics date is invalid") from exc
            key = (day.isoformat(), category)
            if day.isoformat() != day_text or key in seen:
                raise AnalyticsError("Stored analytics date/category pair is not canonical")
            seen.add(key)
            rows.append(DailyAggregate(day_text, category, count))
        self._rows = rows
        return tuple(rows)

    def record_event(self, category: str, *, now: int | None = None) -> DailyAggregate:
        if not isinstance(category, str) or category not in CATEGORIES:
            raise ValueError("Analytics category is not recognized")
        timestamp = int(time.time()) if now is None else now
        if (
            isinstance(timestamp, bool)
            or not isinstance(timestamp, int)
            or not 1 <= timestamp <= 253_402_300_799
        ):
            raise ValueError("Analytics timestamp is outside the supported range")
        today = datetime.fromtimestamp(timestamp, tz=timezone.utc).date().isoformat()
        rows = self._ensure_loaded()
        updated: list[DailyAggregate] = []
        result: DailyAggregate | None = None
        for item in rows:
            if item.day == today and item.category == category:
                if item.count >= MAX_EVENTS_PER_DAY:
                    result = item
                    updated.append(item)
                else:
                    result = DailyAggregate(today, category, item.count + 1)
                    updated.append(result)
            else:
                updated.append(item)
        if result is None:
            result = DailyAggregate(today, category, 1)
            updated.append(result)

        cutoff = (date.fromisoformat(today) - timedelta(days=MAX_DAYS - 1)).isoformat()
        updated = [item for item in updated if item.day >= cutoff]
        if len(updated) > MAX_DAYS * len(CATEGORIES):
            raise AnalyticsError("Analytics aggregate limit has been reached")
        self._replace(updated)
        return result

    def summary(self, *, now: int | None = None, days: int = 30) -> dict[str, object]:
        timestamp = int(time.time()) if now is None else now
        if (
            isinstance(timestamp, bool)
            or not isinstance(timestamp, int)
            or not 1 <= timestamp <= 253_402_300_799
        ):
            raise ValueError("Analytics timestamp is invalid")
        if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 366:
            raise ValueError("Analytics summary window must be between 1 and 366 days")
        today = datetime.fromtimestamp(timestamp, tz=timezone.utc).date()
        cutoff = (today - timedelta(days=days - 1)).isoformat()
        totals = {category: 0 for category in CATEGORIES}
        daily_totals: dict[str, int] = {}
        for item in self._ensure_loaded():
            if cutoff <= item.day <= today.isoformat():
                totals[item.category] += item.count
                daily_totals[item.day] = daily_totals.get(item.day, 0) + item.count
        return {
            "window_days": days,
            "from_utc": cutoff,
            "to_utc": today.isoformat(),
            "total_events": sum(totals.values()),
            "by_category": dict(sorted(totals.items())),
            "active_days": len(daily_totals),
            "daily_totals": dict(sorted(daily_totals.items())),
        }

    def _ensure_loaded(self) -> list[DailyAggregate]:
        if self._rows is None:
            self.load()
        return self._rows if self._rows is not None else []

    def _replace(self, rows: list[DailyAggregate]) -> None:
        previous = self._rows
        self._rows = rows
        try:
            self._save()
        except AnalyticsError:
            self._rows = previous
            raise

    def _save(self) -> None:
        temporary_path: str | None = None
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            payload = {
                "version": 1,
                "aggregates": [
                    {"day": item.day, "category": item.category, "count": item.count}
                    for item in self._ensure_loaded()
                ],
            }
            raw = json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n"
            if len(raw.encode("utf-8")) > MAX_STATE_BYTES:
                raise AnalyticsError("Analytics state exceeds its size limit")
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
        except AnalyticsError:
            raise
        except (OSError, UnicodeError) as exc:
            raise AnalyticsError("Could not persist analytics state") from exc
        finally:
            if temporary_path is not None:
                try:
                    os.unlink(temporary_path)
                except FileNotFoundError:
                    pass

    def format_summary(self, *, now: int | None = None, days: int = 30) -> str:
        summary = self.summary(now=now, days=days)
        labels = {
            "productivity": "بهره‌وری",
            "games": "بازی‌ها",
            "media": "رسانه",
            "files": "فایل",
            "monitoring": "پایش",
            "language": "زبان",
            "groups": "گروه",
            "agent": "عامل هوشمند",
            "iran": "خدمات ایران",
            "platform": "پلتفرم",
            "general": "عمومی",
        }
        lines = [
            f"گزارش تجمیعی استفاده · {summary['window_days']} روز اخیر",
            f"بازه UTC: {summary['from_utc']} تا {summary['to_utc']}",
            f"مجموع رویدادها: {summary['total_events']}",
            f"روزهای دارای فعالیت: {summary['active_days']}",
            "",
            "بر اساس حوزه:",
        ]
        for category, count in summary["by_category"].items():
            lines.append(f"• {labels[category]}: {count}")
        lines.append("\nفقط شمارنده‌های تجمیعی ذخیره می‌شوند؛ متن پیام و شناسهٔ کاربران ذخیره نمی‌شود.")
        return "\n".join(lines)


def category_for_command(command_name: str) -> str:
    """Map a command name to a stable aggregate domain, never storing the command itself."""
    command = command_name.lower() if isinstance(command_name, str) else ""
    if command in {
        "/profile", "/achievements", "/leaderboard", "/trivia", "/wordle",
    }:
        return "games"
    if command in {
        "/pomodoro", "/bookmark", "/habit", "/remind", "/reminders",
        "/todo", "/note", "/notes",
    }:
        return "productivity"
    if command in {"/draw"}:
        return "media"
    if command in {"/export", "/analytics", "/health"}:
        return "platform"
    if command in {"/poll", "/quiz", "/inline"}:
        return "general"
    if command in {"/pdf", "/zip", "/qr", "/ocr", "/file"}:
        return "files"
    if command in {"/translate", "/proofread", "/tts"}:
        return "language"
    if command in {"/rss", "/watch", "/price", "/crypto", "/weather"}:
        return "monitoring"
    if command in {"/agentplan", "/taskplan", "/task", "/tasks"}:
        return "agent"
    if command in {"/irnid", "/post", "/bin"}:
        return "iran"
    return "general"
