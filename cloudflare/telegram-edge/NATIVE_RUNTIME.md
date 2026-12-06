# Native Cloudflare runtime

The native runtime is selected with `TELEGRAM_RUNTIME_MODE=native`. The currently active EL_AI Cloudflare Worker is already running in native mode. New source and D1 schema changes still require their own development validation and production release gate; this branch does not change the active Worker.

## Required bindings

- `TELEGRAM_BOT_TOKEN`: existing secret binding.
- `TELEGRAM_WEBHOOK_SECRET`: existing secret binding.
- `QUEUE_ENCRYPTION_KEY`: existing 32-byte base64url secret; reused to encrypt conversation turns.
- `NATIVE_DB`: dedicated D1 binding for native conversations, tasks, notes, reminders, Shared Widgets, native webhook update idempotency, consent-gated group interaction counters, and privacy-minimized daily owner usage aggregates. Native-only readiness, webhook handling and Cron use this binding; the legacy `DB` binding is optional and reserved for Bridge/file-processing commands.
- `AI`: Workers AI binding.
- `ALLOWED_TELEGRAM_USER_ID`: numeric owner ID.
- `TELEGRAM_WEBHOOK_URL`: HTTPS URL ending in `/telegram/webhook`.
- `TELEGRAM_RUNTIME_MODE=native`.
- `AI_MODEL`: optional Workers AI model ID.

The Worker does not read or print secret values. Never place secrets in Wrangler vars or source files.

The isolated remote development D1 database `mr-siavash-el-ai-dev` (EU jurisdiction, ID `a2da93ba-7237-410b-9fd3-f31f72e7c205`) now has the 0010 and 0011 schema applied through the Cloudflare D1 API. Read-only verification confirms the `native_processed_updates` columns/index, all three group analytics tables, and an empty analytics dataset. The `d1_migrations` ledger now contains 12 ordered entries through `0011_group_interaction_consent.sql`; the 0010 ledger entry was reconciled only after its existing table and index were verified. Migration `0012_native_usage_analytics.sql` is present in source but has not been applied to this development database. The Wrangler CLI `d1 migrations list` has not yet been independently run. This database is development-only; no production D1 migration was run.

## First supported slice

- Private owner-only Telegram chat.
- `/start`, `/help`, `/status`, and `/clear`.
- Natural-language conversation through Workers AI.
- `/task`, `/tasks`, and `/done` for owner tasks.
- `/memory`, `/memories`, and `/forget` for manually controlled encrypted notes.
- `/remind`, `/reminders`, and `/cancelremind` for scheduled reminders. Reminder times must be ISO-8601 with an explicit timezone.
- Owner-only `/analytics` reports privacy-minimized daily usage totals and fixed categories over the last 30 UTC days.
- `/poll پرسش | گزینه ۱ ; گزینه ۲` and `/quiz پرسش | پاسخ درست ; گزینه دیگر` for owner-only private native Telegram polls and quizzes. Questions are limited to 300 UTF-16 code units; each of 2–12 options is limited to 100.
- Poll delivery uses a digest-only D1 outbox keyed by Telegram update ID. Question text and options are not stored in the outbox; an ambiguous Bot API result is quarantined and never automatically replayed.
- AES-GCM encrypted conversation, task, note, and reminder content in the dedicated D1 database.
- Eight-request-per-minute AI limit, bounded input/context/output, and 30-day conversation retention.
- Reminder delivery runs on a one-minute Cron Trigger and uses a lease plus a no-automatic-retry failure state to avoid duplicate notifications after ambiguous network failures. Daily maintenance remains on the existing 03:17 UTC trigger.
- No general AI conversation in groups, unrestricted group history, arbitrary code execution, Hub integration, or EL_AGENT integration. The only group path is the narrow opt-in `/intel` metrics workflow documented below.

Commands outside this slice are explicitly reported as unsupported rather than being forwarded to the legacy bridge.

## Development

Copy `wrangler.native.dev.jsonc.example` to an ignored local config file, use the isolated development D1 database `mr-siavash-el-ai-dev`, and configure a separate test Telegram bot with independent development secrets. Do not reuse the production D1 database or production bot token in development.

Apply the native runtime's standalone migrations to the isolated development database:

```bash
npx wrangler d1 migrations apply mr-siavash-el-ai-dev --local --config wrangler.native.dev.jsonc
npm test
npx wrangler dev --config wrangler.native.dev.jsonc
```

