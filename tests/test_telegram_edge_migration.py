import sqlite3
from pathlib import Path

import pytest


MIGRATIONS_DIR = (
    Path(__file__).resolve().parents[1]
    / "cloudflare"
    / "telegram-edge"
    / "migrations"
)
MIGRATION_PATHS = sorted(MIGRATIONS_DIR.glob("*.sql"))


def test_initial_edge_migration_creates_application_schema_and_enforces_constraints():
    assert [path.name for path in MIGRATION_PATHS] == [
        "0001_initial.sql",
        "0002_queue_delivery_safety.sql",
        "0003_bridge_file_output.sql",
        "0004_telegram_audio_choices.sql",
        "0005_telegram_audio_transcriptions.sql",
        "0006_bridge_runtime_status.sql",
        "0007_bridge_hub_status.sql",
    ]

    with sqlite3.connect(":memory:") as database:
        for migration_path in MIGRATION_PATHS:
            database.executescript(migration_path.read_text(encoding="utf-8"))

        tables = {
            row[0]
            for row in database.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        assert tables == {
            "bridge_nonces",
            "telegram_jobs",
            "telegram_processed_updates",
            "telegram_sessions",
            "telegram_audio_choices",
            "telegram_audio_transcriptions",
            "bridge_runtime_status",
            "bridge_hub_status",
        }

        indexes = {
            row[0]
            for row in database.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='index' AND name NOT LIKE 'sqlite_autoindex_%'"
            )
        }
        assert indexes == {
            "idx_bridge_nonces_expires_at",
            "idx_telegram_jobs_pending",
            "idx_telegram_jobs_updated_at",
            "idx_telegram_jobs_quarantine",
            "idx_telegram_processed_updates_processed_at",
            "idx_telegram_audio_choices_expiry",
            "idx_telegram_audio_transcriptions_expiry",
        }
        assert "_cf_KV" not in tables

        heartbeat_columns = {
            row[1] for row in database.execute("PRAGMA table_info(bridge_runtime_status)")
        }
        assert heartbeat_columns == {"id", "last_seen_at"}
        database.execute(
            "INSERT INTO bridge_runtime_status (id, last_seen_at) VALUES (1, 123)"
        )
        assert database.execute(
            "SELECT last_seen_at FROM bridge_runtime_status WHERE id=1"
        ).fetchone() == (123,)

        hub_status_columns = {
            row[1] for row in database.execute("PRAGMA table_info(bridge_hub_status)")
        }
        assert hub_status_columns == {"id", "status", "scopes_json", "checked_at"}
        database.execute(
            "INSERT INTO bridge_hub_status (id, status, scopes_json, checked_at) VALUES (1, ?, ?, ?)",
            ("authenticated", '["status:read","tasks:read"]', 456),
        )
        assert database.execute(
            "SELECT status, scopes_json, checked_at FROM bridge_hub_status WHERE id=1"
        ).fetchone() == ("authenticated", '["status:read","tasks:read"]', 456)
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "UPDATE bridge_hub_status SET status='forged' WHERE id=1"
            )

        job_columns = {
            row[1] for row in database.execute("PRAGMA table_info(telegram_jobs)")
        }
        assert {
            "quarantined_at",
            "quarantine_reason",
            "output_delivered_at",
            "output_sha256",
        } <= job_columns

        choice_columns = {
            row[1] for row in database.execute("PRAGMA table_info(telegram_audio_choices)")
        }
        assert {
            "request_id", "original_update_id", "chat_id", "telegram_user_id",
            "payload_ciphertext", "state", "selected_profile", "queued_update_id",
            "expires_at", "created_at", "updated_at",
        } <= choice_columns

        transcription_columns = {
            row[1]
            for row in database.execute(
                "PRAGMA table_info(telegram_audio_transcriptions)"
            )
        }
        assert transcription_columns == {
            "request_id",
            "original_update_id",
            "chat_id",
            "telegram_user_id",
            "payload_ciphertext",
            "state",
            "expires_at",
            "created_at",
            "updated_at",
        }
        database.execute(
            "INSERT INTO telegram_audio_transcriptions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("stt-1", 7001, 123456789, 123456789, "encrypted-metadata", "pending", 900, 100, 100),
        )
        database.execute(
            "UPDATE telegram_audio_transcriptions SET state='processing' WHERE request_id=?",
            ("stt-1",),
        )
        database.execute(
            "UPDATE telegram_audio_transcriptions SET state='done' WHERE request_id=?",
            ("stt-1",),
        )
        assert database.execute(
            "SELECT state, payload_ciphertext FROM telegram_audio_transcriptions WHERE request_id=?",
            ("stt-1",),
        ).fetchone() == ("done", "encrypted-metadata")
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO telegram_audio_transcriptions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("stt-invalid-state", 7002, 123456789, 123456789, "ciphertext", "unknown", 900, 100, 100),
            )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO telegram_audio_transcriptions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("stt-duplicate-update", 7001, 123456789, 123456789, "ciphertext", "pending", 900, 100, 100),
            )
        valid_job = (
            "job-1",
            5001,
            123456789,
            123456789,
            '{"ciphertext":"opaque"}',
            "pending",
            0,
            None,
            0,
            100,
            100,
        )
        insert_job = (
            "INSERT INTO telegram_jobs "
            "(job_id, update_id, chat_id, telegram_user_id, payload_ciphertext, "
            "state, lease_until, lease_token_hash, attempts, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        )
        database.execute(insert_job, valid_job)
        output_state = database.execute(
            "SELECT output_delivered_at, output_sha256 FROM telegram_jobs WHERE job_id=?",
            ("job-1",),
        ).fetchone()
        assert tuple(output_state) == (None, None)

        database.execute(
            "UPDATE telegram_jobs SET quarantined_at=?, quarantine_reason=? WHERE job_id=?",
            (200, "delivery_unknown", "job-1"),
        )
        quarantine = database.execute(
            "SELECT quarantined_at, quarantine_reason FROM telegram_jobs WHERE job_id=?",
            ("job-1",),
        ).fetchone()
        assert tuple(quarantine) == (200, "delivery_unknown")

        with pytest.raises(sqlite3.IntegrityError):
            database.execute(insert_job, ("job-invalid-state", *valid_job[1:5], "unknown", *valid_job[6:]))

        with pytest.raises(sqlite3.IntegrityError):
            database.execute(insert_job, ("job-duplicate-update", *valid_job[1:]))

        database.execute(
            "INSERT INTO telegram_processed_updates "
            "(update_id, state, lease_until, processed_at) "
            "VALUES (?, ?, ?, ?)",
            (5001, "processing", 115, None),
        )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO telegram_processed_updates "
                "(update_id, state, lease_until, processed_at) "
                "VALUES (?, ?, ?, ?)",
                (5002, "unknown", 115, None),
            )

        database.execute(
            "INSERT INTO bridge_nonces (nonce_hash, expires_at) VALUES (?, ?)",
            ("nonce-hash", 220),
        )
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "INSERT INTO bridge_nonces (nonce_hash, expires_at) VALUES (?, ?)",
                ("nonce-hash", 221),
            )
