"""Consent-based, owner-private Telegram conversation sessions."""

from __future__ import annotations

import base64
import json
import os
import stat
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Protocol
from uuid import UUID, uuid4

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAX_STATE_BYTES: Final = 1_048_576
MAX_USERS: Final = 100
MAX_SESSIONS_PER_USER: Final = 10
MAX_TURNS_PER_SESSION: Final = 40
MAX_USER_MESSAGE_LENGTH: Final = 1200
MAX_ASSISTANT_MESSAGE_LENGTH: Final = 3000
MAX_TITLE_LENGTH: Final = 80
MAX_CONTEXT_MESSAGES: Final = 8
MAX_CONTEXT_CHARS: Final = 6000
RETENTION_SECONDS: Final = 30 * 24 * 60 * 60
MAX_OWNER_ID: Final = 9_223_372_036_854_775_807
MAX_TIMESTAMP: Final = 253_402_300_799
MAX_ENVELOPE_BYTES: Final = MAX_STATE_BYTES * 2
_ENVELOPE_FORMAT: Final = "el-ai-conversation-store"
_ENVELOPE_VERSION: Final = 2
_ENVELOPE_ALGORITHM: Final = "AES-256-GCM"
_ENCRYPTION_AAD: Final = b"MR_SIAVASH_EL_AI:conversation-sessions:v2"


class ConversationError(RuntimeError):
    """Raised when conversation state is invalid or cannot be safely persisted."""


class ConversationKeyProvider(Protocol):
    """Retrieve an installation-specific key from protected operating-system storage."""

    def get_existing_key(self) -> bytes | None: ...\n\n    def get_or_create_key(self) -> bytes: ...


@dataclass(frozen=True, slots=True)
class ConversationTurn:
    update_id: int
    role: str
    content: str
    created_at: int


@dataclass(frozen=True, slots=True)
class ConversationSession:
    session_id: str
    title: str
    created_at: int
    updated_at: int
    turns: tuple[ConversationTurn, ...]


@dataclass(frozen=True, slots=True)
class ConversationUserState:
    telegram_user_id: int
    consented_at: int
    capture_enabled: bool
    active_session_id: str | None
    sessions: tuple[ConversationSession, ...]


