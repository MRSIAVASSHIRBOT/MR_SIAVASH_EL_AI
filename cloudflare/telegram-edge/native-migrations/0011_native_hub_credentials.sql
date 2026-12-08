-- Encrypted Native Worker credential envelope for the canonical HUB connector.
-- Only one owner-bound EL_AI Native Worker client is stored. Raw access/refresh
-- tokens and granted scopes are encrypted by the Worker with an HKDF-derived
-- AES-GCM key; this table never stores plaintext credentials.

CREATE TABLE IF NOT EXISTS native_hub_credentials (
    credential_id TEXT PRIMARY KEY NOT NULL CHECK (credential_id = 'owner'),
    ciphertext TEXT NOT NULL CHECK (length(ciphertext) BETWEEN 1 AND 12000),
    generation INTEGER NOT NULL DEFAULT 1 CHECK (typeof(generation) = 'integer' AND generation >= 1),
    updated_at INTEGER NOT NULL CHECK (typeof(updated_at) = 'integer' AND updated_at >= 0)
);
