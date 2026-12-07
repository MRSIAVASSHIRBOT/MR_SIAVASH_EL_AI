-- Short-lived, one-use owner-private transcription choices.
-- Audio remains on Telegram; only encrypted file metadata is stored here.
CREATE TABLE telegram_audio_transcriptions (
    request_id TEXT PRIMARY KEY,
    original_update_id INTEGER NOT NULL UNIQUE,
    chat_id INTEGER NOT NULL,
    telegram_user_id INTEGER NOT NULL,
    payload_ciphertext TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('pending', 'processing', 'done', 'expired')),
    expires_at INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE INDEX idx_telegram_audio_transcriptions_expiry
    ON telegram_audio_transcriptions (state, expires_at, updated_at);
