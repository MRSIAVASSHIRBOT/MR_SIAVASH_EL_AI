-- Records the last authenticated Local Bridge pull.
-- This is a liveness signal only; it does not prove HUB pairing or authorization.
CREATE TABLE IF NOT EXISTS bridge_runtime_status (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  last_seen_at INTEGER NOT NULL
);
