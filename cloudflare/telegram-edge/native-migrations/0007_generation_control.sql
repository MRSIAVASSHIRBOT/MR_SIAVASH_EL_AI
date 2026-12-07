-- Durable, account-scoped cancellation state for one active native AI generation.
-- No prompt or response content is stored in this control record.

CREATE TABLE IF NOT EXISTS native_generation_state (
    owner_scope TEXT PRIMARY KEY CHECK (
        owner_scope = 'owner'
        OR (
            length(owner_scope) BETWEEN 6 AND 22
            AND owner_scope GLOB 'user:[1-9]*'
            AND substr(owner_scope, 6) NOT GLOB '*[^0-9]*'
        )
    ),
    active_update_id INTEGER NOT NULL CHECK (active_update_id >= 0),
    chat_id INTEGER NOT NULL CHECK (chat_id > 0),
    status TEXT NOT NULL CHECK (status IN ('running', 'cancelled', 'completed', 'failed')),
    updated_at INTEGER NOT NULL CHECK (updated_at >= 0)
);

CREATE INDEX IF NOT EXISTS idx_native_generation_state_updated
    ON native_generation_state (updated_at DESC);
