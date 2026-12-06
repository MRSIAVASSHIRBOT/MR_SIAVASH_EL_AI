-- Privacy-minimized owner usage analytics for the native Telegram runtime.
-- No Telegram IDs, chat IDs, update IDs, command strings, message text, or usernames are stored.

CREATE TABLE IF NOT EXISTS native_usage_daily_aggregates (
    day_utc TEXT NOT NULL CHECK (
        length(day_utc) = 10 AND date(day_utc) = day_utc
    ),
    category TEXT NOT NULL CHECK (
        category IN (
            'conversation',
            'productivity',
            'media',
            'files',
            'games',
            'telegram',
            'agent',
            'other'
        )
    ),
    event_count INTEGER NOT NULL DEFAULT 1 CHECK (
        event_count BETWEEN 1 AND 1000000
    ),
    updated_at INTEGER NOT NULL CHECK (updated_at > 0),
    PRIMARY KEY (day_utc, category)
) WITHOUT ROWID;
