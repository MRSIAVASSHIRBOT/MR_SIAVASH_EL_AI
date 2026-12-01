-- Fixed owner-only response preferences for the Cloudflare-native EL_AI runtime.
-- Store a preset key, never free-form prompt text or conversation content.

CREATE TABLE IF NOT EXISTS native_owner_preferences (
    owner_scope TEXT PRIMARY KEY NOT NULL CHECK (owner_scope = 'owner'),
    response_style TEXT NOT NULL CHECK (
        response_style IN ('balanced', 'concise', 'technical')
    ),
    updated_at INTEGER NOT NULL CHECK (
        typeof(updated_at) = 'integer' AND updated_at >= 0
    )
);
