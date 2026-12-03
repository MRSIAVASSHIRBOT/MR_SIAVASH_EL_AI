-- Track active streamed AI drafts so Telegram stop-generation updates
-- can cancel only the matching private chat and Topic.
CREATE TABLE IF NOT EXISTS native_generation_controls (
    owner_scope TEXT NOT NULL CHECK (
        owner_scope = 'owner' OR (
            substr(owner_scope, 1, 5) = 'user:' AND
            length(owner_scope) BETWEEN 6 AND 21 AND
            substr(owner_scope, 6, 1) GLOB '[1-9]' AND
            substr(owner_scope, 6) NOT GLOB '*[^0-9]*'
        )
    ),
    chat_id INTEGER NOT NULL CHECK (chat_id > 0),
    message_thread_id INTEGER NOT NULL DEFAULT 0 CHECK (message_thread_id >= 0),
    draft_id INTEGER NOT NULL CHECK (draft_id > 0),
    state TEXT NOT NULL CHECK (state IN ('running', 'stopped')),
    expires_at INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (owner_scope, chat_id, message_thread_id, draft_id)
);

CREATE INDEX IF NOT EXISTS idx_native_generation_controls_expiry
    ON native_generation_controls (expires_at ASC);
