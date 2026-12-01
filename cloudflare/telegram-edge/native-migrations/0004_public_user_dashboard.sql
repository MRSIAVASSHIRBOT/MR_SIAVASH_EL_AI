-- Per-user private conversation history, disabled by default.
-- Each public Telegram account can only address rows under its own user_scope.
-- Conversation content remains AES-GCM encrypted by the existing queue encryption key.

CREATE TABLE IF NOT EXISTS native_public_history_preferences (
    user_scope TEXT PRIMARY KEY CHECK (
        substr(user_scope, 1, 5) = 'user:'
        AND length(substr(user_scope, 6)) BETWEEN 1 AND 16
        AND substr(user_scope, 6) NOT GLOB '*[^0-9]*'
        AND CAST(substr(user_scope, 6) AS INTEGER) > 0
    ),
    enabled INTEGER NOT NULL CHECK (enabled = 1),
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS native_public_conversation_messages (
    message_id TEXT PRIMARY KEY,
    user_scope TEXT NOT NULL CHECK (
        substr(user_scope, 1, 5) = 'user:'
        AND length(substr(user_scope, 6)) BETWEEN 1 AND 16
        AND substr(user_scope, 6) NOT GLOB '*[^0-9]*'
        AND CAST(substr(user_scope, 6) AS INTEGER) > 0
    ),
    update_id INTEGER NOT NULL CHECK (update_id >= 0),
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    payload_ciphertext TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    UNIQUE (user_scope, update_id, role)
);

CREATE INDEX IF NOT EXISTS idx_native_public_conversation_scope_created
    ON native_public_conversation_messages (user_scope, created_at DESC);
