-- Durable, versioned Shared Widget state and per-message viewer state.
-- Public widget state is intentionally distinct from private viewer/chat state.
CREATE TABLE IF NOT EXISTS native_shared_widgets (
    widget_id TEXT PRIMARY KEY CHECK (
        length(widget_id) BETWEEN 1 AND 256
        AND widget_id NOT GLOB '*[^A-Za-z0-9_-]*'
    ),
    owner_scope TEXT NOT NULL CHECK (owner_scope = 'owner'),
    schema_version INTEGER NOT NULL DEFAULT 1 CHECK (schema_version >= 1),
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1),
    public_data TEXT NOT NULL DEFAULT '{}'
        CHECK (length(CAST(public_data AS BLOB)) <= 1024),
    cache_time INTEGER NOT NULL DEFAULT 30 CHECK (cache_time BETWEEN 5 AND 3600),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived', 'sync_pending')),
    lease_token TEXT,
    lease_until INTEGER NOT NULL DEFAULT 0 CHECK (lease_until >= 0),
    pending_revision INTEGER CHECK (pending_revision IS NULL OR pending_revision > revision),
    pending_public_data TEXT CHECK (
        pending_public_data IS NULL OR length(CAST(pending_public_data AS BLOB)) <= 1024
    ),
    last_error TEXT CHECK (last_error IS NULL OR length(last_error) <= 256),
    last_edit_at INTEGER NOT NULL DEFAULT 0 CHECK (last_edit_at >= 0),
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    CHECK (
        (pending_revision IS NULL AND pending_public_data IS NULL)
        OR (pending_revision IS NOT NULL AND pending_public_data IS NOT NULL)
    )
);

CREATE INDEX IF NOT EXISTS idx_native_shared_widgets_status_updated
    ON native_shared_widgets (status, updated_at DESC);

CREATE TABLE IF NOT EXISTS native_widget_viewer_state (
    target_key TEXT PRIMARY KEY CHECK (length(target_key) BETWEEN 1 AND 320),
    widget_id TEXT,
    viewer_scope TEXT NOT NULL CHECK (
        viewer_scope = 'owner' OR (
            substr(viewer_scope, 1, 5) = 'user:' AND
            length(viewer_scope) BETWEEN 6 AND 21 AND
            substr(viewer_scope, 6, 1) GLOB '[1-9]' AND
            substr(viewer_scope, 6) NOT GLOB '*[^0-9]*'
        )
    ),
    schema_version INTEGER NOT NULL DEFAULT 1 CHECK (schema_version >= 1),
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1),
    chat_data TEXT NOT NULL DEFAULT '{}'
        CHECK (length(CAST(chat_data AS BLOB)) <= 1024),
    sync_status TEXT NOT NULL DEFAULT 'synced' CHECK (sync_status IN ('pending', 'synced')),
    updated_at INTEGER NOT NULL,
    CHECK (widget_id IS NULL OR (length(widget_id) BETWEEN 1 AND 256 AND widget_id NOT GLOB '*[^A-Za-z0-9_-]*'))
);

CREATE INDEX IF NOT EXISTS idx_native_widget_viewer_state_scope_updated
    ON native_widget_viewer_state (viewer_scope, updated_at DESC);
