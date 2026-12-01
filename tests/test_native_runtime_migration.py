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
            "native_poll_deliveries",
            "native_owner_preferences",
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
            "idx_native_poll_deliveries_created",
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


def test_native_owner_preferences_are_fixed_and_owner_scoped():
    with sqlite3.connect(":memory:") as database:
        for migration in sorted(MIGRATION_DIR.glob("*.sql")):
            database.executescript(migration.read_text(encoding="utf-8"))

        columns = {
            row[1]
            for row in database.execute("PRAGMA table_info(native_owner_preferences)")
        }
        assert columns == {"owner_scope", "response_style", "updated_at"}

        database.execute(
            "INSERT INTO native_owner_preferences VALUES (?, ?, ?)",
            ("owner", "technical", 100),
        )
        assert database.execute(
            "SELECT response_style, updated_at FROM native_owner_preferences WHERE owner_scope = ?",
            ("owner",),
        ).fetchone() == ("technical", 100)

        for scope, style, updated_at in (
            ("other", "balanced", 100),
            ("owner", "free-form-prompt", 100),
            ("owner", "concise", -1),
        ):
            with pytest.raises(sqlite3.IntegrityError):
                database.execute(
                    "INSERT INTO native_owner_preferences VALUES (?, ?, ?)",
                    (scope, style, updated_at),
                )


def test_public_rate_limit_migration_preserves_owner_counter_and_allows_scoped_users():
    with sqlite3.connect(":memory:") as database:
        first = MIGRATION_DIR / "0001_native_runtime.sql"
        second = MIGRATION_DIR / "0002_public_user_rate_limits.sql"
        database.executescript(first.read_text(encoding="utf-8"))
        database.execute(
            "INSERT INTO native_rate_limits (owner_scope, window_start, request_count) VALUES (?, ?, ?)",
            ("owner", 123, 7),
        )
        database.executescript(second.read_text(encoding="utf-8"))
        assert database.execute(
            "SELECT window_start, request_count FROM native_rate_limits WHERE owner_scope = 'owner'"
        ).fetchone() == (123, 7)
        database.execute("INSERT INTO native_rate_limits VALUES (?, ?, ?)", ("global", 123, 9))
        database.execute("INSERT INTO native_rate_limits VALUES (?, ?, ?)", ("user:123456789", 123, 2))
        for invalid_scope in ("other", "user:abc", "user:123abc", "user:0", "user:" + "9" * 17):
            with pytest.raises(sqlite3.IntegrityError):
                database.execute(
                    "INSERT INTO native_rate_limits VALUES (?, ?, ?)",
                    (invalid_scope, 123, 1),
                )



def test_native_poll_delivery_outbox_is_digest_only_owner_scoped_and_constrained():
    with sqlite3.connect(":memory:") as database:
        for migration in sorted(MIGRATION_DIR.glob("*.sql")):
            database.executescript(migration.read_text(encoding="utf-8"))

        columns = {
            row[1]
            for row in database.execute("PRAGMA table_info(native_poll_deliveries)")
        }
        assert columns == {
            "update_id",
            "owner_scope",
            "payload_digest",
            "status",
            "message_id",
            "failure_reason",
            "created_at",
            "updated_at",
        }
        assert "question" not in columns
        assert "options" not in columns

        digest = "a" * 64
        database.execute(
            "INSERT INTO native_poll_deliveries "
            "(update_id, owner_scope, payload_digest, status, created_at, updated_at) "
            "VALUES (?, ?, ?, 'pending', ?, ?)",
            (1, "owner", digest, 100, 100),
        )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_poll_deliveries "
                "(update_id, owner_scope, payload_digest, status, created_at, updated_at) "
                "VALUES (?, ?, ?, 'pending', ?, ?)",
                (2, "other", digest, 100, 100),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_poll_deliveries "
                "(update_id, owner_scope, payload_digest, status, created_at, updated_at) "
                "VALUES (?, ?, ?, 'pending', ?, ?)",
                (3, "owner", "not-a-digest", 100, 100),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_poll_deliveries "
                "(update_id, owner_scope, payload_digest, status, created_at, updated_at) "
                "VALUES (?, ?, ?, 'sent', ?, ?)",
                (4, "owner", digest, 100, 100),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_poll_deliveries "
                "(update_id, owner_scope, payload_digest, status, created_at, updated_at) "
                "VALUES (?, ?, ?, 'unknown', ?, ?)",
                (5, "owner", digest, 100, 100),
            )
