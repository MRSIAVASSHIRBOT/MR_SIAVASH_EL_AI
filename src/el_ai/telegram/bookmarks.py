"""Private owner-scoped bookmarks; URLs are stored, never fetched by this module."""

from __future__ import annotations

import json
import os
import stat
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID, uuid4

MAX_BOOKMARKS = 500
MAX_BOOKMARK_BYTES = 2 * 1024 * 1024
MAX_URL_LENGTH = 2048
MAX_TITLE_LENGTH = 160
MAX_TAGS = 12
MAX_TAG_LENGTH = 32
MAX_OWNER_ID = 9_223_372_036_854_775_807


class BookmarkError(RuntimeError):
    """Raised when bookmark state is invalid or cannot be safely persisted."""


@dataclass(frozen=True, slots=True)
class Bookmark:
    bookmark_id: str
    telegram_user_id: int
    url: str
    title: str
    tags: tuple[str, ...]
    created_at: int


class BookmarkStore:
    """Persist private bookmarks in a bounded, permission-restricted JSON file."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._bookmarks: list[Bookmark] | None = None

    def load(self) -> tuple[Bookmark, ...]:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            descriptor = os.open(self._path, flags)
        except FileNotFoundError:
            self._bookmarks = []
            return ()
        except OSError as exc:
            raise BookmarkError("Could not safely open bookmark state") from exc

        try:
            metadata = os.fstat(descriptor)
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_size > MAX_BOOKMARK_BYTES
            ):
                raise BookmarkError("Bookmark state is not a bounded regular file")
            with os.fdopen(descriptor, "r", encoding="utf-8") as handle:
                descriptor = -1
                raw = handle.read(MAX_BOOKMARK_BYTES + 1)
            if len(raw.encode("utf-8")) > MAX_BOOKMARK_BYTES:
                raise BookmarkError("Bookmark state exceeds its size limit")
            payload = json.loads(raw)
        except BookmarkError:
            raise
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise BookmarkError("Stored bookmark state is invalid") from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)

        if (
            not isinstance(payload, dict)
            or set(payload) != {"version", "bookmarks"}
            or type(payload.get("version")) is not int
            or payload.get("version") != 1
            or not isinstance(payload.get("bookmarks"), list)
            or len(payload["bookmarks"]) > MAX_BOOKMARKS
        ):
            raise BookmarkError("Stored bookmark state has an unsupported schema")

        bookmarks: list[Bookmark] = []
        seen_ids: set[str] = set()
        required = {
            "bookmark_id", "telegram_user_id", "url",
            "title", "tags", "created_at",
        }
        for item in payload["bookmarks"]:
            if not isinstance(item, dict) or set(item) != required:
                raise BookmarkError("Stored bookmark entry is invalid")
            try:
                bookmark_id = str(UUID(item["bookmark_id"]))
            except (ValueError, TypeError, AttributeError) as exc:
                raise BookmarkError("Stored bookmark ID is invalid") from exc
            owner_id = item["telegram_user_id"]
            url = item["url"]
            title = item["title"]
            raw_tags = item["tags"]
            created_at = item["created_at"]
            if (
                bookmark_id != item["bookmark_id"]
                or bookmark_id in seen_ids
                or isinstance(owner_id, bool)
                or not isinstance(owner_id, int)
                or not 1 <= owner_id <= MAX_OWNER_ID
                or not isinstance(url, str)
                or not isinstance(title, str)
                or not isinstance(raw_tags, list)
                or isinstance(created_at, bool)
                or not isinstance(created_at, int)
                or created_at <= 0
            ):
                raise BookmarkError("Stored bookmark failed validation")
            try:
                canonical_url = self._validate_url(url)
                canonical_title = self._validate_title(title)
                tags = self._validate_tags(raw_tags)
            except ValueError as exc:
                raise BookmarkError("Stored bookmark content failed validation") from exc
            if canonical_url != url or canonical_title != title:
                raise BookmarkError("Stored bookmark content is not canonical")
            seen_ids.add(bookmark_id)
            bookmarks.append(
                Bookmark(
                    bookmark_id=bookmark_id,
                    telegram_user_id=owner_id,
                    url=url,
                    title=title,
                    tags=tags,
                    created_at=created_at,
                )
            )
        self._bookmarks = bookmarks
        return tuple(bookmarks)

    def add(
        self,
        telegram_user_id: int,
        url: str,
        tags: list[str] | tuple[str, ...],
        *,
        title: str | None = None,
        now: int | None = None,
    ) -> tuple[Bookmark, bool]:
        self._validate_owner_id(telegram_user_id)
        canonical_url = self._validate_url(url)
        canonical_tags = self._validate_tags(tags)
        parsed = urlsplit(canonical_url)
        canonical_title = self._validate_title(
            title if title is not None else (parsed.hostname or canonical_url)
        )
        created = int(time.time()) if now is None else now
        self._validate_timestamp(created)
        bookmarks = self._ensure_loaded()

        for item in bookmarks:
            if item.telegram_user_id == telegram_user_id and item.url == canonical_url:
                return item, False
        if len(bookmarks) >= MAX_BOOKMARKS:
            raise BookmarkError("Bookmark storage limit has been reached")

        item = Bookmark(
            bookmark_id=str(uuid4()),
            telegram_user_id=telegram_user_id,
            url=canonical_url,
            title=canonical_title,
            tags=canonical_tags,
            created_at=created,
        )
        self._replace(bookmarks + [item])
        return item, True

    def list_for_user(
        self,
        telegram_user_id: int,
        *,
        tag: str | None = None,
    ) -> tuple[Bookmark, ...]:
        self._validate_owner_id(telegram_user_id)
        selected_tag = self._validate_tag(tag) if tag is not None else None
        items = [
            item for item in self._ensure_loaded()
            if item.telegram_user_id == telegram_user_id
            and (selected_tag is None or selected_tag in item.tags)
        ]
        return tuple(sorted(items, key=lambda item: (item.created_at, item.bookmark_id), reverse=True))

    def search_for_user(
        self,
        telegram_user_id: int,
        query: str,
    ) -> tuple[Bookmark, ...]:
        self._validate_owner_id(telegram_user_id)
        if (
            not isinstance(query, str)
            or not query.strip()
            or len(query) > 200
            or any(ord(character) < 0x20 or ord(character) == 0x7F for character in query)
        ):
            raise ValueError("Bookmark search query is invalid")
        needle = query.strip().casefold()
        matches = []
        for item in self._ensure_loaded():
            if item.telegram_user_id != telegram_user_id:
                continue
            haystack = " ".join((item.title, item.url, *item.tags)).casefold()
            if needle in haystack:
                matches.append(item)
        return tuple(sorted(matches, key=lambda item: (item.created_at, item.bookmark_id), reverse=True))

    def delete(self, telegram_user_id: int, bookmark_id: str) -> bool:
        self._validate_owner_id(telegram_user_id)
        try:
            canonical_id = str(UUID(bookmark_id))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("Bookmark ID must be a UUID") from exc
        if canonical_id != bookmark_id:
            raise ValueError("Bookmark ID must be a canonical UUID")
        bookmarks = self._ensure_loaded()
        updated = [
            item for item in bookmarks
            if not (
                item.bookmark_id == canonical_id
                and item.telegram_user_id == telegram_user_id
            )
        ]
        if len(updated) == len(bookmarks):
            return False
        self._replace(updated)
        return True

    def _ensure_loaded(self) -> list[Bookmark]:
        if self._bookmarks is None:
            self.load()
        return self._bookmarks if self._bookmarks is not None else []

    def _replace(self, bookmarks: list[Bookmark]) -> None:
        previous = self._bookmarks
        self._bookmarks = bookmarks
        try:
            self._save()
        except BookmarkError:
            self._bookmarks = previous
            raise

    def _save(self) -> None:
        temporary_path: str | None = None
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            payload = {
                "version": 1,
                "bookmarks": [
                    {
                        "bookmark_id": item.bookmark_id,
                        "telegram_user_id": item.telegram_user_id,
                        "url": item.url,
                        "title": item.title,
                        "tags": list(item.tags),
                        "created_at": item.created_at,
                    }
                    for item in self._ensure_loaded()
                ],
            }
            raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
            if len(raw.encode("utf-8")) > MAX_BOOKMARK_BYTES:
                raise BookmarkError("Bookmark state exceeds its size limit")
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
        except BookmarkError:
            raise
        except (OSError, UnicodeError) as exc:
            raise BookmarkError("Could not persist bookmark state") from exc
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
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError("Bookmark timestamp must be a positive integer")

    @staticmethod
    def _validate_url(value: str) -> str:
        if (
            not isinstance(value, str)
            or not 1 <= len(value) <= MAX_URL_LENGTH
            or value != value.strip()
            or any(character.isspace() or ord(character) < 0x20 or ord(character) == 0x7F for character in value)
        ):
            raise ValueError("Bookmark URL is invalid")
        try:
            parsed = urlsplit(value)
            port = parsed.port
        except ValueError as exc:
            raise ValueError("Bookmark URL authority is invalid") from exc
        if (
            parsed.scheme.lower() not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or (port is not None and not 1 <= port <= 65535)
        ):
            raise ValueError("Only absolute HTTP(S) URLs without embedded credentials are supported")
        return value

    @staticmethod
    def _validate_title(value: str) -> str:
        if (
            not isinstance(value, str)
            or not 1 <= len(value) <= MAX_TITLE_LENGTH
            or value != value.strip()
            or any(ord(character) < 0x20 or ord(character) == 0x7F for character in value)
        ):
            raise ValueError("Bookmark title is invalid")
        return value

    @staticmethod
    def _validate_tag(value: str) -> str:
        if (
            not isinstance(value, str)
            or not 1 <= len(value) <= MAX_TAG_LENGTH
            or value != value.strip()
            or not all(character.isalnum() or character in "._-" for character in value)
        ):
            raise ValueError("Bookmark tag is invalid")
        return value.casefold()

    @classmethod
    def _validate_tags(cls, values: list[str] | tuple[str, ...]) -> tuple[str, ...]:
        if not isinstance(values, (list, tuple)) or not 1 <= len(values) <= MAX_TAGS:
            raise ValueError("Bookmark tags must contain 1 to 12 entries")
        tags = tuple(cls._validate_tag(value) for value in values)
        if len(set(tags)) != len(tags):
            raise ValueError("Bookmark tags cannot be duplicated")
        return tags


def handle_bookmark_command(
    store: BookmarkStore,
    telegram_user_id: int,
    text: str,
    *,
    now: int | None = None,
) -> str:
    """Handle owner-only bookmark commands; never retrieve or preview stored URLs."""
    if not isinstance(text, str):
        return "متن فرمان نشانک معتبر نیست."
    parts = text.strip().split(maxsplit=2)
    if not parts or parts[0].split("@", 1)[0].lower() != "/bookmark":
        return "فرمان نشانک معتبر نیست."
    action = parts[1].lower() if len(parts) > 1 else "help"
    argument = parts[2].strip() if len(parts) > 2 else ""

    if action == "help":
        return (
            "مدیریت نشانک‌ها\n"
            "/bookmark add TAG1,TAG2 | URL | [TITLE] — ذخیره لینک با برچسب\n"
            "/bookmark list [TAG] — فهرست لینک‌ها\n"
            "/bookmark search TEXT — جست‌وجوی لینک‌ها\n"
            "/bookmark delete BOOKMARK_ID — حذف لینک"
        )
    if action == "add":
        segments = [segment.strip() for segment in argument.split("|", 2)]
        if len(segments) not in {2, 3}:
            return "روش استفاده: /bookmark add TAG1,TAG2 | URL | [TITLE]"
        raw_tags, url = segments[0], segments[1]
        title = segments[2] if len(segments) == 3 and segments[2] else None
        try:
            tags = [tag.strip() for tag in raw_tags.split(",")]
            item, created = store.add(telegram_user_id, url, tags, title=title, now=now)
        except (BookmarkError, ValueError):
            return "نشانک ذخیره نشد؛ URL، عنوان و برچسب‌ها را بررسی کن."
        state = "نشانک ذخیره شد." if created else "این لینک از قبل در نشانک‌ها وجود دارد."
        return (
            f"{state}\n"
            f"عنوان: {item.title}\n"
            f"برچسب‌ها: {', '.join(item.tags)}\n"
            f"شناسه: {item.bookmark_id}"
        )
    if action == "list":
        if not argument:
            selected_tag = None
        else:
            try:
                selected_tag = BookmarkStore._validate_tag(argument)
            except ValueError:
                return "برچسب فیلتر معتبر نیست."
        try:
            items = store.list_for_user(telegram_user_id, tag=selected_tag)
        except (BookmarkError, ValueError):
            return "فهرست نشانک‌ها در دسترس نیست."
        return _format_bookmarks(items)
    if action == "search":
        if not argument:
            return "روش استفاده: /bookmark search عبارت"
        try:
            items = store.search_for_user(telegram_user_id, argument)
        except ValueError:
            return "عبارت جست‌وجو معتبر نیست."
        except BookmarkError:
            return "جست‌وجوی نشانک‌ها به دلیل خطای ذخیره‌سازی در دسترس نیست."
        return _format_bookmarks(items)
    if action == "delete":
        if not argument:
            return "روش استفاده: /bookmark delete BOOKMARK_ID"
        try:
            removed = store.delete(telegram_user_id, argument)
        except ValueError:
            return "شناسه نشانک معتبر نیست."
        except BookmarkError:
            return "حذف نشانک ذخیره نشد؛ وضعیت تغییری نکرد."
        return "نشانک حذف شد." if removed else "نشانک پیدا نشد یا متعلق به این حساب نیست."
    return "عملیات نامعتبر است؛ از add، list، search یا delete استفاده کن."


def _format_bookmarks(items: tuple[Bookmark, ...]) -> str:
    if not items:
        return "نشانکی در این فهرست پیدا نشد."
    lines = [f"نشانک‌ها: {len(items)} مورد"]
    for item in items[:20]:
        lines.append(
            f"\n{item.title}\n{item.url}\n"
            f"برچسب‌ها: {', '.join(item.tags)}\n"
            f"شناسه حذف: {item.bookmark_id}"
        )
    if len(items) > 20:
        lines.append(f"\nنمایش ۲۰ مورد از {len(items)} مورد؛ برای جست‌وجو از /bookmark search استفاده کن.")
    return "\n".join(lines)
