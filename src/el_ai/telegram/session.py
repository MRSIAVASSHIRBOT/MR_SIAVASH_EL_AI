"""Encrypted, privacy-minimized Telegram conversation session storage.

Only user/assistant text is retained. Telegram identifiers are represented by a
keyed digest, and message payloads are authenticated-encrypted at rest.
"""
from __future__ import annotations
import hashlib
import hmac
import json
import math
import os
import sqlite3
import stat
import time
from pathlib import Path
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

class SessionStoreError(RuntimeError):
    """Session state cannot be read or trusted."""

class SessionStore:
    """SQLite-backed encrypted sessions with strict scope isolation and TTL."""
    MAX_MESSAGES = 40
    MAX_CONTENT_CHARS = 8_000
    MAX_SESSION_BYTES = 512 * 1024
    DEFAULT_TTL_SECONDS = 24 * 60 * 60
    MAX_TTL_SECONDS = 30 * 24 * 60 * 60
    SERVICE_NAME = b"MR_SIAVASH_EL_AI:telegram-session:v2"

    def __init__(self, path: Path, encryption_key: bytes, *, ttl_seconds: int = DEFAULT_TTL_SECONDS, clock=time.time) -> None:
        if not isinstance(encryption_key, bytes) or len(encryption_key) != 32:
            raise SessionStoreError("Session encryption key must be exactly 32 bytes")
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int) or not 60 <= ttl_seconds <= self.MAX_TTL_SECONDS:
            raise SessionStoreError("Session TTL must be between 60 seconds and 30 days")
        self._path = Path(path)
        self._key = encryption_key
        self._aesgcm = AESGCM(encryption_key)
        self._ttl = ttl_seconds
        self._clock = clock

    def _now(self) -> float:
        try:
            now = float(self._clock())
        except (TypeError, ValueError, OverflowError) as exc:
            raise SessionStoreError(
                "Session clock returned an invalid timestamp"
            ) from exc
        if not math.isfinite(now):
            raise SessionStoreError("Session clock returned an invalid timestamp")
        return now

    def _scope_digest(self, user_id: int, chat_id: int, thread_id: int | None) -> str:
        for value, label in ((user_id, "user"), (chat_id, "chat")):
            if isinstance(value, bool) or not isinstance(value, int) or value == 0:
                raise ValueError(f"Telegram {label} ID is invalid")
        if thread_id is not None and (isinstance(thread_id, bool) or not isinstance(thread_id, int) or thread_id <= 0):
            raise ValueError("Telegram message thread ID is invalid")
        raw = json.dumps([user_id, chat_id, thread_id], separators=(",", ":")).encode("ascii")
        return hmac.new(self._key, self.SERVICE_NAME + b":scope:" + raw, hashlib.sha256).hexdigest()

    def _connect(self) -> sqlite3.Connection:
        try:
            if self._path.is_symlink():
                raise SessionStoreError("Session database must not be a symlink")
            db = sqlite3.connect(self._path, timeout=5, isolation_level=None)
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA busy_timeout = 5000")
            db.execute("PRAGMA foreign_keys = ON")
            return db
        except SessionStoreError:
            raise
        except sqlite3.Error as exc:
            raise SessionStoreError("Could not open encrypted session database") from exc

    def initialize(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            if self._path.is_symlink():
                raise SessionStoreError("Session database must not be a symlink")
            if os.name != "nt":
                flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
                if hasattr(os, "O_NOFOLLOW"):
                    flags |= os.O_NOFOLLOW
                try:
                    fd = os.open(self._path, flags, 0o600)
                except FileExistsError:
                    pass
                else:
                    os.close(fd)
            db = self._connect()
            try:
                if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise SessionStoreError("Session database integrity check failed")
                version = db.execute("PRAGMA user_version").fetchone()[0]
                if version not in (0, 1, 2):
                    raise SessionStoreError("Session database version is unsupported")
                db.executescript("""
                    CREATE TABLE IF NOT EXISTS sessions (
                        scope_digest TEXT PRIMARY KEY,
                        nonce BLOB NOT NULL,
                        encrypted_messages BLOB NOT NULL,
                        message_count INTEGER NOT NULL,
                        updated_at REAL NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_sessions_updated ON sessions(updated_at);
                """)
                if version == 1:
                    # Legacy rows did not authenticate updated_at. Preserve no
                    # session whose retention deadline cannot be verified.
                    db.execute("DELETE FROM sessions")
                db.execute("PRAGMA user_version = 2")
            finally:
                db.close()
            if os.name != "nt":
                os.chmod(self._path, stat.S_IRUSR | stat.S_IWUSR)
        except SessionStoreError:
            raise
        except (OSError, sqlite3.Error) as exc:
            raise SessionStoreError("Session database initialization failed") from exc

    def _aad(self, scope_digest: str, updated_at: float) -> bytes:
        if (
            isinstance(updated_at, bool)
            or not isinstance(updated_at, (int, float))
            or not math.isfinite(float(updated_at))
        ):
            raise ValueError("Session update timestamp is invalid")
        timestamp = float(updated_at).hex().encode("ascii")
        return (
            self.SERVICE_NAME
            + b":"
            + scope_digest.encode("ascii")
            + b":updated-at:"
            + timestamp
        )

    def _decode(self, row: sqlite3.Row, scope_digest: str) -> list[dict[str, str]]:
        try:
            raw = self._aesgcm.decrypt(bytes(row["nonce"]), bytes(row["encrypted_messages"]), self._aad(scope_digest, row["updated_at"]))
            messages = json.loads(raw.decode("utf-8"))
            if not isinstance(messages, list) or len(messages) != row["message_count"]:
                raise ValueError("invalid message collection")
            for message in messages:
                if not isinstance(message, dict) or set(message) != {"role", "content"} or message["role"] not in {"user", "assistant"} or not isinstance(message["content"], str):
                    raise ValueError("invalid message record")
            return messages
        except Exception as exc:
            raise SessionStoreError("Encrypted session data failed authentication or validation") from exc

    def _write(self, db: sqlite3.Connection, scope: str, messages: list[dict[str, str]], now: float) -> None:
        raw = json.dumps(messages, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(raw) > self.MAX_SESSION_BYTES:
            raise SessionStoreError("Session exceeds the maximum encrypted payload size")
        nonce = os.urandom(12)
        encrypted = self._aesgcm.encrypt(nonce, raw, self._aad(scope, now))
        db.execute(
            """INSERT INTO sessions(scope_digest, nonce, encrypted_messages, message_count, updated_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(scope_digest) DO UPDATE SET nonce=excluded.nonce,
                 encrypted_messages=excluded.encrypted_messages,
                 message_count=excluded.message_count, updated_at=excluded.updated_at""",
            (scope, nonce, encrypted, len(messages), now),
        )

    def append(self, user_id: int, chat_id: int, role: str, content: str, *, thread_id: int | None = None) -> None:
        if role not in {"user", "assistant"}:
            raise ValueError("Only user and assistant messages may be retained")
        if not isinstance(content, str) or not content.strip() or len(content) > self.MAX_CONTENT_CHARS:
            raise ValueError("Session message content must contain 1 to 8000 characters")
        scope = self._scope_digest(user_id, chat_id, thread_id)
        now = self._now()
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM sessions WHERE scope_digest=?", (scope,)).fetchone()
            if row is None:
                messages = []
            else:
                messages = self._decode(row, scope)
                updated_at = row["updated_at"]
                if updated_at > now:
                    raise SessionStoreError("Session update timestamp is in the future")
                if now - updated_at > self._ttl:
                    messages = []
            messages.append({"role": role, "content": content})
            self._write(db, scope, messages[-self.MAX_MESSAGES:], now)
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def get(self, user_id: int, chat_id: int, *, thread_id: int | None = None) -> list[dict[str, str]]:
        scope = self._scope_digest(user_id, chat_id, thread_id)
        now = self._now()
        db = self._connect()
        try:
            row = db.execute("SELECT * FROM sessions WHERE scope_digest=?", (scope,)).fetchone()
            if row is None:
                return []
            messages = self._decode(row, scope)
            updated_at = row["updated_at"]
            if updated_at > now:
                raise SessionStoreError("Session update timestamp is in the future")
            if now - updated_at > self._ttl:
                db.execute("DELETE FROM sessions WHERE scope_digest=?", (scope,))
                return []
            return [dict(message) for message in messages]
        except sqlite3.Error as exc:
            raise SessionStoreError("Could not read encrypted session") from exc
        finally:
            db.close()

    def clear(self, user_id: int, chat_id: int, *, thread_id: int | None = None) -> None:
        scope = self._scope_digest(user_id, chat_id, thread_id)
        db = self._connect()
        try:
            db.execute("DELETE FROM sessions WHERE scope_digest=?", (scope,))
        except sqlite3.Error as exc:
            raise SessionStoreError("Could not clear encrypted session") from exc
        finally:
            db.close()

    def prune_expired(self) -> int:
        now = self._now()
        if not math.isfinite(now):
            raise SessionStoreError("Session clock returned an invalid timestamp")
        cutoff = now - self._ttl
        db = self._connect()
        try:
            cursor = db.execute("DELETE FROM sessions WHERE updated_at < ?", (cutoff,))
            removed = max(0, cursor.rowcount)
            future_rows = db.execute(
                """
                SELECT * FROM sessions
                WHERE typeof(updated_at) NOT IN ('integer', 'real') OR updated_at > ?
                """,
                (now,),
            ).fetchall()
            for row in future_rows:
                try:
                    self._decode(row, row["scope_digest"])
                except SessionStoreError:
                    db.execute(
                        "DELETE FROM sessions WHERE scope_digest=?",
                        (row["scope_digest"],),
                    )
                    removed += 1
                else:
                    raise SessionStoreError(
                        "Session update timestamp is in the future; clock validity is required"
                    )
            return removed
        except sqlite3.Error as exc:
            raise SessionStoreError("Could not prune expired sessions") from exc
        finally:
            db.close()
