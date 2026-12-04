-- Consent-gated, group-scoped interaction counters.
-- Raw Telegram IDs, usernames, names, message text, and historical messages are never stored.

CREATE TABLE IF NOT EXISTS native_group_intel_settings (
    chat_id INTEGER PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    retention_days INTEGER NOT NULL DEFAULT 14 CHECK (retention_days BETWEEN 1 AND 30),
    enabled_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS native_group_intel_consents (
    chat_id INTEGER NOT NULL,
    participant_key TEXT NOT NULL CHECK (length(participant_key) = 64),
    consent INTEGER NOT NULL CHECK (consent IN (0, 1)),
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (chat_id, participant_key)
);

CREATE TABLE IF NOT EXISTS native_group_intel_edges (
    chat_id INTEGER NOT NULL,
    source_key TEXT NOT NULL CHECK (length(source_key) = 64),
    target_key TEXT NOT NULL CHECK (length(target_key) = 64),
    interaction_count INTEGER NOT NULL DEFAULT 1 CHECK (interaction_count > 0),
    first_seen INTEGER NOT NULL,
    last_seen INTEGER NOT NULL,
    PRIMARY KEY (chat_id, source_key, target_key),
    CHECK (source_key != target_key)
);

CREATE INDEX IF NOT EXISTS idx_native_group_intel_edges_recent
    ON native_group_intel_edges (chat_id, last_seen);