For remote development, set `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, `QUEUE_ENCRYPTION_KEY`, and `WEBHOOK_SETUP_SECRET` as Wrangler secrets through interactive prompts. Then run `npx wrangler d1 migrations apply mr-siavash-el-ai-dev --remote --config wrangler.native.dev.jsonc`, verify with `npx wrangler d1 migrations list mr-siavash-el-ai-dev --remote --config wrangler.native.dev.jsonc`, and deploy only with `npx wrangler deploy --config wrangler.native.dev.jsonc`. Never use the production bot token or a production database in this flow.

## Production release gate

The production Worker now has the Workers AI binding, the verified webhook URL variable, and a dedicated native D1 binding. Native migrations `0001_native_runtime.sql`, `0002_productivity.sql`, `0002z_public_user_rate_limits.sql`, `0003_native_poll_deliveries.sql`, `0004_public_user_dashboard.sql`, `0005_private_topic_isolation.sql`, `0006_topic_delete_confirmation.sql`, `0007_generation_stop_controls.sql`, `0008_bot_invite_audit.sql`, `0009_shared_widget_state.sql`, `0010_native_update_deduplication.sql`, `0011_group_interaction_consent.sql`, and `0012_native_usage_analytics.sql` must be applied in filename order to that dedicated database only; do not migrate or repurpose the legacy bridge database. Before each subsequent production release:

1. Verify the exact production Worker name and current deployment version.
2. Create a dedicated D1 database for native conversations and apply all files under `native-migrations/` in filename order to that database only.
3. Add `NATIVE_DB` and `AI` bindings plus non-secret runtime/webhook vars while preserving all current secret bindings by inheritance.
4. Deploy the exact CI-verified commit with `TELEGRAM_RUNTIME_MODE=legacy_bridge` first.
5. Verify `/health`, `/ready`, the current webhook URL, and legacy bridge routes before switching modes.
6. Enable native mode only after the new bindings and D1 schema have been read back successfully.
7. Verify an owner-only private-message round-trip while the PC is offline, and confirm non-owner/group messages are ignored and `/clear` works.
8. Retain the previous Worker version and legacy bridge mode as rollback.

A successful repository test or Worker readiness response alone is not end-to-end acceptance.


## Consent-gated group interaction metrics

The Worker accepts only a narrow group update subset for this feature; ordinary group messages are not forwarded to the AI conversation or private archive.

- A group administrator enables metrics with `/intel enable`. Both the requesting account and the bot must be administrators. `/intel disable` disables the feature and deletes that group's settings, consents and interaction edges.
- Each participant separately opts in with `/intel consent on`. A text reply is counted only if the sender and the replied-to participant both have active consent; media payloads are ignored. `/intel consent off` removes the participant's consent and all associated edges. `/intel status` reports only the caller's own status.
- The system stores only directed reply counters and timestamps. It does not store message text, names, usernames, phone numbers, or raw user IDs. Participant IDs are converted to per-group HMAC-SHA-256 pseudonyms using an HKDF-SHA-256-derived per-group key from the existing encryption master secret; the master key is not reused directly as the HMAC key.
- `/intel graph` is administrator-only, requires at least five consenting participants and sends a vector SVG graph with per-report random node labels only to the requesting administrator's private bot chat. If document upload is unavailable, the Worker sends the anonymized edge list as text to that same private chat. The group receives only a generic notice; if private delivery fails, the Worker posts no graph data to the group. No Telegram profile identifiers are displayed.
- The retention window is 14 days. The scheduled cleanup deletes older edges; consent records expire after 30 days.
- No historical group messages are fetched. Telegram's own privacy mode and update-delivery rules remain unchanged, so the report describes only reply updates that Telegram actually delivers to the bot and may be incomplete.
- This is not a user-search, phone-number lookup, username-history, or cross-group profiling feature.

Migration: `0011_group_interaction_consent.sql`.

## Owner usage analytics

- `/analytics` is available only in the configured owner's private chat.
- Only the owner's private updates contribute to the aggregate. Public users and group messages are excluded.
- Each stored row contains a UTC day, one fixed category, an aggregate count and an update timestamp. No user/chat ID, Telegram update ID, command string, message text, username or media metadata is stored.
- The webhook's existing `native_processed_updates` claim prevents a duplicate Telegram update from reaching the analytics increment twice.
- Counters saturate at 1,000,000 per category/day. Scheduled cleanup retains the last 30 UTC days.
- Migration: `0012_native_usage_analytics.sql`. It must be applied to the isolated development D1 database before this command becomes available in that environment; it has not been applied to production.
