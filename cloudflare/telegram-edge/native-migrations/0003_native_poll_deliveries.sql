-- Digest-only, owner-scoped outbox for native Telegram poll/quiz delivery.
-- Poll question and option text are deliberately never persisted in this table.

CREATE TABLE IF NOT EXISTS native_poll_deliveries (
    update_id INTEGER PRIMARY KEY CHECK (update_id >= 0),
    owner_scope TEXT NOT NULL CHECK (owner_scope = 'owner'),
    payload_digest TEXT NOT NULL CHECK (
        length(payload_digest) = 64
        AND payload_digest NOT GLOB '*[^a-f0-9]*'
    ),
    status TEXT NOT NULL CHECK (status IN ('pending', 'sending', 'sent', 'failed')),
    message_id INTEGER,
    failure_reason TEXT CHECK (failure_reason IS NULL OR length(failure_reason) BETWEEN 1 AND 64),
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    CHECK (
        (status = 'sent' AND message_id IS NOT NULL AND message_id > 0 AND failure_reason IS NULL)
        OR (status = 'failed' AND message_id IS NULL AND failure_reason IS NOT NULL)
        OR (status IN ('pending', 'sending') AND message_id IS NULL AND failure_reason IS NULL)
    )
);

CREATE INDEX IF NOT EXISTS idx_native_poll_deliveries_created
    ON native_poll_deliveries (created_at);
