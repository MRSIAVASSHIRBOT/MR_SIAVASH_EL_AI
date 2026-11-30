-- Initial schema for the isolated Cloudflare-native EL_AI runtime.
-- This migration belongs to the dedicated native database, not the legacy bridge D1.

CREATE TABLE IF NOT EXISTS native_conversation_messages (
    message_id TEXT PRIMARY KEY,
    owner_scope TEXT NOT NULL CHECK (owner_scope = 'owner'),
    update_id INTEGER NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    payload_ciphertext TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    UNIQUE (update_id, role)
);

CREATE INDEX IF NOT EXISTS idx_native_conversation_scope_created
    ON native_conversation_messages (owner_scope, created_at DESC);

CREATE TABLE IF NOT EXISTS native_rate_limits (
    owner_scope TEXT PRIMARY KEY CHECK (owner_scope = 'owner'),
    window_start INTEGER NOT NULL,
    request_count INTEGER NOT NULL CHECK (request_count >= 0)
);
