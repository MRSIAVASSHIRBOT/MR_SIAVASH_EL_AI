import os
import sqlite3
import stat
import pytest
from el_ai.telegram.session import SessionStore, SessionStoreError

def _store(tmp_path, **kwargs):
    store = SessionStore(tmp_path / "sessions.sqlite3", b"k" * 32, **kwargs)
    store.initialize()
    return store

def test_session_round_trip_is_encrypted_and_scope_isolated(tmp_path):
    store = _store(tmp_path)
    store.append(10, 20, "user", "private question")
    store.append(10, 20, "assistant", "private answer")
    assert store.get(10, 20) == [{"role": "user", "content": "private question"}, {"role": "assistant", "content": "private answer"}]
    assert store.get(11, 20) == []
    assert store.get(10, 21) == []
    assert b"private question" not in (tmp_path / "sessions.sqlite3").read_bytes()

def test_session_thread_isolation(tmp_path):
    store = _store(tmp_path)
    store.append(10, 20, "user", "thread one", thread_id=1)
    store.append(10, 20, "user", "thread two", thread_id=2)
    assert store.get(10, 20, thread_id=1)[0]["content"] == "thread one"
    assert store.get(10, 20, thread_id=2)[0]["content"] == "thread two"
    assert store.get(10, 20) == []

def test_session_ttl_expires_on_read_and_prunes(tmp_path):
    now = [1000.0]
    store = _store(tmp_path, ttl_seconds=60, clock=lambda: now[0])
    store.append(1, 2, "user", "temporary")
    now[0] += 61
    assert store.get(1, 2) == []
    store.append(3, 4, "user", "also temporary")
    now[0] += 61
    assert store.prune_expired() == 1

def test_session_bounds_history_and_content(tmp_path):
    store = _store(tmp_path)
    for index in range(45):
        store.append(1, 2, "user", f"message-{index}")
    history = store.get(1, 2)
    assert len(history) == store.MAX_MESSAGES
    assert history[0]["content"] == "message-5"
    with pytest.raises(ValueError):
        store.append(1, 2, "system", "not allowed")
    with pytest.raises(ValueError):
        store.append(1, 2, "user", "x" * (store.MAX_CONTENT_CHARS + 1))

def test_session_clear_is_scoped(tmp_path):
    store = _store(tmp_path)
    store.append(1, 2, "user", "one")
    store.append(1, 3, "user", "two")
    store.clear(1, 2)
    assert store.get(1, 2) == []
    assert store.get(1, 3)[0]["content"] == "two"

def test_session_rejects_invalid_key_ttl_and_identity(tmp_path):
    with pytest.raises(SessionStoreError):
        SessionStore(tmp_path / "x.db", b"short")
    with pytest.raises(SessionStoreError):
        SessionStore(tmp_path / "x.db", b"k" * 32, ttl_seconds=10)
    store = _store(tmp_path)
    with pytest.raises(ValueError):
        store.get(True, 2)
    with pytest.raises(ValueError):
        store.get(1, 2, thread_id=0)

def test_session_rejects_symlink_database(tmp_path):
    if os.name == "nt" or not hasattr(os, "O_NOFOLLOW"):
        pytest.skip("POSIX symlink behavior is required")
    target = tmp_path / "target.db"
    target.write_bytes(b"not a database")
    link = tmp_path / "sessions.db"
    link.symlink_to(target)
    with pytest.raises(SessionStoreError):
        SessionStore(link, b"k" * 32).initialize()

def test_session_database_has_private_permissions(tmp_path):
    store = _store(tmp_path)
    store.append(1, 2, "user", "secret")
    path = tmp_path / "sessions.sqlite3"
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    with sqlite3.connect(path) as db:
        row = db.execute("SELECT scope_digest, encrypted_messages FROM sessions").fetchone()
    assert len(row[0]) == 64
    assert b"secret" not in bytes(row[1])


def test_session_rejects_updated_at_tampering_and_prunes_corrupted_row(tmp_path):
    now = [10_000.0]
    store = _store(tmp_path, ttl_seconds=60, clock=lambda: now[0])
    store.append(1, 2, "user", "authenticated timestamp")

    with sqlite3.connect(tmp_path / "sessions.sqlite3") as db:
        db.execute(
            "UPDATE sessions SET updated_at = ?",
            (now[0] + 30 * 24 * 60 * 60,),
        )

    with pytest.raises(SessionStoreError, match="authentication"):
        store.get(1, 2)
    with pytest.raises(SessionStoreError, match="authentication"):
        store.append(1, 2, "assistant", "must not append to tampered session")

    assert store.prune_expired() == 1
    assert store.get(1, 2) == []


def test_session_upgrade_discards_legacy_rows_without_authenticated_ttl(tmp_path):
    path = tmp_path / "sessions.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute(
            """
            CREATE TABLE sessions (
                scope_digest TEXT PRIMARY KEY,
                nonce BLOB NOT NULL,
                encrypted_messages BLOB NOT NULL,
                message_count INTEGER NOT NULL,
                updated_at REAL NOT NULL
            )
            """
        )
        db.execute(
            "INSERT INTO sessions VALUES (?, ?, ?, ?, ?)",
            ("a" * 64, b"n" * 12, b"legacy-ciphertext", 1, 1000.0),
        )
        db.execute("PRAGMA user_version = 1")

    store = SessionStore(path, b"k" * 32)
    store.initialize()

    with sqlite3.connect(path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 2
        assert db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0

    store.append(1, 2, "user", "new authenticated record")
    assert store.get(1, 2)[0]["content"] == "new authenticated record"


@pytest.mark.parametrize(
    "clock_value",
    [float("nan"), float("inf"), float("-inf"), "not-a-timestamp", None],
)
def test_session_rejects_non_finite_or_invalid_clock(tmp_path, clock_value):
    store = _store(tmp_path, clock=lambda: clock_value)

    with pytest.raises(SessionStoreError, match="clock returned an invalid timestamp"):
        store.append(1, 2, "user", "must not be stored")
    with pytest.raises(SessionStoreError, match="clock returned an invalid timestamp"):
        store.get(1, 2)
    with pytest.raises(SessionStoreError, match="clock returned an invalid timestamp"):
        store.prune_expired()
