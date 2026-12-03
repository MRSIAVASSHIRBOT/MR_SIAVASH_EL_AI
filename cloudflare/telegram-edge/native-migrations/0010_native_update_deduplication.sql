-- Keep Telegram webhook idempotency inside the isolated native D1 database.
-- The legacy bridge database remains separate and is not required by native-only mode.

CREATE TABLE IF NOT EXISTS native_processed_updates (
    update_id INTEGER PRIMARY KEY,
    state TEXT NOT NULL CHECK (state IN ('processing', 'retry', 'done')),
    lease_until INTEGER NOT NULL,
    processed_at INTEGER
);

CREATE INDEX IF NOT EXISTS idx_native_processed_updates_processed_at
    ON native_processed_updates (processed_at);
