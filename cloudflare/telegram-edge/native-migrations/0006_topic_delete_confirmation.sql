-- One-time, short-lived confirmation tokens for private Topic deletion.
-- Bind the proof to the Telegram user scope, chat and exact topic; only the token hash is stored.

CREATE TABLE IF NOT EXISTS native_topic_delete_confirmations (
    confirmation_id TEXT PRIMARY KEY,
    owner_scope TEXT NOT NULL CHECK (
        owner_scope = 'owner' OR (
            substr(owner_scope, 1, 5) = 'user:' AND
            length(owner_scope) BETWEEN 6 AND 21 AND
            substr(owner_scope, 6, 1) GLOB '[1-9]' AND
            substr(owner_scope, 6) NOT GLOB '*[^0-9]*'
        )
    ),
    chat_id INTEGER NOT NULL CHECK (chat_id > 0),
    message_thread_id INTEGER NOT NULL CHECK (message_thread_id > 0),
    token_hash TEXT NOT NULL CHECK (
        length(token_hash) = 64 AND token_hash NOT GLOB '*[^0-9a-f]*'
    ),
    expires_at INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    UNIQUE (owner_scope, chat_id, message_thread_id)
);

CREATE INDEX IF NOT EXISTS idx_native_topic_delete_confirmations_expiry
    ON native_topic_delete_confirmations (expires_at ASC);
