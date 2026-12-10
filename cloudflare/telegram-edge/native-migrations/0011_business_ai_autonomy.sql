-- Encrypted Telegram Business customer context and owner-controlled AI automation.
-- Customer chat IDs and conversation text are never stored in plaintext.

CREATE TABLE IF NOT EXISTS native_business_autonomy_preferences (
    owner_scope TEXT PRIMARY KEY NOT NULL CHECK (owner_scope = 'owner'),
    autonomy_level TEXT NOT NULL DEFAULT 'off' CHECK (
        autonomy_level IN ('off', 'draft', 'allowlist', 'all')
    ),
    style_learning_enabled INTEGER NOT NULL DEFAULT 0 CHECK (style_learning_enabled IN (0, 1)),
    updated_at INTEGER NOT NULL CHECK (typeof(updated_at) = 'integer' AND updated_at >= 0)
);

CREATE TABLE IF NOT EXISTS native_business_contact_policies (
    connection_id TEXT NOT NULL CHECK (length(connection_id) BETWEEN 1 AND 256),
    customer_chat_hash TEXT NOT NULL CHECK (length(customer_chat_hash) = 64),
    policy TEXT NOT NULL CHECK (policy IN ('allowed', 'blocked')),
    updated_at INTEGER NOT NULL CHECK (typeof(updated_at) = 'integer' AND updated_at >= 0),
    PRIMARY KEY (connection_id, customer_chat_hash)
);

CREATE INDEX IF NOT EXISTS idx_native_business_contact_policies_policy
    ON native_business_contact_policies (policy, updated_at DESC);

CREATE TABLE IF NOT EXISTS native_business_customer_sessions (
    connection_id TEXT NOT NULL CHECK (length(connection_id) BETWEEN 1 AND 256),
    customer_chat_hash TEXT NOT NULL CHECK (length(customer_chat_hash) = 64),
    context_ciphertext TEXT NOT NULL CHECK (length(context_ciphertext) BETWEEN 1 AND 16000),
    last_update_id INTEGER NOT NULL CHECK (typeof(last_update_id) = 'integer' AND last_update_id >= 0),
    disclosure_sent INTEGER NOT NULL DEFAULT 0 CHECK (disclosure_sent IN (0, 1)),
    updated_at INTEGER NOT NULL CHECK (typeof(updated_at) = 'integer' AND updated_at >= 0),
    expires_at INTEGER NOT NULL CHECK (typeof(expires_at) = 'integer' AND expires_at >= 0),
    PRIMARY KEY (connection_id, customer_chat_hash)
);

CREATE INDEX IF NOT EXISTS idx_native_business_customer_sessions_expiry
    ON native_business_customer_sessions (expires_at);

CREATE TABLE IF NOT EXISTS native_business_style_examples (
    owner_scope TEXT NOT NULL CHECK (owner_scope = 'owner'),
    sample_id TEXT NOT NULL CHECK (length(sample_id) BETWEEN 1 AND 64),
    sample_ciphertext TEXT NOT NULL CHECK (length(sample_ciphertext) BETWEEN 1 AND 12000),
    created_at INTEGER NOT NULL CHECK (typeof(created_at) = 'integer' AND created_at >= 0),
    expires_at INTEGER NOT NULL CHECK (typeof(expires_at) = 'integer' AND expires_at >= 0),
    PRIMARY KEY (owner_scope, sample_id)
);

CREATE INDEX IF NOT EXISTS idx_native_business_style_examples_expiry
    ON native_business_style_examples (owner_scope, expires_at, created_at DESC);

CREATE TABLE IF NOT EXISTS native_business_automation_logs (
    log_id INTEGER PRIMARY KEY AUTOINCREMENT,
    connection_id TEXT NOT NULL CHECK (length(connection_id) BETWEEN 1 AND 256),
    customer_chat_hash TEXT NOT NULL CHECK (length(customer_chat_hash) = 64),
    update_id INTEGER NOT NULL UNIQUE CHECK (typeof(update_id) = 'integer' AND update_id >= 0),
    outcome TEXT NOT NULL CHECK (outcome IN (
        'processing',
        'sent',
        'escalated',
        'skipped_blocked',
        'skipped_allowlist',
        'paused',
        'rate_limited',
        'failed',
        'delivery_unknown'
    )),
    reason_code TEXT CHECK (reason_code IS NULL OR length(reason_code) <= 100),
    model_id TEXT CHECK (model_id IS NULL OR length(model_id) <= 120),
    created_at INTEGER NOT NULL CHECK (typeof(created_at) = 'integer' AND created_at >= 0),
    expires_at INTEGER NOT NULL CHECK (typeof(expires_at) = 'integer' AND expires_at >= 0)
);

CREATE INDEX IF NOT EXISTS idx_native_business_automation_logs_created
    ON native_business_automation_logs (created_at DESC);

CREATE INDEX IF NOT EXISTS idx_native_business_automation_logs_expiry
    ON native_business_automation_logs (expires_at);
