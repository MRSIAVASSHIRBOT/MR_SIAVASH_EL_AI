-- Store only encrypted attachment metadata for short-lived owner-private audio choices.
-- Audio bytes remain in Telegram and are retrieved later through the existing signed Bridge.
CREATE TABLE telegram_audio_choices (
    request_id TEXT PRIMARY KEY,
    original_update_id INTEGER NOT NULL UNIQUE,
    chat_id INTEGER NOT NULL,
    telegram_user_id INTEGER NOT NULL,
    payload_ciphertext TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('pending', 'web_ready', 'processing', 'done', 'expired')),
    selected_profile TEXT CHECK (selected_profile IS NULL OR selected_profile IN ('3d', '8d')),
    queued_update_id INTEGER UNIQUE,
    expires_at INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE INDEX idx_telegram_audio_choices_expiry
    ON telegram_audio_choices (state, expires_at, updated_at);
