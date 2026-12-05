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
            "native_public_history_preferences",
            "native_public_conversation_messages",
            "native_topic_delete_confirmations",
            "native_generation_controls",
            "native_bot_invite_audit",
            "native_shared_widgets",
            "native_widget_viewer_state",
            "native_processed_updates",
            "native_group_intel_settings",
            "native_group_intel_consents",
            "native_group_intel_edges",
            "native_usage_daily_aggregates",
        }


        usage_columns = {
            row[1]
            for row in database.execute("PRAGMA table_info(native_usage_daily_aggregates)")
        }
        assert usage_columns == {"day_utc", "category", "event_count", "updated_at"}
        database.execute(
            "INSERT INTO native_usage_daily_aggregates VALUES (?, ?, ?, ?)",
            ("2026-12-05", "telegram", 1, 1_796_544_000),
        )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_usage_daily_aggregates VALUES (?, ?, ?, ?)",
                ("2026-12-05", "private_user_id", 1, 1_796_544_000),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_usage_daily_aggregates VALUES (?, ?, ?, ?)",
                ("not-a-date!", "telegram", 1, 1_796_544_000),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_usage_daily_aggregates VALUES (?, ?, ?, ?)",
                ("2026-12-06", "telegram", 1_000_001, 1_796_544_000),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_usage_daily_aggregates VALUES (?, ?, ?, ?)",
                ("2026-12-06", "telegram", 1, 0),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_usage_daily_aggregates VALUES (?, ?, ?, ?)",
                ("2026-12-05", "telegram", 2, 1_796_544_001),
            )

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
            "idx_native_public_conversation_scope_created",
            "idx_native_conversation_scope_thread_created",
            "idx_native_public_conversation_scope_thread_created",
            "idx_native_tasks_scope_thread_status_created",
            "idx_native_memory_scope_thread_created",
            "idx_native_reminders_scope_thread_due",
            "idx_native_topic_delete_confirmations_expiry",
            "idx_native_generation_controls_expiry",
            "idx_native_bot_invite_audit_inviter_created",
            "idx_native_shared_widgets_status_updated",
            "idx_native_widget_viewer_state_scope_updated",
            "idx_native_processed_updates_processed_at",
            "idx_native_group_intel_edges_recent",
        }


        update_columns = {
            row[1]
            for row in database.execute("PRAGMA table_info(native_processed_updates)")
        }
        assert update_columns == {"update_id", "state", "lease_until", "processed_at"}
        database.execute(
            "INSERT INTO native_processed_updates (update_id, state, lease_until, processed_at) "
            "VALUES (?, 'processing', ?, NULL)",
            (1, 115),
        )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_processed_updates (update_id, state, lease_until, processed_at) "
                "VALUES (?, 'unknown', ?, NULL)",
                (2, 115),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_processed_updates (update_id, state, lease_until, processed_at) "
                "VALUES (?, 'done', ?, ?)",
                (1, 0, 120),
            )

        database.execute(
            "INSERT INTO native_tasks "
            "(task_id, owner_scope, title_ciphertext, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ("task-1", "owner", "ciphertext", "open", 100, 100),
        )
        database.execute(
            "INSERT INTO native_memory_items "
            "(memory_id, owner_scope, content_ciphertext, created_at) VALUES (?, ?, ?, ?)",
            ("memory-1", "owner", "ciphertext", 100),
        )
        database.execute(
            "INSERT INTO native_reminders "
            "(reminder_id, owner_scope, payload_ciphertext, due_at, status, lease_until, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("reminder-1", "owner", "ciphertext", 200, "pending", 0, 100, 100),
        )
        database.execute(
            "INSERT INTO native_topic_delete_confirmations "
            "(confirmation_id, owner_scope, chat_id, message_thread_id, token_hash, expires_at, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("confirm-1", "owner", 123456789, 101, "a" * 64, 400, 100),
        )
        database.execute(
            "INSERT INTO native_generation_controls "
            "(owner_scope, chat_id, message_thread_id, draft_id, state, expires_at, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("owner", 123456789, 101, 8001, "running", 400, 100, 100),
        )

        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_tasks "
                "(task_id, owner_scope, title_ciphertext, status, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                ("task-invalid", "other", "ciphertext", "open", 100, 100),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_memory_items "
                "(memory_id, owner_scope, content_ciphertext, created_at) VALUES (?, ?, ?, ?)",
                ("memory-invalid", "other", "ciphertext", 100),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_reminders "
                "(reminder_id, owner_scope, payload_ciphertext, due_at, status, lease_until, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                ("reminder-invalid", "owner", "ciphertext", 200, "unknown", 0, 100, 100),
            )

        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_topic_delete_confirmations "
                "(confirmation_id, owner_scope, chat_id, message_thread_id, token_hash, expires_at, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("confirm-invalid", "owner", 123456789, 0, "a" * 64, 400, 100),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_topic_delete_confirmations "
                "(confirmation_id, owner_scope, chat_id, message_thread_id, token_hash, expires_at, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("confirm-invalid-hash", "owner", 123456789, 101, "not-a-hash", 400, 100),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_generation_controls "
                "(owner_scope, chat_id, message_thread_id, draft_id, state, expires_at, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                ("owner", 123456789, 101, 0, "running", 400, 100, 100),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_generation_controls "
                "(owner_scope, chat_id, message_thread_id, draft_id, state, expires_at, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                ("owner", 123456789, 101, 8002, "cancelled", 400, 100, 100),
            )




