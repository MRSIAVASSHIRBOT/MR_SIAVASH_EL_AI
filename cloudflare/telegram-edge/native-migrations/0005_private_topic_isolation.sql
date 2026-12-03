-- Additive private-topic isolation for the native Telegram runtime.
-- Existing rows remain in the default conversation/topic (message_thread_id = 0).
-- Telegram user identity and owner_scope remain separate from topic identifiers.

ALTER TABLE native_conversation_messages
    ADD COLUMN message_thread_id INTEGER NOT NULL DEFAULT 0
    CHECK (message_thread_id >= 0);

CREATE INDEX IF NOT EXISTS idx_native_conversation_scope_thread_created
    ON native_conversation_messages (owner_scope, message_thread_id, created_at DESC);

ALTER TABLE native_public_conversation_messages
    ADD COLUMN message_thread_id INTEGER NOT NULL DEFAULT 0
    CHECK (message_thread_id >= 0);

CREATE INDEX IF NOT EXISTS idx_native_public_conversation_scope_thread_created
    ON native_public_conversation_messages (user_scope, message_thread_id, created_at DESC);

ALTER TABLE native_tasks
    ADD COLUMN message_thread_id INTEGER NOT NULL DEFAULT 0
    CHECK (message_thread_id >= 0);

CREATE INDEX IF NOT EXISTS idx_native_tasks_scope_thread_status_created
    ON native_tasks (owner_scope, message_thread_id, status, created_at DESC);

ALTER TABLE native_memory_items
    ADD COLUMN message_thread_id INTEGER NOT NULL DEFAULT 0
    CHECK (message_thread_id >= 0);

CREATE INDEX IF NOT EXISTS idx_native_memory_scope_thread_created
    ON native_memory_items (owner_scope, message_thread_id, created_at DESC);

ALTER TABLE native_reminders
    ADD COLUMN message_thread_id INTEGER NOT NULL DEFAULT 0
    CHECK (message_thread_id >= 0);

CREATE INDEX IF NOT EXISTS idx_native_reminders_scope_thread_due
    ON native_reminders (owner_scope, message_thread_id, status, due_at ASC);
