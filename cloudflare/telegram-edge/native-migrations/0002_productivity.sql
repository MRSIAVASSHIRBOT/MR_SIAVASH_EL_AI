-- Additive productivity schema for the Cloudflare-native EL_AI runtime.
-- User-generated text is encrypted by the Worker before it is stored.

CREATE TABLE IF NOT EXISTS native_tasks (
    task_id TEXT PRIMARY KEY,
    owner_scope TEXT NOT NULL CHECK (owner_scope = 'owner'),
    title_ciphertext TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('open', 'done')),
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_native_tasks_status_created
    ON native_tasks (owner_scope, status, created_at DESC);

CREATE TABLE IF NOT EXISTS native_memory_items (
    memory_id TEXT PRIMARY KEY,
    owner_scope TEXT NOT NULL CHECK (owner_scope = 'owner'),
    content_ciphertext TEXT NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_native_memory_created
    ON native_memory_items (owner_scope, created_at DESC);

CREATE TABLE IF NOT EXISTS native_reminders (
    reminder_id TEXT PRIMARY KEY,
    owner_scope TEXT NOT NULL CHECK (owner_scope = 'owner'),
    payload_ciphertext TEXT NOT NULL,
    due_at INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'sending', 'sent', 'cancelled', 'failed')),
    lease_until INTEGER NOT NULL DEFAULT 0,
    failure_reason TEXT,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    sent_at INTEGER
);

CREATE INDEX IF NOT EXISTS idx_native_reminders_due
    ON native_reminders (owner_scope, status, due_at ASC);