def test_public_conversation_history_is_opt_in_user_scoped_and_ciphertext_only():
    with sqlite3.connect(":memory:") as database:
        for migration in sorted(MIGRATION_DIR.glob("*.sql")):
            database.executescript(migration.read_text(encoding="utf-8"))

        preference_columns = {
            row[1]
            for row in database.execute("PRAGMA table_info(native_public_history_preferences)")
        }
        assert preference_columns == {"user_scope", "enabled", "updated_at"}

        message_columns = {
            row[1]
            for row in database.execute("PRAGMA table_info(native_public_conversation_messages)")
        }
        assert message_columns == {
            "message_id",
            "user_scope",
            "update_id",
            "role",
            "payload_ciphertext",
            "created_at",
            "message_thread_id",
        }
        assert "message_text" not in message_columns
        assert "plaintext" not in message_columns

        # Public history is explicitly enabled per account, not globally.
        database.execute(
            "INSERT INTO native_public_history_preferences VALUES (?, 1, ?)",
            ("user:123456789", 100),
        )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_public_history_preferences VALUES (?, 0, ?)",
                ("user:987654321", 100),
            )

        database.execute(
            "INSERT INTO native_public_conversation_messages "
            "(message_id, user_scope, update_id, role, payload_ciphertext, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ("m1", "user:123456789", 7, "user", "aes-gcm-ciphertext-1", 101),
        )
        database.execute(
            "INSERT INTO native_public_conversation_messages "
            "(message_id, user_scope, update_id, role, payload_ciphertext, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ("m2", "user:123456789", 7, "assistant", "aes-gcm-ciphertext-2", 102),
        )
        # Different users may have the same Telegram update ID without sharing rows.
        database.execute(
            "INSERT INTO native_public_conversation_messages "
            "(message_id, user_scope, update_id, role, payload_ciphertext, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ("m3", "user:987654321", 7, "user", "aes-gcm-ciphertext-3", 103),
        )
        assert database.execute(
            "SELECT COUNT(*) FROM native_public_conversation_messages WHERE user_scope = ?",
            ("user:123456789",),
        ).fetchone() == (2,)
        assert database.execute(
            "SELECT COUNT(*) FROM native_public_history_preferences WHERE user_scope = ?",
            ("user:987654321",),
        ).fetchone() == (0,)

        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_public_conversation_messages "
                "(message_id, user_scope, update_id, role, payload_ciphertext, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                ("m4", "owner", 8, "user", "ciphertext", 104),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_public_conversation_messages "
                "(message_id, user_scope, update_id, role, payload_ciphertext, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                ("m5", "user:0", 8, "user", "ciphertext", 104),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_public_conversation_messages "
                "(message_id, user_scope, update_id, role, payload_ciphertext, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                ("m6", "user:123456789", 7, "user", "ciphertext-duplicate", 105),
            )


