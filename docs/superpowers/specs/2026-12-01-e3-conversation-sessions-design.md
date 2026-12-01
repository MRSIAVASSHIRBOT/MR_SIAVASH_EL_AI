# E3 — Conversation Sessions Design

## Goal

Add a durable, bounded, consent-based conversation session lifecycle to EL_AI without changing the existing public Gateway contract or crossing the HUB ownership boundary.

## Design decisions

1. **Local-first owner scope.** The first vertical is limited to the configured Telegram owner in the local Python polling runtime. Cloudflare bridge and public-user history are out of scope.
2. **Explicit consent.** No conversation content is saved until `/session enable`. Pause stops new capture. Resume requires prior consent. Delete-all removes session state and withdraws consent.
3. **Narrow capture point.** Only successful owner `/site` exchanges are recorded. The public Gateway receives the current message only; session history, E2 preferences, HUB data and other private state are never forwarded.
4. **Durable bounded storage.** Versioned JSON state, strict validation, no-follow reads where supported, atomic writes, POSIX `0600`, 10 sessions per owner, 40 messages per session and 30-day inactivity expiry.
5. **Session identity and topic state.** Sessions have canonical UUIDs, timestamps, selectable active state and a manually supplied or first-message-derived title.
6. **Bounded context contract.** Local consumers may request up to eight recent messages or 6,000 characters. This API is not wired into model prompts in this slice.
7. **Idempotency.** Telegram update IDs prevent duplicate exchange insertion when an update is replayed.

## Non-goals

- Do not turn the public Website Gateway into a stateful/private endpoint.
- Do not forward profile fields, history, credentials or Hub state to public services.
- Do not claim automatic multi-turn model reasoning before a private model consumer is integrated.
- Do not implement cross-device synchronization, shared databases or Cloudflare bridge session persistence.
- Do not promise forensic erasure of data after normal file deletion.

## Acceptance

- Public users cannot view or mutate owner sessions.
- No storage occurs before explicit consent.
- Owner-only command/menu/help surfaces remain isolated.
- Successful owner `/site` exchanges are persisted only while capture is enabled.
- Update replay does not duplicate exchanges.
- Retention, size, session-count, message-count and context-window limits are tested.
- Existing Gateway contract tests continue to assert a request body containing only the current message.
