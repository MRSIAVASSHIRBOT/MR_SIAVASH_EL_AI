"""Consent-based, owner-private personal profile and preference settings."""

from __future__ import annotations

import json
import os
import stat
import tempfile
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Final

MAX_STATE_BYTES: Final = 1024 * 1024
MAX_USERS: Final = 100
MAX_GOALS: Final = 5
MAX_GOAL_LENGTH: Final = 160
MAX_OWNER_ID: Final = 9_223_372_036_854_775_807
MAX_TIMESTAMP: Final = 253_402_300_799

LANGUAGES: Final = frozenset({"fa", "en"})
RESPONSE_STYLES: Final = frozenset({"balanced", "concise", "technical"})
EXPLANATION_LEVELS: Final = frozenset({"beginner", "standard", "advanced"})
LEARNING_MODES: Final = frozenset({"step_by_step", "examples", "project_based", "mixed"})
_ALLOWED_PREFERENCES: Final = {
    "language": LANGUAGES,
    "response_style": RESPONSE_STYLES,
    "explanation_level": EXPLANATION_LEVELS,
    "learning_mode": LEARNING_MODES,
}
_REQUIRED_PROFILE_FIELDS: Final = {
    "telegram_user_id",
    "language",
    "response_style",
    "explanation_level",
    "learning_mode",
    "goals",
    "revision",
    "created_at",
    "updated_at",
    "consented_at",
}


class PersonalProfileError(RuntimeError):
    """Raised when profile state is invalid or cannot be safely persisted."""


@dataclass(frozen=True, slots=True)
class PersonalProfile:
    telegram_user_id: int
    language: str
    response_style: str
    explanation_level: str
    learning_mode: str
    goals: tuple[str, ...]
    revision: int
    created_at: int
    updated_at: int
    consented_at: int

    def context_fields(self) -> dict[str, object]:
        """Return only explicit user-approved preferences, never identity or timestamps."""
        return {
            "language": self.language,
            "response_style": self.response_style,
            "explanation_level": self.explanation_level,
            "learning_mode": self.learning_mode,
            "goals": list(self.goals),
        }

    def export_payload(self, *, timezone: str = "UTC") -> dict[str, object]:
        """Return a portable export without Telegram IDs or authentication material."""
        return {
            "schema_version": 1,
            "revision": self.revision,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "consented_at": self.consented_at,
            **self.context_fields(),
            "timezone": timezone,
        }


