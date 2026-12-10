-- Encrypted request/response channel for owner-only Mini App reads from HUB.
-- The Worker stores only encrypted payloads/results; Local Bridge owns HUB access.
CREATE TABLE IF NOT EXISTS mini_app_hub_requests (
  request_id TEXT PRIMARY KEY,
  telegram_user_id INTEGER NOT NULL,
  action TEXT NOT NULL CHECK (action IN ('list_todos', 'list_memory')),
  payload_ciphertext TEXT NOT NULL,
  result_ciphertext TEXT,
  state TEXT NOT NULL CHECK (state IN ('pending', 'leased', 'completed', 'failed')),
  lease_until INTEGER NOT NULL DEFAULT 0,
  lease_token_hash TEXT,
  attempts INTEGER NOT NULL DEFAULT 0,
  error_code TEXT,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_mini_app_hub_requests_pending
  ON mini_app_hub_requests(state, lease_until, created_at);
CREATE INDEX IF NOT EXISTS idx_mini_app_hub_requests_owner
  ON mini_app_hub_requests(telegram_user_id, created_at);
