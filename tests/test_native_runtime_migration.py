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
            "native_model_preferences",
            "native_conversation_sessions",
            "native_owner_session_state",
            "native_generation_state",
            "native_tool_audit",
            "native_owner_preferences",
            "native_business_connections",
            "native_business_auto_reply_preferences",
            "native_business_auto_reply_attempts",
            "native_business_reply_drafts",
            "native_business_quick_replies",
            "native_business_autonomy_preferences",
            "native_business_contact_policies",
            "native_business_customer_sessions",
            "native_business_style_examples",
            "native_business_automation_logs",
        }

        conversation_columns = {
            row[1]
            for row in database.execute("PRAGMA table_info(native_conversation_messages)")
        }
        assert "session_id" in conversation_columns

        model_columns = {
            row[1]
            for row in database.execute("PRAGMA table_info(native_model_preferences)")
        }
        assert model_columns == {"owner_scope", "model_id", "updated_at"}
        database.execute(
            "INSERT INTO native_model_preferences VALUES (?, ?, ?)",
            ("owner", "@cf/meta/llama-3.1-8b-instruct", 100),
        )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_model_preferences VALUES (?, ?, ?)",
                ("other", "@cf/meta/llama-3.1-8b-instruct", 100),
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
            "idx_native_conversation_session_created",
            "idx_native_generation_state_updated",
            "idx_native_tool_audit_scope_created",
            "idx_native_business_connections_owner",
            "idx_native_business_auto_reply_attempts_expiry",
            "idx_native_business_reply_drafts_expiry",
            "idx_native_business_contact_policies_policy",
            "idx_native_business_customer_sessions_expiry",
            "idx_native_business_style_examples_expiry",
            "idx_native_business_automation_logs_created",
            "idx_native_business_automation_logs_expiry",
        }

        business_connection_columns = {
            row[1]
            for row in database.execute("PRAGMA table_info(native_business_connections)")
        }
        assert business_connection_columns == {
            "connection_id", "business_user_id", "user_chat_id", "connected_at",
            "updated_at", "last_update_id", "is_enabled", "rights_json",
        }

        business_preferences_columns = {
            row[1]
            for row in database.execute("PRAGMA table_info(native_business_auto_reply_preferences)")
        }
        assert business_preferences_columns == {
            "owner_scope", "enabled", "reply_ciphertext", "cooldown_seconds", "ai_suggestions_enabled", "auto_read_enabled", "updated_at",
        }

        business_attempt_columns = {
            row[1]
            for row in database.execute("PRAGMA table_info(native_business_auto_reply_attempts)")
        }
        assert business_attempt_columns == {
            "connection_id", "customer_chat_hash", "last_update_id", "attempted_at", "outcome",
        }

        business_draft_columns = {
            row[1]
            for row in database.execute("PRAGMA table_info(native_business_reply_drafts)")
        }
        assert business_draft_columns == {
            "draft_id", "owner_scope", "update_id", "payload_ciphertext",
            "status", "expires_at", "created_at", "updated_at",
        }

        quick_reply_columns = {
            row[1]
            for row in database.execute("PRAGMA table_info(native_business_quick_replies)")
        }
        assert quick_reply_columns == {
            "owner_scope", "shortcut_key", "text_ciphertext", "created_at", "updated_at",
        }

        database.execute(
            "INSERT INTO native_business_auto_reply_preferences VALUES (?, 0, NULL, 14400, 0, 0, ?)",
            ("owner", 100),
        )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_business_auto_reply_preferences VALUES (?, 1, NULL, 14400, 0, 0, ?)",
                ("other", 100),
            )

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
            "INSERT INTO native_public_conversation_messages VALUES (?, ?, ?, ?, ?, ?)",
            ("m1", "user:123456789", 7, "user", "aes-gcm-ciphertext-1", 101),
        )
        database.execute(
            "INSERT INTO native_public_conversation_messages VALUES (?, ?, ?, ?, ?, ?)",
            ("m2", "user:123456789", 7, "assistant", "aes-gcm-ciphertext-2", 102),
        )
        # Different users may have the same Telegram update ID without sharing rows.
        database.execute(
            "INSERT INTO native_public_conversation_messages VALUES (?, ?, ?, ?, ?, ?)",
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
                "INSERT INTO native_public_conversation_messages VALUES (?, ?, ?, ?, ?, ?)",
                ("m4", "owner", 8, "user", "ciphertext", 104),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_public_conversation_messages VALUES (?, ?, ?, ?, ?, ?)",
                ("m5", "user:0", 8, "user", "ciphertext", 104),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_public_conversation_messages VALUES (?, ?, ?, ?, ?, ?)",
                ("m6", "user:123456789", 7, "user", "ciphertext-duplicate", 105),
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


def test_owner_session_migration_preserves_existing_history_and_seeds_default_session():
    migrations = sorted(MIGRATION_DIR.glob("*.sql"))
    by_name = {migration.name: migration for migration in migrations}
    session_migration = by_name["0006_owner_conversation_sessions.sql"]
    assert by_name["0007_generation_control.sql"] in migrations
    assert by_name["0008_tool_audit.sql"] in migrations
    assert by_name["0009_native_owner_preferences.sql"] in migrations

    with sqlite3.connect(":memory:") as database:
        for migration in migrations:
            if migration.name < session_migration.name:
                database.executescript(migration.read_text(encoding="utf-8"))

        database.execute(
            "INSERT INTO native_conversation_messages "
            "(message_id, owner_scope, update_id, role, payload_ciphertext, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ("existing", "owner", 100, "user", "encrypted-existing", 1000),
        )
        database.executescript(session_migration.read_text(encoding="utf-8"))

        assert database.execute(
            "SELECT session_id, payload_ciphertext FROM native_conversation_messages WHERE message_id = ?",
            ("existing",),
        ).fetchone() == ("default", "encrypted-existing")
        assert database.execute(
            "SELECT session_id, owner_scope, name FROM native_conversation_sessions"
        ).fetchall() == [("default", "owner", "گفت‌وگوی اصلی")]
        assert database.execute(
            "SELECT owner_scope, active_session_id FROM native_owner_session_state"
        ).fetchall() == [("owner", "default")]

        database.execute(
            "INSERT INTO native_conversation_sessions VALUES (?, ?, ?, ?, ?)",
            ("abc123def456", "owner", "Research", 1001, 1001),
        )
        database.execute(
            "UPDATE native_owner_session_state SET active_session_id = ? WHERE owner_scope = ?",
            ("abc123def456", "owner"),
        )
        database.execute(
            "INSERT INTO native_conversation_messages "
            "(message_id, owner_scope, update_id, session_id, role, payload_ciphertext, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("new", "owner", 101, "abc123def456", "user", "encrypted-new", 1002),
        )
        assert database.execute(
            "SELECT active_session_id FROM native_owner_session_state WHERE owner_scope = ?",
            ("owner",),
        ).fetchone() == ("abc123def456",)
        assert database.execute(
            "SELECT COUNT(*) FROM native_conversation_messages WHERE session_id = ?",
            ("default",),
        ).fetchone() == (1,)
        assert database.execute(
            "SELECT COUNT(*) FROM native_conversation_messages WHERE session_id = ?",
            ("abc123def456",),
        ).fetchone() == (1,)

        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_conversation_sessions VALUES (?, ?, ?, ?, ?)",
                ("invalid-id", "owner", "Invalid", 1003, 1003),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_conversation_sessions VALUES (?, ?, ?, ?, ?)",
                ("fedcba987654", "other", "Not owner", 1003, 1003),
            )
        database.executescript(migrations[-2].read_text(encoding="utf-8"))
        database.executescript(migrations[-1].read_text(encoding="utf-8"))


