-- Privacy-preserving audit for explicitly invoked allowlisted tools.
-- Query text and tool output are deliberately not persisted.

CREATE TABLE IF NOT EXISTS native_tool_audit (
    owner_scope TEXT NOT NULL CHECK (
        owner_scope = 'owner'
        OR (
            length(owner_scope) BETWEEN 6 AND 22
            AND owner_scope GLOB 'user:[1-9]*'
            AND substr(owner_scope, 6) NOT GLOB '*[^0-9]*'
        )
    ),
    update_id INTEGER NOT NULL CHECK (update_id >= 0),
    tool_id TEXT NOT NULL CHECK (tool_id IN (
        'calculator.evaluate', 'text.count', 'json.validate', 'wikipedia.curated_lookup'
    )),
    status TEXT NOT NULL CHECK (status IN ('succeeded', 'failed', 'rejected')),
    duration_ms INTEGER NOT NULL CHECK (duration_ms >= 0),
    created_at INTEGER NOT NULL CHECK (created_at >= 0),
    PRIMARY KEY (owner_scope, update_id)
);

CREATE INDEX IF NOT EXISTS idx_native_tool_audit_scope_created
    ON native_tool_audit (owner_scope, created_at DESC);
