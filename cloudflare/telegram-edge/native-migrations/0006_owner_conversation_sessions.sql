-- Owner-only conversation sessions. Existing conversation rows are preserved
-- and assigned to the default session by the new column's default value.

ALTER TABLE native_conversation_messages
    ADD COLUMN session_id TEXT NOT NULL DEFAULT 'default'
    CHECK (
        session_id = 'default'
        OR (length(session_id) = 12 AND session_id NOT GLOB '*[^a-f0-9]*')
    );

CREATE INDEX IF NOT EXISTS idx_native_conversation_session_created
    ON native_conversation_messages (owner_scope, session_id, created_at DESC);

CREATE TABLE IF NOT EXISTS native_conversation_sessions (
    session_id TEXT PRIMARY KEY CHECK (
        session_id = 'default'
        OR (length(session_id) = 12 AND session_id NOT GLOB '*[^a-f0-9]*')
    ),
    owner_scope TEXT NOT NULL CHECK (owner_scope = 'owner'),
    name TEXT NOT NULL COLLATE NOCASE CHECK (length(name) BETWEEN 1 AND 48),
    created_at INTEGER NOT NULL CHECK (created_at >= 0),
    updated_at INTEGER NOT NULL CHECK (updated_at >= 0),
    UNIQUE (owner_scope, name)
);

CREATE TABLE IF NOT EXISTS native_owner_session_state (
    owner_scope TEXT PRIMARY KEY CHECK (owner_scope = 'owner'),
    active_session_id TEXT NOT NULL CHECK (
        active_session_id = 'default'
        OR (length(active_session_id) = 12 AND active_session_id NOT GLOB '*[^a-f0-9]*')
    ),
    updated_at INTEGER NOT NULL CHECK (updated_at >= 0)
);

INSERT OR IGNORE INTO native_conversation_sessions
    (session_id, owner_scope, name, created_at, updated_at)
VALUES ('default', 'owner', 'گفت‌وگوی اصلی', unixepoch(), unixepoch());

INSERT OR IGNORE INTO native_owner_session_state
    (owner_scope, active_session_id, updated_at)
VALUES ('owner', 'default', unixepoch());
