# Cloudflare-native EL_AI Runtime Design

Date: 2026-11-30
Status: implementation proposal on an isolated feature branch

## Intent

Provide an independently running Telegram assistant on Cloudflare Workers, so the owner can use the bot while the Dell PC is offline. The runtime owns Telegram webhook intake, owner authorization, conversation handling, bounded persistence, and scheduled work. This phase deliberately does not connect to EL_AGENT or MR_SIAVASH_HUB_AI.

## Goals

- Reuse the existing Telegram webhook endpoint and inherit the existing secret bindings without exposing or copying secret values.
- Keep the currently deployed Worker source and D1 data recoverable; preserve the legacy bridge routes behind an explicit runtime mode.
- Add a native runtime mode with a Cloudflare Workers AI binding and dedicated D1 persistence.
- Restrict all private assistant commands and stored data to the configured owner in private Telegram chats.
- Store conversation content encrypted at rest using the existing 32-byte queue encryption key.
- Bound input, model context, output, storage retention, and per-owner request rate.
- Add automated tests for authorization, replay handling, encrypted persistence, AI errors, and scheduled delivery.
- Keep all production deployment and webhook changes behind exact-head CI and migration verification.

## Non-goals

- No EL_AGENT or HUB connection in this phase.
- No arbitrary shell, Python, file-system, camera, microphone, clipboard, keyboard, or mouse control.
- No public multi-user chat or group-chat support.
- No external model provider credentials or paid third-party model fallback.
- No claim that every Python capability has been ported in this first runtime slice.

## Approaches considered

1. Keep the existing Python bridge consumer: lowest migration cost, but violates the requirement that the bot operate while the PC is offline.
2. Replace the existing Worker outright: direct but unnecessarily risks the current live endpoint and legacy bridge.
3. Add a native runtime mode to the existing Worker: selected because it reuses the already-bound Telegram secrets and webhook URL, adds an explicit mode switch, preserves the bridge as a rollback path, and avoids a second bot token transfer.

## Architecture

Telegram -> existing Cloudflare Worker webhook -> owner/private-chat gate -> native runtime dispatcher -> Workers AI + D1.

The existing /bridge/pull and /bridge/complete routes remain available only for legacy compatibility. The native runtime is enabled by the non-secret TELEGRAM_RUNTIME_MODE=native variable. The default remains legacy_bridge until the production release gate is explicitly completed.

## Data and privacy

- The dedicated native dedicated native D1 database stores a single owner scope rather than raw Telegram user IDs in conversation records.
- Conversation message payloads are AES-GCM encrypted before insertion; the encryption key is read only from the existing secret binding.
- Update IDs are used only for idempotency and are not logged with message content.
- Logs contain event names and coarse failure categories only, never prompts, responses, Telegram IDs, or secrets.
- Clear/delete operations are owner-only and scoped to the current owner's data.
- A bounded retention policy removes old conversation rows during scheduled maintenance.

## Model execution

Use the Workers AI binding through env.AI.run(). The model identifier is a non-secret environment variable with a documented default and can be changed without code edits. The runtime sends a bounded system instruction and a small, bounded conversation window. It does not expose tools or execute model-generated code.

## Release and rollback

- Implement and test on an isolated Git branch.
- Apply additive D1 migrations only after confirming the target database and current schema.
- Add the AI binding and non-secret runtime/webhook variables without reading or changing existing secret values.
- Deploy only after CI and migration checks pass.
- Register or change the Telegram webhook only after the deployed endpoint passes health/readiness and Telegram read-back is available.
- Roll back by setting TELEGRAM_RUNTIME_MODE=legacy_bridge and restoring the previous Worker version if native acceptance fails.

## Acceptance

The first acceptance slice is complete only when an owner-only private Telegram message receives an AI response through the deployed Worker while the PC is offline; duplicate updates are not processed twice; conversation storage is encrypted; non-owner and group messages are ignored; /clear removes only the owner's conversation; and the deployment can be rolled back without losing the legacy bridge.
