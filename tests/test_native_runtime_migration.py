import sqlite3
from pathlib import Path

import pytest


MIGRATION_DIR = (
    Path(__file__).resolve().parents[1]
    / "cloudflare"
    / "telegram-edge"
    / "native-migrations"
)


def test_native_runtime_migrations_create_isolated_encrypted_productivity_schema():
    with sqlite3.connect(":memory:") as database:
        for migration in sorted(MIGRATION_DIR.glob("*.sql")):
            database.executescript(migration.read_text(encoding="utf-8"))

        tables = {
            row[0]
            for row in database.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        assert tables == {
            "native_conversation_messages",
            "native_rate_limits",
            "native_tasks",
            "native_memory_items",
            "native_reminders",
        }

        indexes = {
            row[0]
            for row in database.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='index' AND name NOT LIKE 'sqlite_autoindex_%'"
            )
        }
        assert indexes == {
            "idx_native_conversation_scope_created",
            "idx_native_tasks_status_created",
            "idx_native_memory_created",
            "idx_native_reminders_due",
        }

        database.execute(
            "INSERT INTO native_tasks VALUES (?, ?, ?, ?, ?, ?)",
            ("task-1", "owner", "ciphertext", "open", 100, 100),
        )
        database.execute(
            "INSERT INTO native_memory_items VALUES (?, ?, ?, ?)",
            ("memory-1", "owner", "ciphertext", 100),
        )
        database.execute(
            "INSERT INTO native_reminders "
            "(reminder_id, owner_scope, payload_ciphertext, due_at, status, lease_until, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("reminder-1", "owner", "ciphertext", 200, "pending", 0, 100, 100),
        )

        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_tasks VALUES (?, ?, ?, ?, ?, ?)",
                ("task-invalid", "other", "ciphertext", "open", 100, 100),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_memory_items VALUES (?, ?, ?, ?)",
                ("memory-invalid", "other", "ciphertext", 100),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_reminders "
                "(reminder_id, owner_scope, payload_ciphertext, due_at, status, lease_until, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                ("reminder-invalid", "owner", "ciphertext", 200, "unknown", 0, 100, 100),
            )
