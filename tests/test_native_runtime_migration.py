import sqlite3
from pathlib import Path

import pytest


MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "cloudflare"
    / "telegram-edge"
    / "native-migrations"
    / "0001_native_runtime.sql"
)


def test_native_runtime_migration_enforces_single_owner_encrypted_records():
    with sqlite3.connect(":memory:") as database:
        database.executescript(MIGRATION_PATH.read_text(encoding="utf-8"))

        tables = {
            row[0]
            for row in database.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        assert tables == {"native_conversation_messages", "native_rate_limits"}

        indexes = {
            row[0]
            for row in database.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='index' AND name NOT LIKE 'sqlite_autoindex_%'"
            )
        }
        assert indexes == {"idx_native_conversation_scope_created"}

        database.execute(
            "INSERT INTO native_conversation_messages "
            "(message_id, owner_scope, update_id, role, payload_ciphertext, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ("message-1", "owner", 7001, "user", '{"ciphertext":"opaque"}', 300),
        )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_conversation_messages "
                "(message_id, owner_scope, update_id, role, payload_ciphertext, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                ("message-invalid-scope", "other", 7002, "user", "opaque", 301),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_conversation_messages "
                "(message_id, owner_scope, update_id, role, payload_ciphertext, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                ("message-invalid-role", "owner", 7003, "system", "opaque", 302),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_conversation_messages "
                "(message_id, owner_scope, update_id, role, payload_ciphertext, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                ("message-duplicate", "owner", 7001, "user", "opaque", 303),
            )

        database.execute(
            "INSERT INTO native_rate_limits (owner_scope, window_start, request_count) "
            "VALUES (?, ?, ?)",
            ("owner", 500, 1),
        )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_rate_limits (owner_scope, window_start, request_count) "
                "VALUES (?, ?, ?)",
                ("other", 500, 1),
            )
