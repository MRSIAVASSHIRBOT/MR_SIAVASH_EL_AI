# E3 — Conversation Sessions Implementation Plan

## Implemented in this slice

- Add `ConversationStore` with versioned local state, explicit consent, bounded retention, strict schema validation and atomic private-file writes.
- Add session list/new/title/use/history/pause/resume/delete commands.
- Expose the session commands only in the configured owner's local Telegram command menu and help.
- Record successful owner `/site` exchanges only when the owner has opted in.
- Add capability catalogue entry #59 as a partial feature, reflecting the missing private model-context consumer.
- Document persistence and public Gateway boundaries.

## Verification

- Unit coverage for consent, persistence, idempotency, session lifecycle, context bounds, expiry, malformed state and private permissions.
- Main-runtime tests for owner-only access and consent-gated storage.
- Existing Site Gateway tests remain authoritative for the request-body privacy boundary.
- Run the full repository CI matrix before marking the PR ready or merging.

## Deliberately deferred

- Feeding session history and E2 profile context into a private Hub/LLM response path.
- Public-user sessions and Cloudflare bridge implementation.
- Production Telegram bot activation and live-message acceptance.
- Encryption at rest and cross-device synchronization.