def test_generation_control_migration_is_account_scoped_and_contains_no_prompt_data():
    with sqlite3.connect(":memory:") as database:
        for migration in sorted(MIGRATION_DIR.glob("*.sql")):
            database.executescript(migration.read_text(encoding="utf-8"))

        columns = {
            row[1]
            for row in database.execute("PRAGMA table_info(native_generation_state)")
        }
        assert columns == {
            "owner_scope", "active_update_id", "chat_id", "status", "updated_at"
        }
        database.execute(
            "INSERT INTO native_generation_state VALUES (?, ?, ?, ?, ?)",
            ("owner", 501, 123456789, "running", 100),
        )
        database.execute(
            "INSERT INTO native_generation_state VALUES (?, ?, ?, ?, ?)",
            ("user:987654321", 502, 987654321, "cancelled", 101),
        )
        assert database.execute(
            "SELECT status FROM native_generation_state WHERE owner_scope = 'owner'"
        ).fetchone() == ("running",)
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_generation_state VALUES (?, ?, ?, ?, ?)",
                ("other", 503, 123, "running", 102),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_generation_state VALUES (?, ?, ?, ?, ?)",
                ("user:0", 504, 0, "running", 103),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_generation_state VALUES (?, ?, ?, ?, ?)",
                ("user:123456789", 505, 987654321, "unknown", 104),
            )


def test_tool_audit_is_scoped_and_never_stores_queries_or_results():
    with sqlite3.connect(":memory:") as database:
        for migration in sorted(MIGRATION_DIR.glob("*.sql")):
            database.executescript(migration.read_text(encoding="utf-8"))

        columns = {
            row[1]
            for row in database.execute("PRAGMA table_info(native_tool_audit)")
        }
        assert columns == {
            "owner_scope", "update_id", "tool_id", "status", "duration_ms", "created_at"
        }
        assert "query" not in columns
        assert "result" not in columns

        database.execute(
            "INSERT INTO native_tool_audit VALUES (?, ?, ?, ?, ?, ?)",
            ("owner", 601, "wikipedia.curated_lookup", "succeeded", 42, 100),
        )
        database.execute(
            "INSERT INTO native_tool_audit VALUES (?, ?, ?, ?, ?, ?)",
            ("user:987654321", 602, "calculator.evaluate", "succeeded", 1, 101),
        )
        assert database.execute(
            "SELECT tool_id, status FROM native_tool_audit WHERE owner_scope = 'owner'"
        ).fetchone() == ("wikipedia.curated_lookup", "succeeded")

        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_tool_audit VALUES (?, ?, ?, ?, ?, ?)",
                ("other", 603, "wikipedia.curated_lookup", "succeeded", 1, 102),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_tool_audit VALUES (?, ?, ?, ?, ?, ?)",
                ("owner", 604, "shell.run", "succeeded", 1, 103),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO native_tool_audit VALUES (?, ?, ?, ?, ?, ?)",
                ("owner", 605, "calculator.evaluate", "unknown", 1, 104),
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
