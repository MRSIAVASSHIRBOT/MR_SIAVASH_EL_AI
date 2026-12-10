-- Stores only a non-secret projection of the locally verified Hub pairing state.
-- Hub credentials remain in the EL_AI operating-system vault and never enter Cloudflare.
CREATE TABLE IF NOT EXISTS bridge_hub_status (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  status TEXT NOT NULL CHECK (status IN ('authenticated', 'not_paired', 'disabled', 'unavailable', 'scope_missing')),
  scopes_json TEXT NOT NULL,
  checked_at INTEGER NOT NULL
);