def test_public_rate_limit_migration_preserves_owner_counter_and_allows_scoped_users():
    with sqlite3.connect(":memory:") as database:
        first = MIGRATION_DIR / "0001_native_runtime.sql"
        second = MIGRATION_DIR / "0002z_public_user_rate_limits.sql"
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


def test_private_topic_migration_preserves_legacy_rows_and_isolates_all_private_data():
    with sqlite3.connect(":memory:") as database:
        for migration in sorted(MIGRATION_DIR.glob("*.sql")):
            if migration.name in {
                "0005_private_topic_isolation.sql",
                "0006_topic_delete_confirmation.sql",
                "0007_generation_stop_controls.sql",
                "0007_generation_stop_controls.sql",
            }:
                continue
            database.executescript(migration.read_text(encoding="utf-8"))

        # Legacy rows are deliberately created before the topic migration.
        database.execute(
            "INSERT INTO native_conversation_messages "
            "(message_id, owner_scope, update_id, role, payload_ciphertext, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ("old-owner", "owner", 1, "user", "ciphertext", 100),
        )
        database.execute(
            "INSERT INTO native_public_conversation_messages "
            "(message_id, user_scope, update_id, role, payload_ciphertext, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ("old-user", "user:123456789", 2, "user", "ciphertext", 100),
        )
        database.execute(
            "INSERT INTO native_tasks "
            "(task_id, owner_scope, title_ciphertext, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ("old-task", "owner", "ciphertext", "open", 100, 100),
        )
        database.execute(
            "INSERT INTO native_memory_items "
            "(memory_id, owner_scope, content_ciphertext, created_at) VALUES (?, ?, ?, ?)",
            ("old-memory", "owner", "ciphertext", 100),
        )
        database.execute(
            "INSERT INTO native_reminders "
            "(reminder_id, owner_scope, payload_ciphertext, due_at, status, lease_until, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("old-reminder", "owner", "ciphertext", 200, "pending", 0, 100, 100),
        )

        topic_migration = MIGRATION_DIR / "0005_private_topic_isolation.sql"
        database.executescript(topic_migration.read_text(encoding="utf-8"))
        confirmation_migration = MIGRATION_DIR / "0006_topic_delete_confirmation.sql"
        database.executescript(confirmation_migration.read_text(encoding="utf-8"))
        generation_migration = MIGRATION_DIR / "0007_generation_stop_controls.sql"
        database.executescript(generation_migration.read_text(encoding="utf-8"))
        generation_migration = MIGRATION_DIR / "0007_generation_stop_controls.sql"
        database.executescript(generation_migration.read_text(encoding="utf-8"))

        for table, primary_key in (
            ("native_conversation_messages", "message_id"),
            ("native_public_conversation_messages", "message_id"),
            ("native_tasks", "task_id"),
            ("native_memory_items", "memory_id"),
            ("native_reminders", "reminder_id"),
        ):
            assert database.execute(
                f"SELECT message_thread_id FROM {table} WHERE {primary_key} LIKE 'old-%'"
            ).fetchall() == [(0,)]

        # Each Topic stores its own private owner conversation, tasks, memories and reminders.
        database.execute(
            "INSERT INTO native_conversation_messages "
            "(message_id, owner_scope, update_id, role, payload_ciphertext, created_at, message_thread_id) "
            "VALUES (?, 'owner', ?, 'user', ?, ?, ?)",
            ("topic-a-message", 10, "cipher-a", 110, 101),
        )
        database.execute(
            "INSERT INTO native_conversation_messages "
            "(message_id, owner_scope, update_id, role, payload_ciphertext, created_at, message_thread_id) "
            "VALUES (?, 'owner', ?, 'user', ?, ?, ?)",
            ("topic-b-message", 11, "cipher-b", 111, 202),
        )
        database.execute(
            "INSERT INTO native_public_conversation_messages "
            "(message_id, user_scope, update_id, role, payload_ciphertext, created_at, message_thread_id) "
            "VALUES (?, 'user:123456789', ?, 'user', ?, ?, ?)",
            ("public-topic-a", 12, "cipher-a", 112, 101),
        )
        database.execute(
            "INSERT INTO native_public_conversation_messages "
            "(message_id, user_scope, update_id, role, payload_ciphertext, created_at, message_thread_id) "
            "VALUES (?, 'user:123456789', ?, 'user', ?, ?, ?)",
            ("public-topic-b", 13, "cipher-b", 113, 202),
        )
        database.execute(
            "INSERT INTO native_tasks "
            "(task_id, owner_scope, title_ciphertext, status, created_at, updated_at, message_thread_id) "
            "VALUES (?, 'owner', ?, 'open', ?, ?, ?)",
            ("topic-a-task", "cipher-a", 110, 110, 101),
        )
        database.execute(
            "INSERT INTO native_tasks "
            "(task_id, owner_scope, title_ciphertext, status, created_at, updated_at, message_thread_id) "
            "VALUES (?, 'owner', ?, 'open', ?, ?, ?)",
            ("topic-b-task", "cipher-b", 111, 111, 202),
        )
        database.execute(
            "INSERT INTO native_memory_items "
            "(memory_id, owner_scope, content_ciphertext, created_at, message_thread_id) "
            "VALUES (?, 'owner', ?, ?, ?)",
            ("topic-a-memory", "cipher-a", 110, 101),
        )
        database.execute(
            "INSERT INTO native_memory_items "
            "(memory_id, owner_scope, content_ciphertext, created_at, message_thread_id) "
            "VALUES (?, 'owner', ?, ?, ?)",
            ("topic-b-memory", "cipher-b", 111, 202),
        )
        database.execute(
            "INSERT INTO native_reminders "
            "(reminder_id, owner_scope, payload_ciphertext, due_at, status, lease_until, created_at, updated_at, message_thread_id) "
            "VALUES (?, 'owner', ?, ?, 'pending', 0, ?, ?, ?)",
            ("topic-a-reminder", "cipher-a", 500, 110, 110, 101),
        )
        database.execute(
            "INSERT INTO native_reminders "
            "(reminder_id, owner_scope, payload_ciphertext, due_at, status, lease_until, created_at, updated_at, message_thread_id) "
            "VALUES (?, 'owner', ?, ?, 'pending', 0, ?, ?, ?)",
            ("topic-b-reminder", "cipher-b", 500, 111, 111, 202),
        )

        for table, scope_column in (
            ("native_conversation_messages", "owner_scope"),
            ("native_public_conversation_messages", "user_scope"),
            ("native_tasks", "owner_scope"),
            ("native_memory_items", "owner_scope"),
            ("native_reminders", "owner_scope"),
        ):
            scope_value = "owner" if scope_column == "owner_scope" else "user:123456789"
            assert database.execute(
                f"SELECT COUNT(*) FROM {table} WHERE {scope_column} = ? AND message_thread_id = ?",
                (scope_value, 101),
            ).fetchone() == (1,)
            assert database.execute(
                f"SELECT COUNT(*) FROM {table} WHERE {scope_column} = ? AND message_thread_id = ?",
                (scope_value, 202),
            ).fetchone() == (1,)

        # A thread ID is not a substitute for user/owner scoping.
        assert database.execute(
            "SELECT COUNT(*) FROM native_public_conversation_messages "
            "WHERE user_scope = ? AND message_thread_id = ?",
            ("user:987654321", 101),
        ).fetchone() == (0,)

        for table, primary_key, values in (
            ("native_conversation_messages", "message_id", ("bad-owner-thread", "owner", 20, "user", "x", 120, -1)),
            ("native_public_conversation_messages", "message_id", ("bad-user-thread", "user:123456789", 21, "user", "x", 121, -1)),
        ):
            columns = (
                "(message_id, owner_scope, update_id, role, payload_ciphertext, created_at, message_thread_id)"
                if table == "native_conversation_messages"
                else "(message_id, user_scope, update_id, role, payload_ciphertext, created_at, message_thread_id)"
            )
            with pytest.raises(sqlite3.IntegrityError):
                database.execute(
                    f"INSERT INTO {table} {columns} VALUES (?, ?, ?, ?, ?, ?, ?)",
                    values,
                )


