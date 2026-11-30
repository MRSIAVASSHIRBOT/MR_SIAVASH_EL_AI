-- Permit isolated public-user and global AI rate-limit counters.
-- Preserve the existing owner counter; do not alter owner conversation/task/memory/reminder data.
CREATE TABLE native_rate_limits_public (
    owner_scope TEXT PRIMARY KEY CHECK (
        owner_scope = 'owner'
        OR owner_scope = 'global'
        OR (
            substr(owner_scope, 1, 5) = 'user:'
            AND length(substr(owner_scope, 6)) BETWEEN 1 AND 16
            AND substr(owner_scope, 6) NOT GLOB '*[^0-9]*'
            AND CAST(substr(owner_scope, 6) AS INTEGER) > 0
        )
    ),
    window_start INTEGER NOT NULL,
    request_count INTEGER NOT NULL CHECK (request_count >= 0)
);

INSERT INTO native_rate_limits_public (owner_scope, window_start, request_count)
SELECT owner_scope, window_start, request_count FROM native_rate_limits;

DROP TABLE native_rate_limits;
ALTER TABLE native_rate_limits_public RENAME TO native_rate_limits;
