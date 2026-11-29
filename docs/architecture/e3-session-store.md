# E3 Session Store Foundation

## Scope
This increment introduces the encrypted persistence primitive for Telegram conversation sessions. It is intentionally not yet wired into response generation; the runtime must not silently retain conversation text until an explicit retention policy and user-facing controls are connected.

## Guarantees
- AES-256-GCM authenticated encryption for message payloads.
- Keyed HMAC scope digests; raw Telegram user/chat/thread identifiers are not stored.
- Separate sessions per user, chat, and optional message thread.
- Only user and assistant messages are accepted; system/tool payloads are excluded.
- 40-message history cap, 8,000-character per-message cap, 512 KiB encrypted payload cap.
- Configurable TTL between 60 seconds and 30 days; expired sessions are discarded on read and can be pruned.
- The SQLite `updated_at` index value is bound into AES-256-GCM associated data; timestamp tampering invalidates the encrypted row, and future timestamps fail closed.
- Explicit scoped clear operation.
- SQLite transaction serialization for concurrent writers.
- Symlink rejection and restrictive database file permissions on POSIX.

## Integration gate
Before enabling this store in the Telegram runtime:
1. Add a secret-manager-backed 32-byte key configuration. Never generate a production key at startup or fall back to plaintext.
2. Define user-facing local-session deletion semantics separately from Hub memory commands.
3. Append user and assistant messages only after access checks; exclude commands, credentials, and multimodal payloads unless separately reviewed.
4. Connect bounded history to a conversation provider behind an explicit feature flag.
5. Add lifecycle pruning, migration/version checks, privacy documentation, and end-to-end tests.


## Encrypted timestamp format

The authenticated-data format is version 2 and binds the exact stored `updated_at` float representation to the scope digest. Prototype rows created with the earlier scope-only AAD format are not trusted or migrated because their retention timestamp was unauthenticated; initialization from schema version 1 deletes those rows and advances the database to version 2. This foundation is still not connected to runtime retention.