def test_bot_invite_audit_is_minimal_private_and_update_idempotent():
    with sqlite3.connect(":memory:") as database:
        for migration in sorted(MIGRATION_DIR.glob("*.sql")):
            database.executescript(migration.read_text(encoding="utf-8"))

        columns = {
            row[1]
            for row in database.execute("PRAGMA table_info(native_bot_invite_audit)")
        }
        assert columns == {
            "update_id",
            "invited_user_id",
            "chat_id",
            "inviter_user_id",
            "created_at",
        }
        assert "username" not in columns
        assert "message_text" not in columns
        assert "payload_ciphertext" not in columns

        database.execute(
            "INSERT INTO native_bot_invite_audit "
            "(update_id, invited_user_id, chat_id, inviter_user_id, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (9001, 987654321, 987654321, 123456789, 1800000000),
        )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_bot_invite_audit "
                "(update_id, invited_user_id, chat_id, inviter_user_id, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (9001, 987654321, 987654321, 123456789, 1800000001),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_bot_invite_audit "
                "(update_id, invited_user_id, chat_id, inviter_user_id, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (9002, 0, 987654321, 123456789, 1800000000),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_bot_invite_audit "
                "(update_id, invited_user_id, chat_id, inviter_user_id, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (9003, 987654321, 987654322, 123456789, 1800000000),
            )

        assert database.execute(
            "SELECT invited_user_id, inviter_user_id FROM native_bot_invite_audit "
            "WHERE update_id = ?",
            (9001,),
        ).fetchone() == (987654321, 123456789)