class ConversationStore:
    """Persist bounded conversation history only after explicit user consent.

    This is a private local history/context primitive. It deliberately does not
    send history to the public Site Gateway or any model provider.
    """

    def __init__(self, path: Path, *, key_provider: ConversationKeyProvider) -> None:
        if key_provider is None:
            raise ValueError("A protected conversation-key provider is required")
        self._path = Path(path)
        self._key_provider = key_provider
        self._encryption_key: bytes | None = None
        self._users: dict[int, ConversationUserState] | None = None
        self._legacy_pending = False

    @property
    def legacy_plaintext_pending(self) -> bool:
        """Whether an existing v1 plaintext file still needs explicit owner migration."""
        return self._legacy_pending

    def load(self, *, now: int | None = None) -> tuple[ConversationUserState, ...]:
        current_time = int(time.time()) if now is None else now
        self._validate_timestamp(current_time)
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            descriptor = os.open(self._path, flags)
        except FileNotFoundError:
            self._users = {}
            self._legacy_pending = False
            return ()
        except OSError as exc:
            raise ConversationError("Could not safely open conversation state") from exc

        try:
            metadata = os.fstat(descriptor)
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_size > MAX_ENVELOPE_BYTES
            ):
                raise ConversationError("Conversation state is not a bounded regular file")
            if os.name == "posix" and metadata.st_mode & 0o077:
                raise ConversationError("Conversation state permissions are too broad")
            with os.fdopen(descriptor, "rb") as handle:
                descriptor = -1
                raw = handle.read(MAX_ENVELOPE_BYTES + 1)
            if len(raw) > MAX_ENVELOPE_BYTES:
                raise ConversationError("Conversation state exceeds its size limit")
            payload = json.loads(raw.decode("utf-8"))
        except ConversationError:
            raise
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ConversationError("Stored conversation state is invalid") from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)

        legacy_plaintext = (
            isinstance(payload, dict)
            and set(payload) == {"version", "users"}
            and type(payload.get("version")) is int
            and payload.get("version") == 1
        )
        if legacy_plaintext and len(raw) > MAX_STATE_BYTES:
            raise ConversationError("Legacy conversation state exceeds its size limit")
        if legacy_plaintext:
            self._legacy_pending = True
        else:
            payload = self._decrypt_envelope(payload)
            self._legacy_pending = False

        self._load_users_payload(payload)
        if not self._legacy_pending:
            self._prune_expired(current_time)
        return tuple(self._users[key] for key in sorted(self._users or {}))

    def _load_users_payload(self, payload: object) -> None:
        if (
            not isinstance(payload, dict)
            or set(payload) != {"version", "users"}
            or type(payload.get("version")) is not int
            or payload.get("version") != 1
            or not isinstance(payload.get("users"), list)
            or len(payload["users"]) > MAX_USERS
        ):
            raise ConversationError("Stored conversation state has an unsupported schema")

        users: dict[int, ConversationUserState] = {}
        for item in payload["users"]:
            try:
                state = self._state_from_payload(item)
            except ConversationError:
                raise
            except (TypeError, ValueError) as exc:
                raise ConversationError("Stored conversation user state is invalid") from exc
            if state.telegram_user_id in users:
                raise ConversationError("Stored conversation user is duplicated")
            users[state.telegram_user_id] = state
        self._users = users

    def _get_encryption_key(self, *, create: bool) -> bytes:
        if self._encryption_key is not None:
            return self._encryption_key
        try:
            key = (
                self._key_provider.get_or_create_key()
                if create
                else self._key_provider.get_existing_key()
            )
        except Exception as exc:
            raise ConversationError(
                "Protected conversation-key storage is unavailable"
            ) from exc
        if key is None and not create:
            raise ConversationError(
                "Protected conversation-key storage is unavailable or the existing key is missing"
            )
        if not isinstance(key, bytes) or len(key) != 32:
            raise ConversationError("Protected conversation key is invalid")
        self._encryption_key = key
        return key

    def _decrypt_envelope(self, envelope: object) -> object:
        required = {"format", "version", "algorithm", "nonce", "ciphertext"}
        if (
            not isinstance(envelope, dict)
            or set(envelope) != required
            or envelope.get("format") != _ENVELOPE_FORMAT
            or type(envelope.get("version")) is not int
            or envelope.get("version") != _ENVELOPE_VERSION
            or envelope.get("algorithm") != _ENVELOPE_ALGORITHM
            or not isinstance(envelope.get("nonce"), str)
            or not isinstance(envelope.get("ciphertext"), str)
        ):
            raise ConversationError("Stored encrypted conversation envelope is invalid")
        try:
            nonce = base64.b64decode(envelope["nonce"], validate=True)
            ciphertext = base64.b64decode(envelope["ciphertext"], validate=True)
            if len(nonce) != 12 or not 16 <= len(ciphertext) <= MAX_STATE_BYTES + 16:
                raise ValueError("encrypted conversation lengths are invalid")
            plaintext = AESGCM(self._get_encryption_key(create=False)).decrypt(
                nonce, ciphertext, _ENCRYPTION_AAD
            )
            if len(plaintext) > MAX_STATE_BYTES:
                raise ValueError("decrypted conversation state exceeds its limit")
            return json.loads(plaintext.decode("utf-8"))
        except ConversationError:
            raise
        except (ValueError, TypeError, UnicodeError, json.JSONDecodeError) as exc:
            raise ConversationError(
                "Encrypted conversation state failed authentication or validation"
            ) from exc
        except Exception as exc:
            raise ConversationError(
                "Encrypted conversation state failed authentication or validation"
            ) from exc

    def get(self, telegram_user_id: int) -> ConversationUserState | None:
        self._validate_owner_id(telegram_user_id)
        return self._ensure_loaded().get(telegram_user_id)

    def enable(self, telegram_user_id: int, *, now: int | None = None) -> ConversationUserState:
        self._validate_owner_id(telegram_user_id)
        timestamp = int(time.time()) if now is None else now
        self._validate_timestamp(timestamp)
        users = self._ensure_loaded()
        current = users.get(telegram_user_id)
        if current is None and len(users) >= MAX_USERS:
            raise ConversationError("Conversation user limit has been reached")
        if current is None:
            current = ConversationUserState(
                telegram_user_id, timestamp, True, None, ()
            )
        sessions = list(current.sessions)
        active_id = current.active_session_id
        if active_id is None or not any(item.session_id == active_id for item in sessions):
            session = self._new_session(timestamp)
            sessions.append(session)
            active_id = session.session_id
        updated = ConversationUserState(
            telegram_user_id, current.consented_at, True, active_id, tuple(sessions)
        )
        self._set_user(updated)
        return updated

    def pause(self, telegram_user_id: int) -> ConversationUserState:
        current = self._require_state(telegram_user_id)
        if not current.capture_enabled:
            return current
        updated = ConversationUserState(
            telegram_user_id,
            current.consented_at,
            False,
            current.active_session_id,
            current.sessions,
        )
        self._set_user(updated)
        return updated

    def resume(self, telegram_user_id: int, *, now: int | None = None) -> ConversationUserState:
        current = self._require_state(telegram_user_id)
        timestamp = int(time.time()) if now is None else now
        self._validate_timestamp(timestamp)
        sessions = list(current.sessions)
        active_id = current.active_session_id
        if active_id is None or not any(item.session_id == active_id for item in sessions):
            if len(sessions) >= MAX_SESSIONS_PER_USER:
                sessions = sorted(sessions, key=lambda item: item.updated_at)[1:]
            session = self._new_session(timestamp)
            sessions.append(session)
            active_id = session.session_id
        updated = ConversationUserState(
            telegram_user_id,
            current.consented_at,
            True,
            active_id,
            tuple(sessions),
        )
        self._set_user(updated)
        return updated

    def new_session(
        self,
        telegram_user_id: int,
        title: str = "گفت‌وگوی جدید",
        *,
        now: int | None = None,
    ) -> ConversationSession:
        current = self._require_state(telegram_user_id)
        if not current.capture_enabled:
            raise ValueError("Conversation capture is paused")
        clean_title = self._validate_title(title)
        timestamp = int(time.time()) if now is None else now
        self._validate_timestamp(timestamp)
        sessions = list(current.sessions)
        if len(sessions) >= MAX_SESSIONS_PER_USER:
            sessions = sorted(sessions, key=lambda item: item.updated_at)[1:]
        session = self._new_session(timestamp, title=clean_title)
        sessions.append(session)
        self._replace_sessions(current, sessions, session.session_id)
        return session

    def use_session(self, telegram_user_id: int, session_id: str) -> ConversationSession:
        current = self._require_state(telegram_user_id)
        canonical_id = self._canonical_session_id(session_id)
        session = next(
            (item for item in current.sessions if item.session_id == canonical_id),
            None,
        )
        if session is None:
            raise ValueError("Conversation session was not found")
        self._replace_sessions(current, list(current.sessions), canonical_id)
        return session

    def rename_session(self, telegram_user_id: int, title: str) -> ConversationSession:
        current = self._require_state(telegram_user_id)
        if current.active_session_id is None:
            raise ValueError("There is no active conversation session")
        clean_title = self._validate_title(title)
        sessions: list[ConversationSession] = []
        selected: ConversationSession | None = None
        for session in current.sessions:
            if session.session_id == current.active_session_id:
                selected = ConversationSession(
                    session.session_id,
                    clean_title,
                    session.created_at,
                    session.updated_at,
                    session.turns,
                )
                sessions.append(selected)
            else:
                sessions.append(session)
        if selected is None:
            raise ValueError("There is no active conversation session")
        self._replace_sessions(current, sessions, current.active_session_id)
        return selected

    def delete_session(self, telegram_user_id: int, session_id: str = "active") -> bool:
        current = self._require_state(telegram_user_id)
        target_id = (
            current.active_session_id
            if session_id == "active"
            else self._canonical_session_id(session_id)
        )
        if target_id is None:
            return False
        sessions = [item for item in current.sessions if item.session_id != target_id]
        if len(sessions) == len(current.sessions):
            return False
        new_active = current.active_session_id
        if new_active == target_id:
            if sessions:
                new_active = max(sessions, key=lambda item: item.updated_at).session_id
            elif current.capture_enabled:
                replacement = self._new_session(int(time.time()))
                sessions.append(replacement)
                new_active = replacement.session_id
            else:
                new_active = None
        self._replace_sessions(current, sessions, new_active)
        return True

    def delete_all(self, telegram_user_id: int) -> bool:
        self._validate_owner_id(telegram_user_id)
        users = self._ensure_loaded()
        if telegram_user_id not in users:
            return False
        updated = dict(users)
        del updated[telegram_user_id]
        self._replace_users(updated)
        return True

    def append_exchange(
        self,
        telegram_user_id: int,
        update_id: int,
        user_text: str,
        assistant_text: str,
        *,
        now: int | None = None,
    ) -> bool:
        current = self._require_state(telegram_user_id)
        if not current.capture_enabled or current.active_session_id is None:
            return False
        if isinstance(update_id, bool) or not isinstance(update_id, int) or update_id < 0:
            raise ValueError("Telegram update id is invalid")
        if (
            not isinstance(user_text, str)
            or not 1 <= len(user_text.strip()) <= MAX_USER_MESSAGE_LENGTH
        ):
            raise ValueError("User message length is invalid")
        if not isinstance(assistant_text, str):
            raise ValueError("Assistant response length is invalid")
        bounded_answer = assistant_text.strip()[:MAX_ASSISTANT_MESSAGE_LENGTH]
        if not bounded_answer:
            raise ValueError("Assistant response length is invalid")
        timestamp = int(time.time()) if now is None else now
        self._validate_timestamp(timestamp)

        sessions: list[ConversationSession] = []
        changed = False
        for session in current.sessions:
            if session.session_id != current.active_session_id:
                sessions.append(session)
                continue
            if any(turn.update_id == update_id for turn in session.turns):
                return False
            turns = [
                *session.turns,
                ConversationTurn(update_id, "user", user_text.strip(), timestamp),
                ConversationTurn(update_id, "assistant", bounded_answer, timestamp),
            ][-MAX_TURNS_PER_SESSION:]
            title = session.title
            if title == "گفت‌وگوی جدید":
                title = user_text.strip().splitlines()[0][:MAX_TITLE_LENGTH]
            sessions.append(
                ConversationSession(
                    session.session_id,
                    title,
                    session.created_at,
                    max(timestamp, session.updated_at),
                    tuple(turns),
                )
            )
            changed = True
        if not changed:
            return False
        self._replace_sessions(current, sessions, current.active_session_id)
        return True

    def recent_context(
        self,
        telegram_user_id: int,
        *,
        max_messages: int = MAX_CONTEXT_MESSAGES,
        max_chars: int = MAX_CONTEXT_CHARS,
    ) -> tuple[dict[str, str], ...]:
        """Return a bounded recent-history window for an explicitly authorized local caller."""
        if (
            isinstance(max_messages, bool)
            or not isinstance(max_messages, int)
            or not 1 <= max_messages <= MAX_TURNS_PER_SESSION
        ):
            raise ValueError("Context message limit is invalid")
        if (
            isinstance(max_chars, bool)
            or not isinstance(max_chars, int)
            or not 1 <= max_chars <= MAX_CONTEXT_CHARS
        ):
            raise ValueError("Context character limit is invalid")
        current = self.get(telegram_user_id)
        if current is None or current.active_session_id is None:
            return ()
        session = next(
            (item for item in current.sessions if item.session_id == current.active_session_id),
            None,
        )
        if session is None:
            return ()
        selected: list[ConversationTurn] = []
        used = 0
        for turn in reversed(session.turns):
            remaining = max_chars - used
            if remaining <= 0 or len(selected) >= max_messages:
                break
            content = turn.content
            if len(content) > remaining:
                if not selected:
                    content = content[-remaining:]
                else:
                    break
            selected.append(
                ConversationTurn(turn.update_id, turn.role, content, turn.created_at)
            )
            used += len(content)
        return tuple(
            {"role": item.role, "content": item.content}
            for item in reversed(selected)
        )

    def _ensure_loaded(self) -> dict[int, ConversationUserState]:
        if self._users is None:
            self.load()
        elif not self._legacy_pending:
            self._prune_expired(int(time.time()))
        return self._users if self._users is not None else {}

    def _prune_expired(self, current_time: int) -> None:
        if self._legacy_pending:
            return
        users = self._users if self._users is not None else {}
        updated_users = dict(users)
        changed = False
        for user_id, state in tuple(users.items()):
            retained = tuple(
                session for session in state.sessions
                if session.updated_at > current_time - RETENTION_SECONDS
            )
            if retained == state.sessions:
                continue
            active = state.active_session_id
            if active not in {session.session_id for session in retained}:
                active = retained[0].session_id if retained else None
            if state.capture_enabled and active is None:
                fresh = self._new_session(current_time)
                retained = (*retained, fresh)
                active = fresh.session_id
            updated_users[user_id] = ConversationUserState(
                user_id,
                state.consented_at,
                state.capture_enabled,
                active,
                retained,
            )
            changed = True
        if changed:
            self._replace_users(updated_users)

    def _require_state(self, telegram_user_id: int) -> ConversationUserState:
        self._validate_owner_id(telegram_user_id)
        current = self._ensure_loaded().get(telegram_user_id)
        if current is None:
            raise ValueError("Conversation sessions are not enabled")
        return current

    def _set_user(self, state: ConversationUserState) -> None:
        updated = dict(self._ensure_loaded())
        updated[state.telegram_user_id] = state
        self._replace_users(updated)

    def _replace_sessions(
        self,
        current: ConversationUserState,
        sessions: list[ConversationSession],
        active_session_id: str | None,
    ) -> None:
        updated = ConversationUserState(
            current.telegram_user_id,
            current.consented_at,
            current.capture_enabled,
            active_session_id,
            tuple(sessions),
        )
        self._set_user(updated)

    def _replace_users(self, users: dict[int, ConversationUserState]) -> None:
        if self._legacy_pending:
            raise ConversationError(
                "Legacy plaintext sessions require explicit /session encrypt-migrate CONFIRM"
            )
        previous = self._users
        self._users = users
        try:
            self._save()
        except ConversationError:
            self._users = previous
            raise

    def _payload(self) -> dict[str, object]:
        current_users = self._users if self._users is not None else {}
        return {
            "version": 1,
            "users": [
                self._state_payload(state)
                for state in sorted(
                    current_users.values(),
                    key=lambda item: item.telegram_user_id,
                )
            ],
        }

    def _write_encrypted_payload(self, payload: dict[str, object]) -> None:
        temporary_path: str | None = None
        try:
            raw = (
                json.dumps(
                    payload,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ) + "\n"
            ).encode("utf-8")
            if len(raw) > MAX_STATE_BYTES:
                raise ConversationError("Conversation state exceeds its size limit")
            nonce = os.urandom(12)
            ciphertext = AESGCM(self._get_encryption_key(create=True)).encrypt(
                nonce, raw, _ENCRYPTION_AAD
            )
            envelope = json.dumps(
                {
                    "format": _ENVELOPE_FORMAT,
                    "version": _ENVELOPE_VERSION,
                    "algorithm": _ENVELOPE_ALGORITHM,
                    "nonce": base64.b64encode(nonce).decode("ascii"),
                    "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode("ascii") + b"\n"
            if len(envelope) > MAX_ENVELOPE_BYTES:
                raise ConversationError("Encrypted conversation state exceeds its size limit")

            self._path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            descriptor, temporary_path = tempfile.mkstemp(
                prefix=f".{self._path.name}.",
                suffix=".tmp",
                dir=self._path.parent,
            )
            if hasattr(os, "fchmod"):
                os.fchmod(descriptor, 0o600)
            else:
                os.chmod(temporary_path, 0o600)
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(envelope)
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
        except ConversationError:
            raise
        except Exception as exc:
            raise ConversationError("Could not persist encrypted conversation state") from exc
        finally:
            if temporary_path is not None:
                try:
                    os.unlink(temporary_path)
                except FileNotFoundError:
                    pass

    def _save(self) -> None:
        if self._legacy_pending:
            raise ConversationError(
                "Legacy plaintext sessions require explicit /session encrypt-migrate CONFIRM"
            )
        self._write_encrypted_payload(self._payload())

    def migrate_legacy(self) -> bool:
        """Atomically replace a validated v1 plaintext file after explicit owner consent."""
        if not self._legacy_pending:
            return False
        self._write_encrypted_payload(self._payload())
        self._legacy_pending = False
        return True

    @classmethod
    def _state_from_payload(cls, item: object) -> ConversationUserState:
        required = {
            "telegram_user_id", "consented_at", "capture_enabled",
            "active_session_id", "sessions",
        }
        if not isinstance(item, dict) or set(item) != required:
            raise ConversationError("Stored conversation user state is invalid")
        user_id = item["telegram_user_id"]
        cls._validate_owner_id(user_id)
        consented_at = item["consented_at"]
        cls._validate_timestamp(consented_at)
        if type(item["capture_enabled"]) is not bool:
            raise ConversationError("Stored conversation consent state is invalid")
        raw_sessions = item["sessions"]
        if not isinstance(raw_sessions, list) or len(raw_sessions) > MAX_SESSIONS_PER_USER:
            raise ConversationError("Stored conversation session list is invalid")
        sessions = tuple(cls._session_from_payload(value) for value in raw_sessions)
        ids = [session.session_id for session in sessions]
        if len(ids) != len(set(ids)):
            raise ConversationError("Stored conversation sessions are duplicated")
        active = item["active_session_id"]
        if active is not None:
            active = cls._canonical_session_id(active)
            if active not in ids:
                raise ConversationError("Stored active conversation session is missing")
        return ConversationUserState(
            user_id, consented_at, item["capture_enabled"], active, sessions
        )

    @classmethod
    def _session_from_payload(cls, item: object) -> ConversationSession:
        required = {"session_id", "title", "created_at", "updated_at", "turns"}
        if not isinstance(item, dict) or set(item) != required:
            raise ConversationError("Stored conversation session is invalid")
        session_id = cls._canonical_session_id(item["session_id"])
        title = cls._validate_title(item["title"])
        created_at = item["created_at"]
        updated_at = item["updated_at"]
        cls._validate_timestamp(created_at)
        cls._validate_timestamp(updated_at)
        if updated_at < created_at:
            raise ConversationError("Stored conversation timestamps are inconsistent")
        raw_turns = item["turns"]
        if not isinstance(raw_turns, list) or len(raw_turns) > MAX_TURNS_PER_SESSION:
            raise ConversationError("Stored conversation turn list is invalid")
        turns: list[ConversationTurn] = []
        for turn in raw_turns:
            required_turn = {"update_id", "role", "content", "created_at"}
            if not isinstance(turn, dict) or set(turn) != required_turn:
                raise ConversationError("Stored conversation turn is invalid")
            update_id = turn["update_id"]
            role = turn["role"]
            content = turn["content"]
            timestamp = turn["created_at"]
            if isinstance(update_id, bool) or not isinstance(update_id, int) or update_id < 0:
                raise ConversationError("Stored conversation update id is invalid")
            if role not in {"user", "assistant"}:
                raise ConversationError("Stored conversation role is invalid")
            limit = (
                MAX_USER_MESSAGE_LENGTH
                if role == "user"
                else MAX_ASSISTANT_MESSAGE_LENGTH
            )
            if not isinstance(content, str) or not 1 <= len(content) <= limit:
                raise ConversationError("Stored conversation content is invalid")
            cls._validate_timestamp(timestamp)
            turns.append(ConversationTurn(update_id, role, content, timestamp))
        if len(turns) % 2:
            raise ConversationError("Stored conversation turns must contain complete exchanges")
        for index in range(0, len(turns), 2):
            first, second = turns[index:index + 2]
            if (
                first.role != "user"
                or second.role != "assistant"
                or first.update_id != second.update_id
            ):
                raise ConversationError("Stored conversation exchange ordering is invalid")
        return ConversationSession(
            session_id, title, created_at, updated_at, tuple(turns)
        )

    @staticmethod
    def _state_payload(state: ConversationUserState) -> dict[str, object]:
        return {
            "telegram_user_id": state.telegram_user_id,
            "consented_at": state.consented_at,
            "capture_enabled": state.capture_enabled,
            "active_session_id": state.active_session_id,
            "sessions": [
                {
                    "session_id": session.session_id,
                    "title": session.title,
                    "created_at": session.created_at,
                    "updated_at": session.updated_at,
                    "turns": [
                        {
                            "update_id": turn.update_id,
                            "role": turn.role,
                            "content": turn.content,
                            "created_at": turn.created_at,
                        }
                        for turn in session.turns
                    ],
                }
                for session in state.sessions
            ],
        }

    @staticmethod
    def _new_session(
        timestamp: int,
        *,
        title: str = "گفت‌وگوی جدید",
    ) -> ConversationSession:
        return ConversationSession(str(uuid4()), title, timestamp, timestamp, ())

    @staticmethod
    def _canonical_session_id(value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("Conversation session id is invalid")
        try:
            parsed = UUID(value)
        except ValueError as exc:
            raise ValueError("Conversation session id is invalid") from exc
        if str(parsed) != value:
            raise ValueError("Conversation session id is not canonical")
        return value

    @staticmethod
    def _validate_owner_id(value: object) -> None:
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or not 1 <= value <= MAX_OWNER_ID
        ):
            raise ValueError("Telegram user id is invalid")

    @staticmethod
    def _validate_timestamp(value: object) -> None:
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or not 0 <= value <= MAX_TIMESTAMP
        ):
            raise ValueError("Conversation timestamp is invalid")

    @staticmethod
    def _validate_title(value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("Conversation title is invalid")
        normalized = " ".join(value.strip().split())
        if (
            not 1 <= len(normalized) <= MAX_TITLE_LENGTH
            or any(ord(char) < 0x20 for char in normalized)
        ):
            raise ValueError("Conversation title must contain 1 to 80 printable characters")
        return normalized


def handle_session_command(
    store: ConversationStore,
    telegram_user_id: int,
    text: str,
) -> str:
    """Handle the owner-only /session lifecycle and history controls."""
    parts = text.strip().split(maxsplit=2)
    action = parts[1].lower() if len(parts) > 1 else "status"
    argument = parts[2].strip() if len(parts) > 2 else ""

    if action == "encrypt-migrate":
        if argument != "CONFIRM":
            return "برای جایگزینی فایل قدیمیِ متن ساده با نسخهٔ رمزگذاری‌شده، دقیقاً /session encrypt-migrate CONFIRM را بفرست. فایل اصلی تا زمان موفقیت جایگزینی حفظ می‌شود."
        try:
            migrated = store.migrate_legacy()
        except ConversationError:
            return "مهاجرت انجام نشد؛ Keyring امن در دسترس نیست یا دادهٔ ذخیره‌شده معتبر نیست. فایل قبلی دست‌نخورده باقی مانده است."
        return (
            "تاریخچهٔ قدیمی با AES-256-GCM رمزگذاری شد و فایل متن ساده با جایگزین اتمی حذف شد."
            if migrated
            else "فایل قدیمیِ متن ساده‌ای برای مهاجرت وجود ندارد."
        )
    if store.legacy_plaintext_pending and action not in {"status", "list", "history", "encrypt-migrate"}:
        return "این تاریخچه از نسخهٔ قدیمی و رمزگذاری‌نشده است. ابتدا با /session encrypt-migrate CONFIRM آن را به‌صورت امن مهاجرت بده؛ تا آن زمان تغییری در فایل انجام نمی‌شود."
    if action == "enable":
        if argument:
            return "برای ثبت رضایت، فقط دستور /session enable را بدون متن اضافی بفرست."
        state = store.enable(telegram_user_id)
        return (
            "ثبت تاریخچهٔ گفت‌وگو فعال شد. فقط پرسش‌های /site و پاسخ‌های موفق آن‌ها ذخیره می‌شوند.\n"
            f"شناسه نشست فعال: {state.active_session_id}\n"
            "ذخیره‌سازی محلی با AES-256-GCM رمزگذاری می‌شود؛ هر زمان با /session pause متوقفش کن."
        )
    if action == "status":
        if argument:
            return "روش استفاده: /session یا /session [enable|list|history|new|title|use|pause|resume|delete|encrypt-migrate CONFIRM]"
        state = store.get(telegram_user_id)
        if state is None:
            return "تاریخچهٔ مکالمه خاموش است. برای فعال‌سازی با رضایت صریح: /session enable"
        active = next(
            (item for item in state.sessions if item.session_id == state.active_session_id),
            None,
        )
        capture = "فعال" if state.capture_enabled else "متوقف"
        title = active.title if active is not None else "ندارد"
        return (
            f"وضعیت ثبت تاریخچه: {capture}\n"
            f"نشست‌های ذخیره‌شده: {len(state.sessions)}\n"
            f"نشست فعال: {title}\n"
            f"شناسه: {active.session_id if active else 'ندارد'}\n"
            "نوع داده: فقط تبادل‌های موفق /site\n"
            f"رمزگذاری ذخیره‌سازی: {'نیازمند مهاجرت' if store.legacy_plaintext_pending else 'AES-256-GCM'}"
            + (
                "\nهشدار: فایل قدیمی هنوز متن ساده است؛ /session encrypt-migrate CONFIRM"
                if store.legacy_plaintext_pending
                else ""
            )
        )
    if action == "pause":
        if argument:
            return "روش استفاده: /session pause"
        store.pause(telegram_user_id)
        return "ثبت تاریخچه متوقف شد. داده‌های قبلی تا زمان حذف باقی می‌مانند."
    if action == "resume":
        if argument:
            return "روش استفاده: /session resume"
        store.resume(telegram_user_id)
        return "ثبت تاریخچه با رضایت قبلی دوباره فعال شد."
    if action == "new":
        session = store.new_session(
            telegram_user_id,
            argument or "گفت‌وگوی جدید",
        )
        return f"نشست جدید ساخته شد.\nعنوان: {session.title}\nشناسه: {session.session_id}"
    if action == "list":
        if argument:
            return "روش استفاده: /session list"
        state = store.get(telegram_user_id)
        if state is None:
            return "هنوز تاریخچه‌ای فعال نشده است."
        sessions = sorted(state.sessions, key=lambda item: item.updated_at, reverse=True)
        if not sessions:
            return "نشست ذخیره‌شده‌ای وجود ندارد."
        lines = ["نشست‌های ذخیره‌شده:"]
        lines.extend(
            f"• {item.title} | {item.session_id} | {len(item.turns) // 2} تبادل"
            + (" | فعال" if item.session_id == state.active_session_id else "")
            for item in sessions
        )
        return "\n".join(lines)[:3900]
    if action == "history":
        try:
            limit = int(argument) if argument else 10
        except ValueError:
            return "تعداد باید عددی بین ۱ تا ۲۰ باشد."
        if not 1 <= limit <= 20:
            return "تعداد باید عددی بین ۱ تا ۲۰ باشد."
        state = store.get(telegram_user_id)
        if state is None or state.active_session_id is None:
            return "نشست فعالی برای نمایش تاریخچه وجود ندارد."
        session = next(
            (item for item in state.sessions if item.session_id == state.active_session_id),
            None,
        )
        if session is None or not session.turns:
            return "این نشست هنوز گفت‌وگویی ذخیره‌شده ندارد."
        selected = session.turns[-(limit * 2):]
        lines = [f"تاریخچه: {session.title}"]
        for turn in selected:
            label = "شما" if turn.role == "user" else "EL_AI"
            lines.append(f"{label}: {turn.content}")
        return "\n\n".join(lines)[:3900]
    if action == "title":
        if not argument:
            return "روش استفاده: /session title عنوان جدید"
        session = store.rename_session(telegram_user_id, argument)
        return f"عنوان نشست فعال تغییر کرد: {session.title}"
    if action == "use":
        if not argument:
            return "روش استفاده: /session use SESSION_ID"
        session = store.use_session(telegram_user_id, argument)
        return f"نشست فعال تغییر کرد: {session.title}\nشناسه: {session.session_id}"
    if action == "delete":
        if argument == "ACTIVE CONFIRM":
            deleted = store.delete_session(telegram_user_id)
            return "نشست فعال حذف شد." if deleted else "نشست فعالی برای حذف وجود ندارد."
        if argument == "ALL CONFIRM":
            deleted = store.delete_all(telegram_user_id)
            return (
                "همهٔ نشست‌ها و رضایت ذخیره‌سازی حذف شد."
                if deleted
                else "داده‌ای برای حذف وجود ندارد."
            )
        return "برای حذف، دقیقاً /session delete ACTIVE CONFIRM یا /session delete ALL CONFIRM را بفرست."
    return "دستور نشست شناخته نشد. /help را ببین."
