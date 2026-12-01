# EL_AI conversation sessions

## Scope and status

E3 adds a consent-based, owner-private conversation history primitive to the canonical local Python polling runtime. It is intentionally local to EL_AI. The feature does not create a shared database and does not call HUB or any model provider.

The first integrated channel is `/site`: after the owner explicitly enables capture, EL_AI stores only successful `/site` user/assistant exchanges. Ordinary owner messages, public-user messages, attachments, failed Gateway requests, and command text are not stored. The Cloudflare bridge runtime does not expose this command.

## Owner commands

- `/session`: show consent, capture state, active session and session count.
- `/session enable`: explicitly consent to local history capture.
- `/session list`: list saved sessions and IDs.
- `/session new [TITLE]`: create and activate a session.
- `/session title TITLE`: rename the active session.
- `/session use SESSION_ID`: select a saved session.
- `/session history [1..20]`: show the latest exchanges from the active session.
- `/session pause`: stop new history capture without deleting existing data.
- `/session resume`: resume capture under the prior consent.
- `/session delete ACTIVE CONFIRM`: delete the active session.
- `/session delete ALL CONFIRM`: delete all saved sessions and withdraw consent.

The command menu and help text expose the feature to the configured owner only. The runtime checks owner authorization again before dispatch.

## Data handling

State is stored in `EL_AI_STATE_DIR/conversation-sessions.json`. The JSON schema is versioned and strictly validated. Reads reject symlinks where supported, non-regular files, oversized content, malformed entries and overly broad POSIX file permissions. Writes use an atomic replacement, fsync, a private parent directory and mode `0600` on POSIX.

The file is **plaintext at rest**, not application-encrypted. Enabling capture therefore means accepting local storage of the saved text under the host account's filesystem protections. No history is sent to HUB or copied into the public Gateway request. Public Gateway requests retain the exact `{"message": "<current message>"}` request shape.

Limits: 100 user records; 10 sessions per user; 40 stored messages per session (20 user/assistant exchanges); 1,200 characters per user message; 3,000 characters per assistant message; 80 characters per title; 30-day inactivity retention. Expired sessions are purged during store access. Telegram `update_id` prevents duplicate storage when an update is replayed.

## Relationship to the Cloudflare-native runtime

The Cloudflare-native Worker has a separate encrypted rolling conversation context stored in its D1 table and consumed by that Worker’s owner model path. This local Python session store is independent: it is not synchronized to the Worker archive and its `/session` commands do not inspect, pause, or delete the Worker’s D1 records. Use the existing native Worker archive/search tools for that runtime. The two transports must not be presented as one shared conversation database.

## Context-window contract and limitations

`ConversationStore.recent_context()` exposes only the active session's last eight messages, bounded to 6,000 characters. It is a local primitive for a future explicitly approved private consumer. E3 does **not** yet inject this context or the E2 profile into an LLM prompt. EL_AI currently has no integrated private multi-turn model response path in this runtime. The public Site Gateway remains stateless and receives only the current message. Consequently, this release provides durable session organization and retrieval, not automatic multi-turn reasoning.

Deleting state revokes consent and removes the current file content through normal filesystem replacement. It is not a forensic secure-erase guarantee for storage media, snapshots or backups.
