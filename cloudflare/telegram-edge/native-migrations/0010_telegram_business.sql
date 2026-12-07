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
    reply_ciphertext TEXT CHECK (reply_ciphertext IS NULL OR length(reply_ciphertext) <= 12000),
    cooldown_seconds INTEGER NOT NULL DEFAULT 14400 CHECK (
        typeof(cooldown_seconds) = 'integer' AND cooldown_seconds BETWEEN 3600 AND 86400
    ),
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