def test_shared_widget_state_is_versioned_bounded_and_viewer_isolated():
    with sqlite3.connect(":memory:") as database:
        for migration in sorted(MIGRATION_DIR.glob("*.sql")):
            database.executescript(migration.read_text(encoding="utf-8"))

        shared = {
            row[1]
            for row in database.execute("PRAGMA table_info(native_shared_widgets)")
        }
        assert shared == {
            "widget_id", "owner_scope", "schema_version", "revision", "public_data",
            "cache_time", "status", "lease_token", "lease_until", "pending_revision",
            "pending_public_data", "last_error", "last_edit_at", "created_at", "updated_at",
        }

        viewer = {
            row[1]
            for row in database.execute("PRAGMA table_info(native_widget_viewer_state)")
        }
        assert viewer == {
            "target_key", "widget_id", "viewer_scope", "schema_version", "revision",
            "chat_data", "sync_status", "updated_at",
        }

        database.execute(
            "INSERT INTO native_shared_widgets "
            "(widget_id, owner_scope, public_data, created_at, updated_at) "
            "VALUES (?, 'owner', ?, 100, 100)",
            ("widget-12345678", '{"schema_version":1,"revision":1,"message":"public"}'),
        )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_shared_widgets "
                "(widget_id, owner_scope, public_data, created_at, updated_at) "
                "VALUES (?, 'other', '{}', 100, 100)",
                ("widget-22345678",),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_shared_widgets "
                "(widget_id, owner_scope, public_data, created_at, updated_at) "
                "VALUES (?, 'owner', ?, 100, 100)",
                ("widget-too-large", "x" * 1025),
            )

        database.execute(
            "INSERT INTO native_widget_viewer_state "
            "(target_key, widget_id, viewer_scope, revision, chat_data, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ("v1:" + "a" * 64, "widget-12345678", "user:123456789", 1, '{"liked":true}', 100),
        )
        # A second viewer gets a separate key/row for the same widget message.
        database.execute(
            "INSERT INTO native_widget_viewer_state "
            "(target_key, widget_id, viewer_scope, revision, chat_data, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ("v1:" + "b" * 64, "widget-12345678", "user:987654321", 1, '{"liked":false}', 100),
        )
        assert database.execute(
            "SELECT COUNT(*) FROM native_widget_viewer_state WHERE widget_id = ?",
            ("widget-12345678",),
        ).fetchone() == (2,)
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_widget_viewer_state "
                "(target_key, widget_id, viewer_scope, revision, chat_data, updated_at) "
                "VALUES (?, ?, 'user:123456789', 1, ?, 100)",
                ("v1:" + "c" * 64, "widget-12345678", "x" * 1025),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_widget_viewer_state "
                "(target_key, widget_id, viewer_scope, revision, chat_data, updated_at) "
                "VALUES (?, ?, 'user:0', 1, '{}', 100)",
                ("v1:" + "d" * 64, "widget-12345678"),
            )



