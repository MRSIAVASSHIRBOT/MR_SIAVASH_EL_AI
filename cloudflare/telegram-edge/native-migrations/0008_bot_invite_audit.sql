-- Minimal audit of users who granted private-chat write access via the owner's bot-invite link.
-- Do not persist profile names, message bodies, access tokens, or Web App payloads.
CREATE TABLE IF NOT EXISTS native_bot_invite_audit (
    update_id INTEGER PRIMARY KEY CHECK (update_id >= 0),
    invited_user_id INTEGER NOT NULL CHECK (invited_user_id > 0),
    chat_id INTEGER NOT NULL CHECK (chat_id > 0),
    inviter_user_id INTEGER NOT NULL CHECK (inviter_user_id > 0),
    created_at INTEGER NOT NULL CHECK (created_at > 0),
    CHECK (chat_id = invited_user_id)
);

CREATE INDEX IF NOT EXISTS idx_native_bot_invite_audit_inviter_created
    ON native_bot_invite_audit (inviter_user_id, created_at DESC);
