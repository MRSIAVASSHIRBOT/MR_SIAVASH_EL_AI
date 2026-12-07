CREATE TABLE IF NOT EXISTS native_model_preferences (
  owner_scope TEXT PRIMARY KEY CHECK (owner_scope = 'owner'),
  model_id TEXT NOT NULL CHECK (length(model_id) BETWEEN 1 AND 120),
  updated_at INTEGER NOT NULL CHECK (updated_at >= 0)
);