def test_group_interaction_analytics_is_opt_in_pseudonymous_and_constrained():
    with sqlite3.connect(":memory:") as database:
        for migration in sorted(MIGRATION_DIR.glob("*.sql")):
            database.executescript(migration.read_text(encoding="utf-8"))

        settings_columns = {
            row[1] for row in database.execute("PRAGMA table_info(native_group_intel_settings)")
        }
        consent_columns = {
            row[1] for row in database.execute("PRAGMA table_info(native_group_intel_consents)")
        }
        edge_columns = {
            row[1] for row in database.execute("PRAGMA table_info(native_group_intel_edges)")
        }
        assert settings_columns == {"chat_id", "enabled", "retention_days", "enabled_at", "updated_at"}
        assert consent_columns == {"chat_id", "participant_key", "consent", "updated_at"}
        assert edge_columns == {"chat_id", "source_key", "target_key", "interaction_count", "first_seen", "last_seen"}
        assert not {"username", "phone", "display_name", "message_text", "raw_user_id"} & (
            settings_columns | consent_columns | edge_columns
        )

        chat_id = -1001234567890
        source_key = "a" * 64
        target_key = "b" * 64
        database.execute(
            "INSERT INTO native_group_intel_settings (chat_id, enabled, retention_days, enabled_at, updated_at) "
            "VALUES (?, 1, 14, 100, 100)",
            (chat_id,),
        )
        database.execute(
            "INSERT INTO native_group_intel_consents (chat_id, participant_key, consent, updated_at) "
            "VALUES (?, ?, 1, 100)",
            (chat_id, source_key),
        )
        database.execute(
            "INSERT INTO native_group_intel_consents (chat_id, participant_key, consent, updated_at) "
            "VALUES (?, ?, 1, 100)",
            (chat_id, target_key),
        )
        database.execute(
            "INSERT INTO native_group_intel_edges "
            "(chat_id, source_key, target_key, interaction_count, first_seen, last_seen) "
            "VALUES (?, ?, ?, 2, 100, 110)",
            (chat_id, source_key, target_key),
        )
        assert database.execute(
            "SELECT interaction_count FROM native_group_intel_edges WHERE chat_id = ?",
            (chat_id,),
        ).fetchone() == (2,)

        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_group_intel_settings (chat_id, enabled, retention_days, enabled_at, updated_at) "
                "VALUES (?, 1, 31, 100, 100)",
                (chat_id - 1,),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_group_intel_consents (chat_id, participant_key, consent, updated_at) "
                "VALUES (?, ?, 1, 100)",
                (chat_id, "not-a-hmac"),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_group_intel_consents (chat_id, participant_key, consent, updated_at) "
                "VALUES (?, ?, 2, 100)",
                (chat_id, "c" * 64),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_group_intel_edges "
                "(chat_id, source_key, target_key, interaction_count, first_seen, last_seen) "
                "VALUES (?, ?, ?, 1, 100, 110)",
                (chat_id, source_key, source_key),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_group_intel_edges "
                "(chat_id, source_key, target_key, interaction_count, first_seen, last_seen) "
                "VALUES (?, ?, ?, 0, 100, 110)",
                (chat_id, source_key, target_key),
            )