class PersonalProfileStore:
    """Persist explicitly consented profiles in a bounded private local JSON file."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._profiles: list[PersonalProfile] | None = None

    def load(self) -> tuple[PersonalProfile, ...]:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            descriptor = os.open(self._path, flags)
        except FileNotFoundError:
            self._profiles = []
            return ()
        except OSError as exc:
            raise PersonalProfileError("Could not safely open personal profile state") from exc

        try:
            metadata = os.fstat(descriptor)
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > MAX_STATE_BYTES:
                raise PersonalProfileError("Personal profile state is not a bounded regular file")
            if os.name == "posix" and metadata.st_mode & 0o077:
                raise PersonalProfileError("Personal profile state permissions are too broad")
            with os.fdopen(descriptor, "r", encoding="utf-8") as handle:
                descriptor = -1
                raw = handle.read(MAX_STATE_BYTES + 1)
            if len(raw.encode("utf-8")) > MAX_STATE_BYTES:
                raise PersonalProfileError("Personal profile state exceeds its size limit")
            payload = json.loads(raw)
        except PersonalProfileError:
            raise
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise PersonalProfileError("Stored personal profile state is invalid") from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)

        if (
            not isinstance(payload, dict)
            or set(payload) != {"version", "profiles"}
            or type(payload.get("version")) is not int
            or payload.get("version") != 1
            or not isinstance(payload.get("profiles"), list)
            or len(payload["profiles"]) > MAX_USERS
        ):
            raise PersonalProfileError("Stored personal profile state has an unsupported schema")

        profiles: list[PersonalProfile] = []
        seen_users: set[int] = set()
        for item in payload["profiles"]:
            if not isinstance(item, dict) or set(item) != _REQUIRED_PROFILE_FIELDS:
                raise PersonalProfileError("Stored personal profile entry is invalid")
            try:
                profile = self._profile_from_payload(item)
            except ValueError as exc:
                raise PersonalProfileError("Stored personal profile fields failed validation") from exc
            if profile.telegram_user_id in seen_users:
                raise PersonalProfileError("Stored personal profile owner is duplicated")
            seen_users.add(profile.telegram_user_id)
            profiles.append(profile)

        self._profiles = profiles
        return tuple(profiles)

    def get(self, telegram_user_id: int) -> PersonalProfile | None:
        self._validate_owner_id(telegram_user_id)
        return self._find(self._ensure_loaded(), telegram_user_id)

    def enable(self, telegram_user_id: int, *, now: int | None = None) -> PersonalProfile:
        self._validate_owner_id(telegram_user_id)
        timestamp = int(time.time()) if now is None else now
        self._validate_timestamp(timestamp)
        profiles = self._ensure_loaded()
        existing = self._find(profiles, telegram_user_id)
        if existing is not None:
            return existing
        if len(profiles) >= MAX_USERS:
            raise PersonalProfileError("The personal profile user limit has been reached")
        profile = PersonalProfile(
            telegram_user_id=telegram_user_id,
            language="fa",
            response_style="balanced",
            explanation_level="beginner",
            learning_mode="step_by_step",
            goals=(),
            revision=1,
            created_at=timestamp,
            updated_at=timestamp,
            consented_at=timestamp,
        )
        self._replace([*profiles, profile])
        return profile

    def set_preference(
        self,
        telegram_user_id: int,
        field: str,
        value: str,
        *,
        now: int | None = None,
    ) -> PersonalProfile:
        self._validate_owner_id(telegram_user_id)
        if field not in _ALLOWED_PREFERENCES:
            raise ValueError("Personal preference field is not supported")
        if not isinstance(value, str) or value not in _ALLOWED_PREFERENCES[field]:
            raise ValueError("Personal preference value is not supported")
        timestamp = int(time.time()) if now is None else now
        self._validate_timestamp(timestamp)
        profiles = self._ensure_loaded()
        current = self._find(profiles, telegram_user_id)
        if current is None:
            raise ValueError("Personal profile is not enabled")
        if getattr(current, field) == value:
            return current
        replacement = replace(
            current,
            **{
                field: value,
                "revision": current.revision + 1,
                "updated_at": max(timestamp, current.updated_at),
            },
        )
        self._replace(self._replace_profile(profiles, replacement))
        return replacement

    def add_goal(
        self,
        telegram_user_id: int,
        text: str,
        *,
        now: int | None = None,
    ) -> tuple[PersonalProfile, bool]:
        self._validate_owner_id(telegram_user_id)
        goal = self._validate_goal(text)
        timestamp = int(time.time()) if now is None else now
        self._validate_timestamp(timestamp)
        profiles = self._ensure_loaded()
        current = self._find(profiles, telegram_user_id)
        if current is None:
            raise ValueError("Personal profile is not enabled")
        if any(item.casefold() == goal.casefold() for item in current.goals):
            return current, False
        if len(current.goals) >= MAX_GOALS:
            raise ValueError("No more than five personal goals are allowed")
        replacement = replace(
            current,
            goals=(*current.goals, goal),
            revision=current.revision + 1,
            updated_at=max(timestamp, current.updated_at),
        )
        self._replace(self._replace_profile(profiles, replacement))
        return replacement, True

    def remove_goal(
        self,
        telegram_user_id: int,
        index: int,
        *,
        now: int | None = None,
    ) -> PersonalProfile | None:
        self._validate_owner_id(telegram_user_id)
        if isinstance(index, bool) or not isinstance(index, int) or not 1 <= index <= MAX_GOALS:
            raise ValueError("Personal goal index is invalid")
        timestamp = int(time.time()) if now is None else now
        self._validate_timestamp(timestamp)
        profiles = self._ensure_loaded()
        current = self._find(profiles, telegram_user_id)
        if current is None or index > len(current.goals):
            return None
        goals = tuple(goal for position, goal in enumerate(current.goals, start=1) if position != index)
        replacement = replace(
            current,
            goals=goals,
            revision=current.revision + 1,
            updated_at=max(timestamp, current.updated_at),
        )
        self._replace(self._replace_profile(profiles, replacement))
        return replacement

    def delete(self, telegram_user_id: int) -> bool:
        self._validate_owner_id(telegram_user_id)
        profiles = self._ensure_loaded()
        updated = [item for item in profiles if item.telegram_user_id != telegram_user_id]
        if len(updated) == len(profiles):
            return False
        self._replace(updated)
        return True

    def _ensure_loaded(self) -> list[PersonalProfile]:
        if self._profiles is None:
            self.load()
        return self._profiles if self._profiles is not None else []

    @staticmethod
    def _find(
        profiles: list[PersonalProfile],
        telegram_user_id: int,
    ) -> PersonalProfile | None:
        return next((item for item in profiles if item.telegram_user_id == telegram_user_id), None)

    @staticmethod
    def _replace_profile(
        profiles: list[PersonalProfile],
        replacement: PersonalProfile,
    ) -> list[PersonalProfile]:
        return [
            replacement if item.telegram_user_id == replacement.telegram_user_id else item
            for item in profiles
        ]

    def _replace(self, profiles: list[PersonalProfile]) -> None:
        previous = self._profiles
        self._profiles = profiles
        try:
            self._save()
        except PersonalProfileError:
            self._profiles = previous
            raise

    def _save(self) -> None:
        temporary_path: str | None = None
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            payload = {
                "version": 1,
                "profiles": [
                    {
                        "telegram_user_id": item.telegram_user_id,
                        "language": item.language,
                        "response_style": item.response_style,
                        "explanation_level": item.explanation_level,
                        "learning_mode": item.learning_mode,
                        "goals": list(item.goals),
                        "revision": item.revision,
                        "created_at": item.created_at,
                        "updated_at": item.updated_at,
                        "consented_at": item.consented_at,
                    }
                    for item in sorted(self._ensure_loaded(), key=lambda value: value.telegram_user_id)
                ],
            }
            raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
            if len(raw.encode("utf-8")) > MAX_STATE_BYTES:
                raise PersonalProfileError("Personal profile state exceeds its size limit")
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
        except PersonalProfileError:
            raise
        except (OSError, UnicodeError, TypeError) as exc:
            raise PersonalProfileError("Could not persist personal profile state") from exc
        finally:
            if temporary_path is not None:
                try:
                    os.unlink(temporary_path)
                except FileNotFoundError:
                    pass

    @classmethod
    def _profile_from_payload(cls, item: dict[str, object]) -> PersonalProfile:
        telegram_user_id = item["telegram_user_id"]
        language = item["language"]
        response_style = item["response_style"]
        explanation_level = item["explanation_level"]
        learning_mode = item["learning_mode"]
        goals = item["goals"]
        revision = item["revision"]
        created_at = item["created_at"]
        updated_at = item["updated_at"]
        consented_at = item["consented_at"]
        cls._validate_owner_id(telegram_user_id)
        if (
            not isinstance(language, str) or language not in LANGUAGES
            or not isinstance(response_style, str) or response_style not in RESPONSE_STYLES
            or not isinstance(explanation_level, str) or explanation_level not in EXPLANATION_LEVELS
            or not isinstance(learning_mode, str) or learning_mode not in LEARNING_MODES
            or not isinstance(goals, list) or len(goals) > MAX_GOALS
            or isinstance(revision, bool) or not isinstance(revision, int) or revision < 1
        ):
            raise ValueError("Personal profile fields are invalid")
        cls._validate_timestamp(created_at)
        cls._validate_timestamp(updated_at)
        cls._validate_timestamp(consented_at)
        if not created_at <= consented_at <= updated_at:
            raise ValueError("Personal profile timestamps are inconsistent")
        canonical_goals = tuple(cls._validate_goal(goal) for goal in goals)
        if len({goal.casefold() for goal in canonical_goals}) != len(canonical_goals):
            raise ValueError("Personal profile goals are duplicated")
        return PersonalProfile(
            telegram_user_id=telegram_user_id,
            language=language,
            response_style=response_style,
            explanation_level=explanation_level,
            learning_mode=learning_mode,
            goals=canonical_goals,
            revision=revision,
            created_at=created_at,
            updated_at=updated_at,
            consented_at=consented_at,
        )

    @staticmethod
    def _validate_owner_id(value: int) -> None:
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_OWNER_ID:
            raise ValueError("Telegram user ID is outside the supported range")

    @staticmethod
    def _validate_timestamp(value: int) -> None:
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or not 1 <= value <= MAX_TIMESTAMP
        ):
            raise ValueError("Personal profile timestamp is invalid")

    @staticmethod
    def _validate_goal(value: str) -> str:
        if (
            not isinstance(value, str)
            or not 1 <= len(value.strip()) <= MAX_GOAL_LENGTH
            or value != value.strip()
            or any(ord(character) < 0x20 or ord(character) == 0x7F for character in value)
        ):
            raise ValueError("Personal goal is invalid")
        return value


def handle_preferences_command(
    store: PersonalProfileStore,
    timezone_store: object,
    telegram_user_id: int,
    text: str,
    *,
    now: int | None = None,
) -> str:
    """Handle the owner-private profile command; storage starts only after explicit consent."""
    if not isinstance(text, str):
        return "متن فرمان تنظیمات معتبر نیست."
    parts = text.strip().split(maxsplit=3)
    if not parts or parts[0].split("@", 1)[0].lower() != "/preferences":
        return "فرمان تنظیمات شخصی معتبر نیست."
    action = parts[1].lower() if len(parts) > 1 else "show"

    try:
        if action in {"show", "help"}:
            profile = store.get(telegram_user_id)
            if profile is None:
                return (
                    "پروفایل شخصی غیرفعال است و هیچ ترجیحی ذخیره نشده. "
                    "برای فعال‌سازی و رضایت صریح: /preferences enable"
                )
            timezone = timezone_store.timezone_for_user(telegram_user_id)
            goals = "\n".join(f"{index}. {goal}" for index, goal in enumerate(profile.goals, start=1))
            return (
                "پروفایل شخصی فعال است.\n"
                f"نسخه: {profile.revision}\n"
                f"زبان: {profile.language}\n"
                f"سبک پاسخ: {profile.response_style}\n"
                f"سطح توضیح: {profile.explanation_level}\n"
                f"شیوه یادگیری: {profile.learning_mode}\n"
                f"منطقه زمانی: {timezone}\n"
                f"هدف‌ها:\n{goals or 'ثبت نشده'}\n"
                "ویرایش: /preferences set FIELD VALUE\n"
                "خروجی: /preferences export\n"
                "حذف کامل: /preferences delete CONFIRM"
            )
        if action == "enable":
            if len(parts) != 2:
                return "روش استفاده: /preferences enable"
            profile = store.enable(telegram_user_id, now=now)
            return (
                "رضایت ثبت شد و پروفایل شخصی فعال شد. "
                f"نسخه {profile.revision}. برای مشاهده /preferences را بفرست."
            )

        profile = store.get(telegram_user_id)
        if profile is None:
            return "پروفایل شخصی فعال نیست؛ ابتدا با /preferences enable رضایت بده."

        if action == "set":
            if len(parts) != 4:
                return "روش استفاده: /preferences set [language|style|level|learning] VALUE"
            field_aliases = {
                "language": "language",
                "style": "response_style",
                "level": "explanation_level",
                "learning": "learning_mode",
            }
            field = field_aliases.get(parts[2].lower())
            if field is None:
                return "فیلد نامعتبر است؛ گزینه‌ها: language، style، level، learning."
            updated = store.set_preference(telegram_user_id, field, parts[3], now=now)
            return f"تنظیم {parts[2]} ثبت شد. نسخه پروفایل: {updated.revision}."

        if action == "timezone":
            if len(parts) != 3:
                return "روش استفاده: /preferences timezone IANA"
            changed = timezone_store.set_timezone(telegram_user_id, parts[2])
            timezone = timezone_store.timezone_for_user(telegram_user_id)
            return f"منطقه زمانی روی {timezone} تنظیم شد." if changed else f"منطقه زمانی از قبل {timezone} است."

        if action == "goal":
            goal_action = parts[2].lower() if len(parts) > 2 else ""
            argument = parts[3] if len(parts) > 3 else ""
            if goal_action == "add":
                updated, added = store.add_goal(telegram_user_id, argument, now=now)
                if not added:
                    return f"این هدف از قبل ثبت شده است. نسخه پروفایل: {updated.revision}."
                return f"هدف افزوده شد. نسخه پروفایل: {updated.revision}."
            if goal_action == "remove":
                try:
                    index = int(argument)
                except ValueError:
                    return "روش استفاده: /preferences goal remove INDEX"
                updated = store.remove_goal(telegram_user_id, index, now=now)
                return (
                    f"هدف حذف شد. نسخه پروفایل: {updated.revision}."
                    if updated is not None
                    else "هدف موردنظر پیدا نشد."
                )
            return "روش استفاده: /preferences goal add TEXT یا /preferences goal remove INDEX"

        if action == "export":
            timezone = timezone_store.timezone_for_user(telegram_user_id)
            payload = store.get(telegram_user_id)
            if payload is None:
                return "پروفایل شخصی فعال نیست."
            return json.dumps(payload.export_payload(timezone=timezone), ensure_ascii=False, indent=2)

        if action == "delete":
            if len(parts) != 3 or parts[2] != "CONFIRM":
                return "برای حذف کامل پروفایل، دستور /preferences delete CONFIRM را بفرست."
            removed = store.delete(telegram_user_id)
            return (
                "پروفایل شخصی و هدف‌های آن حذف شد؛ رضایت لغو شد. "
                "منطقه زمانی و داده‌های عادت‌ها جداگانه باقی می‌مانند."
                if removed
                else "پروفایلی برای حذف وجود ندارد."
            )
    except (PersonalProfileError, ValueError):
        return "تنظیم ذخیره نشد؛ مقدار را بررسی کن. وضعیت قبلی حفظ شد."

    return (
        "فرمان نامعتبر است. استفاده: /preferences، enable، set، timezone، "
        "goal add/remove، export یا delete CONFIRM."
    )
