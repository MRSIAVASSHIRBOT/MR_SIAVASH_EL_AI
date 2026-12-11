"""Encrypted, owner-separated local file shelf for explicitly saved Telegram attachments."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import stat
import tempfile
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from uuid import uuid4

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from el_ai.integrations.secrets import KeyringCredentialStore, SecretStoreError
from el_ai.telegram.file_processing import identify_attachment

KEYRING_ENTRY = "telegram-file-shelf-v1"
MAX_FILE_BYTES = 20_000_000
MAX_TOTAL_BYTES = 500_000_000
MAX_ITEMS = 500
MAX_INDEX_BYTES = 2_500_000
MAX_TAGS = 8
INDEX_MAGIC = b"ELAI-FILE-SHELF-INDEX:v1\n"
INDEX_AAD = b"ELAI-FILE-SHELF-INDEX:v1"
_EXTENSIONS = {
    "pdf": ".pdf", "zip": ".zip", "png": ".png", "jpeg": ".jpg",
    "gif": ".gif", "webp": ".webp", "wav": ".wav", "flac": ".flac",
    "ogg": ".ogg", "mp3": ".mp3", "m4a": ".m4a", "text": ".txt",
}
_MIME = {
    "pdf": "application/pdf", "zip": "application/zip", "png": "image/png",
    "jpeg": "image/jpeg", "gif": "image/gif", "webp": "image/webp",
    "wav": "audio/wav", "flac": "audio/flac", "ogg": "audio/ogg",
    "mp3": "audio/mpeg", "m4a": "audio/mp4", "text": "text/plain",
}


class FileShelfError(RuntimeError):
    """Raised when the private file shelf is invalid or unavailable."""


@dataclass(frozen=True, slots=True)
class FileShelfItem:
    file_id: str
    owner_id: int
    title: str
    tags: tuple[str, ...]
    filename: str
    kind: str
    mime_type: str
    size_bytes: int
    sha256: str
    created_at: int

    @property
    def output_filename(self) -> str:
        stem = self.filename.rsplit(".", 1)[0] if "." in self.filename else self.filename
        return stem + _EXTENSIONS[self.kind]


def _owner_id(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 9_223_372_036_854_775_807:
        raise ValueError("Owner identity is invalid")
    return value


def _title(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("A title is required")
    result = unicodedata.normalize("NFC", value).strip()
    if not result or len(result) > 120 or any(ord(c) < 32 or ord(c) == 127 for c in result):
        raise ValueError("Title is empty, too long or contains control characters")
    return result


def _tags(values: object) -> tuple[str, ...]:
    if not isinstance(values, (list, tuple)) or len(values) > MAX_TAGS:
        raise ValueError("At most eight file tags are supported")
    result: list[str] = []
    for value in values:
        if not isinstance(value, str):
            raise ValueError("Tags must be text")
        tag = unicodedata.normalize("NFC", value).strip().casefold()
        if not tag or len(tag) > 32 or re.fullmatch(r"[\w-]+", tag, re.UNICODE) is None:
            raise ValueError("A file tag is invalid")
        if tag in result:
            raise ValueError("File tags must be unique")
        result.append(tag)
    return tuple(result)


def _filename(value: object, kind: str) -> str:
    raw = value if isinstance(value, str) else "file"
    raw = unicodedata.normalize("NFC", raw).replace("\\", "/").split("/")[-1].strip()
    raw = "".join(c for c in raw if ord(c) >= 32 and ord(c) != 127)
    if not raw or raw in {".", ".."}:
        raw = "file"
    stem = raw.rsplit(".", 1)[0] if "." in raw else raw
    stem = stem.strip(" .")[:120] or "file"
    return stem + _EXTENSIONS[kind]


def _key_from_keyring() -> bytes:
    try:
        import base64

        store = KeyringCredentialStore()
        record = store.load(KEYRING_ENTRY)
        if record is None:
            key = secrets.token_bytes(32)
            encoded = base64.urlsafe_b64encode(key).decode("ascii")
            store.save(KEYRING_ENTRY, {"key": encoded})
            verified = store.load(KEYRING_ENTRY)
            if not isinstance(verified, dict) or verified.get("key") != encoded:
                raise FileShelfError("OS keyring read-back verification failed")
            return key
        encoded = record.get("key") if isinstance(record, dict) else None
        if not isinstance(encoded, str):
            raise FileShelfError("OS keyring file-shelf key is invalid")
        key = base64.urlsafe_b64decode(encoded.encode("ascii"))
        if len(key) != 32:
            raise FileShelfError("OS keyring file-shelf key is invalid")
        return key
    except SecretStoreError:
        raise FileShelfError("Trusted operating-system keyring is unavailable") from None
    except (ValueError, UnicodeError):
        raise FileShelfError("OS keyring file-shelf key is invalid") from None


def parse_shelf_save_caption(caption: object) -> tuple[tuple[str, ...], str] | None:
    """Parse /shelf save tag1,tag2 | title from an explicitly sent attachment."""
    if not isinstance(caption, str):
        return None
    match = re.match(
        r"^/shelf(?:@[A-Za-z0-9_]{5,32})?\s+save\s+(.+)$",
        caption.strip(), re.IGNORECASE | re.DOTALL,
    )
    if not match:
        return None
    body = match.group(1).strip()
    if "|" not in body:
        raise ValueError("روش ذخیره: /shelf save برچسب۱,برچسب۲ | عنوان")
    raw_tags, raw_title = body.split("|", 1)
    tags = tuple(item.strip() for item in raw_tags.split(",") if item.strip())
    return _tags(tags), _title(raw_title)


def parse_shelf_command(text: object) -> tuple[str, str]:
    if not isinstance(text, str):
        return "help", ""
    parts = text.strip().split(maxsplit=2)
    if not parts or parts[0].split("@", 1)[0].lower() != "/shelf":
        return "help", ""
    action = parts[1].lower() if len(parts) > 1 else "list"
    argument = parts[2].strip() if len(parts) > 2 else ""
    if action in {"list", "help"} and not argument:
        return action, ""
    if action in {"search", "get", "delete"} and argument:
        return action, argument
    return "help", ""


class FileShelfStore:
    """Encrypted, owner-separated storage; no arbitrary filesystem path is accepted."""

    def __init__(self, root: Path, *, key_provider: Callable[[], bytes] | None = None) -> None:
        key = key_provider() if key_provider else _key_from_keyring()
        if not isinstance(key, bytes) or len(key) != 32:
            raise FileShelfError("File shelf encryption key must contain 32 bytes")
        self._aes = AESGCM(key)
        self.root = Path(root)
        self._blobs = self.root / "blobs"
        self._index = self.root / "index.json"
        self._items: dict[str, FileShelfItem] = {}
        self.load()

    def _directories(self) -> None:
        try:
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
            if self.root.is_symlink() or not self.root.is_dir():
                raise FileShelfError("File shelf root must be a real directory")
            self._blobs.mkdir(exist_ok=True, mode=0o700)
            if self._blobs.is_symlink() or not self._blobs.is_dir():
                raise FileShelfError("File shelf blob path must be a real directory")
            if os.name == "posix":
                os.chmod(self.root, 0o700)
                os.chmod(self._blobs, 0o700)
        except FileShelfError:
            raise
        except OSError:
            raise FileShelfError("File shelf directory is unavailable") from None

    def _parse_item(self, raw: object) -> FileShelfItem:
        expected = {"file_id", "owner_id", "title", "tags", "filename", "kind", "mime_type", "size_bytes", "sha256", "created_at"}
        if not isinstance(raw, dict) or set(raw) != expected:
            raise ValueError("Invalid file shelf entry")
        file_id, kind = raw["file_id"], raw["kind"]
        if not isinstance(file_id, str) or re.fullmatch(r"[a-f0-9]{32}", file_id) is None:
            raise ValueError("Invalid file ID")
        if not isinstance(kind, str) or kind not in _EXTENSIONS or raw["mime_type"] != _MIME[kind]:
            raise ValueError("Invalid file kind")
        size, created_at, digest = raw["size_bytes"], raw["created_at"], raw["sha256"]
        if type(size) is not int or not 1 <= size <= MAX_FILE_BYTES:
            raise ValueError("Invalid file size")
        if type(created_at) is not int or created_at < 1:
            raise ValueError("Invalid file timestamp")
        if not isinstance(digest, str) or re.fullmatch(r"[a-f0-9]{64}", digest) is None:
            raise ValueError("Invalid file digest")
        return FileShelfItem(
            file_id, _owner_id(raw["owner_id"]), _title(raw["title"]), _tags(raw["tags"]),
            _filename(raw["filename"], kind), kind, _MIME[kind], size, digest, created_at,
        )

    def load(self) -> tuple[FileShelfItem, ...]:
        self._directories()
        if not self._index.exists():
            if self._index.is_symlink():
                raise FileShelfError("File shelf index cannot be a symbolic link")
            self._items = {}
            return ()
        try:
            info = self._index.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_INDEX_BYTES:
                raise FileShelfError("File shelf index is not a bounded regular file")
            stored = self._index.read_bytes()
            if not stored.startswith(INDEX_MAGIC) or len(stored) < len(INDEX_MAGIC) + 12 + 16:
                raise FileShelfError("File shelf index is not encrypted or is truncated")
            nonce_start = len(INDEX_MAGIC)
            nonce = stored[nonce_start:nonce_start + 12]
            try:
                plaintext = self._aes.decrypt(nonce, stored[nonce_start + 12:], INDEX_AAD)
            except Exception:
                raise FileShelfError("File shelf index authentication failed") from None
            raw = json.loads(plaintext.decode("utf-8"))
            if not isinstance(raw, dict) or set(raw) != {"version", "items"} or raw["version"] != 1 or not isinstance(raw["items"], list) or len(raw["items"]) > MAX_ITEMS:
                raise FileShelfError("File shelf index has an invalid format")
            items = [self._parse_item(entry) for entry in raw["items"]]
            if len({item.file_id for item in items}) != len(items) or sum(item.size_bytes for item in items) > MAX_TOTAL_BYTES:
                raise FileShelfError("File shelf index contains duplicate IDs or exceeds storage limits")
            self._items = {item.file_id: item for item in items}
            return self.list_for_owner(None, limit=MAX_ITEMS)
        except FileShelfError:
            raise
        except (OSError, UnicodeError, ValueError, TypeError):
            raise FileShelfError("File shelf index is corrupt or inaccessible") from None

    def _write_index(self, items: dict[str, FileShelfItem]) -> None:
        payload = json.dumps(
            {"version": 1, "items": [
                {"file_id": x.file_id, "owner_id": x.owner_id, "title": x.title,
                 "tags": list(x.tags), "filename": x.filename, "kind": x.kind,
                 "mime_type": x.mime_type, "size_bytes": x.size_bytes,
                 "sha256": x.sha256, "created_at": x.created_at}
                for x in sorted(items.values(), key=lambda y: (y.created_at, y.file_id), reverse=True)
            ]},
            ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")
        nonce = secrets.token_bytes(12)
        encrypted_payload = INDEX_MAGIC + nonce + self._aes.encrypt(nonce, payload, INDEX_AAD)
        if len(encrypted_payload) > MAX_INDEX_BYTES:
            raise FileShelfError("File shelf index exceeds its size limit")
        fd, temporary = -1, None
        try:
            fd, temporary = tempfile.mkstemp(prefix=".index-", suffix=".tmp", dir=self.root)
            if os.name == "posix":
                os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as stream:
                fd = -1
                stream.write(encrypted_payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self._index)
            temporary = None
            if os.name == "posix":
                os.chmod(self._index, 0o600)
        except OSError:
            raise FileShelfError("File shelf index could not be saved") from None
        finally:
            if fd >= 0:
                os.close(fd)
            if temporary:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass

    def save(self, owner_id: int, payload: bytes, *, filename: str = "file",
             title: str | None = None, tags: tuple[str, ...] | list[str] = (),
             now: int | None = None) -> tuple[FileShelfItem, bool]:
        owner = _owner_id(owner_id)
        if not isinstance(payload, bytes) or not 1 <= len(payload) <= MAX_FILE_BYTES:
            raise FileShelfError("File is empty or exceeds the 20 MB limit")
        kind = identify_attachment(payload)
        if kind not in _EXTENSIONS:
            raise FileShelfError("File type is not supported by the safe local shelf")
        normalized_tags = _tags(tags)
        normalized_title = _title(title if title is not None else (Path(filename).stem or "فایل"))
        normalized_filename = _filename(filename, kind)
        digest = hashlib.sha256(payload).hexdigest()
        for item in self._items.values():
            if item.owner_id == owner and item.sha256 == digest:
                return item, False
        if len(self._items) >= MAX_ITEMS or sum(x.size_bytes for x in self._items.values()) + len(payload) > MAX_TOTAL_BYTES:
            raise FileShelfError("File shelf storage limit has been reached")
        file_id = uuid4().hex
        item = FileShelfItem(file_id, owner, normalized_title, normalized_tags, normalized_filename,
                             kind, _MIME[kind], len(payload), digest, now if now is not None else int(time.time()))
        nonce = secrets.token_bytes(12)
        aad = f"ELAI-FILE-SHELF:v1:{owner}:{file_id}".encode("ascii")
        encrypted = nonce + self._aes.encrypt(nonce, payload, aad)
        blob = self._blobs / (file_id + ".bin")
        try:
            with blob.open("xb") as stream:
                if os.name == "posix":
                    os.chmod(blob, 0o600)
                stream.write(encrypted)
                stream.flush()
                os.fsync(stream.fileno())
        except OSError:
            raise FileShelfError("Encrypted file could not be written") from None
        updated = {**self._items, file_id: item}
        try:
            self._write_index(updated)
        except FileShelfError:
            try:
                blob.unlink()
            except OSError:
                pass
            raise
        self._items = updated
        return item, True

    def list_for_owner(self, owner_id: int | None, *, limit: int = 20) -> tuple[FileShelfItem, ...]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_ITEMS:
            raise ValueError("File shelf list limit is invalid")
        owner = _owner_id(owner_id) if owner_id is not None else None
        items = [x for x in self._items.values() if owner is None or x.owner_id == owner]
        items.sort(key=lambda x: (x.created_at, x.file_id), reverse=True)
        return tuple(items[:limit])

    def search_for_owner(self, owner_id: int, query: str, *, limit: int = 20) -> tuple[FileShelfItem, ...]:
        owner = _owner_id(owner_id)
        if not isinstance(query, str) or not query.strip() or len(query) > 100:
            raise ValueError("File search query is invalid")
        needle = unicodedata.normalize("NFC", query).casefold()
        items = [
            x for x in self._items.values()
            if x.owner_id == owner and needle in " ".join((x.title, x.filename, x.kind, *x.tags)).casefold()
        ]
        items.sort(key=lambda x: (x.created_at, x.file_id), reverse=True)
        return tuple(items[:limit])

    def read_for_owner(self, owner_id: int, file_id: str) -> tuple[bytes, FileShelfItem] | None:
        owner = _owner_id(owner_id)
        if not isinstance(file_id, str) or re.fullmatch(r"[a-f0-9]{32}", file_id) is None:
            return None
        item = self._items.get(file_id)
        if item is None or item.owner_id != owner:
            return None
        blob = self._blobs / (file_id + ".bin")
        try:
            info = blob.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE_BYTES + 64:
                raise FileShelfError("Encrypted file is not a bounded regular file")
            stored = blob.read_bytes()
            if len(stored) < 13:
                raise FileShelfError("Encrypted file is truncated")
            aad = f"ELAI-FILE-SHELF:v1:{owner}:{file_id}".encode("ascii")
            payload = self._aes.decrypt(stored[:12], stored[12:], aad)
        except FileShelfError:
            raise
        except Exception:
            raise FileShelfError("Encrypted file could not be verified") from None
        if len(payload) != item.size_bytes or not secrets.compare_digest(hashlib.sha256(payload).hexdigest(), item.sha256):
            raise FileShelfError("Encrypted file integrity verification failed")
        return payload, item

    def delete_for_owner(self, owner_id: int, file_id: str) -> bool:
        owner = _owner_id(owner_id)
        item = self._items.get(file_id) if isinstance(file_id, str) else None
        if item is None or item.owner_id != owner:
            return False
        updated = {k: v for k, v in self._items.items() if k != file_id}
        self._write_index(updated)
        self._items = updated
        blob = self._blobs / (file_id + ".bin")
        try:
            if blob.is_symlink():
                raise FileShelfError("Encrypted file cannot be a symbolic link")
            blob.unlink(missing_ok=True)
        except OSError:
            raise FileShelfError("File record was removed but encrypted blob cleanup failed") from None
        return True

    def total_bytes_for_owner(self, owner_id: int) -> int:
        owner = _owner_id(owner_id)
        return sum(x.size_bytes for x in self._items.values() if x.owner_id == owner)


def format_file_shelf_entries(items: tuple[FileShelfItem, ...]) -> str:
    if not items:
        return "کتابخانه فایل خالی است. برای ذخیره یک فایل با کپشن زیر بفرست:\n/shelf save برچسب۱,برچسب۲ | عنوان"
    lines = ["کتابخانه فایل خصوصی · فقط فرادادهٔ فایل‌ها نمایش داده می‌شود"]
    for item in items:
        tags = ", ".join(item.tags) if item.tags else "بدون برچسب"
        lines.append(
            f"• {item.title} · {item.kind} · {item.size_bytes / 1_000_000:.2f} MB\n"
            f"  ID: {item.file_id}\n  برچسب‌ها: {tags}"
        )
    lines.append("جست‌وجو: /shelf search عبارت | دریافت: /shelf get ID | حذف: /shelf delete ID")
    return "\n".join(lines)
