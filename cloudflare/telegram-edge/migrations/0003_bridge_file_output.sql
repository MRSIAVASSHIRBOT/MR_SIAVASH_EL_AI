-- Durable at-most-once file-output checkpoint for signed Telegram Bridge deliveries.
-- Additive only; existing text jobs remain valid and default to no file output.
ALTER TABLE telegram_jobs ADD COLUMN output_delivered_at INTEGER;
ALTER TABLE telegram_jobs ADD COLUMN output_sha256 TEXT;
