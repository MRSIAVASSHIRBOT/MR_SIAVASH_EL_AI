-- Owner-scoped Telegram Business connection metadata and opt-in away replies.
-- Customer message bodies and raw Telegram updates are never stored.

CREATE TABLE IF NOT EXISTS native_business_connections (
    connection_id TEXT PRIMARY KEY NOT NULL CHECK (length(connection_id) BETWEEN 1 AND 256),
    business_user_id INTEGER NOT NULL CHECK (typeof(business_user_id) = 'integer' AND business_user_id > 0),
    user_chat_id INTEGER NOT NULL CHECK (typeof(user_chat_id) = 'integer' AND user_chat_id > 0),
    connected_at INTEGER NOT NULL CHECK (typeof(connected_at) = 'integer' AND connected_at > 0),
    updated_at INTEGER NOT NULL CHECK (typeof(updated_at) = 'integer' AND updated_at >= 0),
    last_update_id INTEGER NOT NULL CHECK (typeof(last_update_id) = 'integer' AND last_update_id >= 0),
    is_enabled INTEGER NOT NULL CHECK (is_enabled IN (0, 1)),
    rights_json TEXT NOT NULL CHECK (length(rights_json) <= 4096)
);

CREATE INDEX IF NOT EXISTS idx_native_business_connections_owner
    ON native_business_connections (business_user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS native_business_auto_reply_preferences (
    owner_scope TEXT PRIMARY KEY NOT NULL CHECK (owner_scope = 'owner'),
    enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    reply_ciphertext TEXT CHECK (reply_ciphertext IS NULL OR length(reply_ciphertext) <= 24000),
    cooldown_seconds INTEGER NOT NULL DEFAULT 14400 CHECK (
        typeof(cooldown_seconds) = 'integer' AND cooldown_seconds BETWEEN 3600 AND 86400
    ),
    ai_suggestions_enabled INTEGER NOT NULL DEFAULT 0 CHECK (ai_suggestions_enabled IN (0, 1)),
    auto_read_enabled INTEGER NOT NULL DEFAULT 0 CHECK (auto_read_enabled IN (0, 1)),
    updated_at INTEGER NOT NULL CHECK (typeof(updated_at) = 'integer' AND updated_at >= 0)
);

CREATE TABLE IF NOT EXISTS native_business_auto_reply_attempts (
    connection_id TEXT NOT NULL,
    customer_chat_hash TEXT NOT NULL CHECK (length(customer_chat_hash) = 64),
    last_update_id INTEGER NOT NULL CHECK (typeof(last_update_id) = 'integer' AND last_update_id >= 0),
    attempted_at INTEGER NOT NULL CHECK (typeof(attempted_at) = 'integer' AND attempted_at >= 0),
    outcome TEXT NOT NULL CHECK (outcome IN ('sending', 'sent', 'delivery_unknown')),
    PRIMARY KEY (connection_id, customer_chat_hash)
);

CREATE INDEX IF NOT EXISTS idx_native_business_auto_reply_attempts_expiry
    ON native_business_auto_reply_attempts (attempted_at);

-- Temporary encrypted owner-approved AI reply drafts. Customer identifiers and
-- message IDs are encrypted together with the draft payload; the raw customer
-- message is never stored.
CREATE TABLE IF NOT EXISTS native_business_reply_drafts (
    draft_id TEXT PRIMARY KEY NOT NULL CHECK (length(draft_id) = 12),
    owner_scope TEXT NOT NULL CHECK (owner_scope = 'owner'),
    update_id INTEGER NOT NULL CHECK (typeof(update_id) = 'integer' AND update_id >= 0),
    payload_ciphertext TEXT NOT NULL CHECK (length(payload_ciphertext) <= 12000),
    status TEXT NOT NULL CHECK (status IN ('pending', 'sending', 'sent', 'dismissed', 'delivery_unknown')),
    expires_at INTEGER NOT NULL CHECK (typeof(expires_at) = 'integer' AND expires_at >= 0),
    created_at INTEGER NOT NULL CHECK (typeof(created_at) = 'integer' AND created_at >= 0),
    updated_at INTEGER NOT NULL CHECK (typeof(updated_at) = 'integer' AND updated_at >= 0),
    UNIQUE (owner_scope, update_id)
);

CREATE INDEX IF NOT EXISTS idx_native_business_reply_drafts_expiry
    ON native_business_reply_drafts (expires_at, status);

-- Owner-scoped, encrypted text snippets that can be sent as replies to an
-- explicitly selected Business message.
CREATE TABLE IF NOT EXISTS native_business_quick_replies (
    owner_scope TEXT NOT NULL CHECK (owner_scope = 'owner'),
    shortcut_key TEXT NOT NULL CHECK (length(shortcut_key) BETWEEN 1 AND 24),
    text_ciphertext TEXT NOT NULL CHECK (length(text_ciphertext) <= 12000),
    created_at INTEGER NOT NULL CHECK (typeof(created_at) = 'integer' AND created_at >= 0),
    updated_at INTEGER NOT NULL CHECK (typeof(updated_at) = 'integer' AND updated_at >= 0),
    PRIMARY KEY (owner_scope, shortcut_key)
);
