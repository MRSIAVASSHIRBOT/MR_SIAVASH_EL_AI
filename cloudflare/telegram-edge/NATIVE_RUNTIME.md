# Native Cloudflare runtime

The native runtime is selected with `TELEGRAM_RUNTIME_MODE=native`. The default remains the legacy bridge mode until the production release is explicitly approved and verified.

## Required bindings

- `TELEGRAM_BOT_TOKEN`: existing secret binding.
- `TELEGRAM_WEBHOOK_SECRET`: existing secret binding.
- `QUEUE_ENCRYPTION_KEY`: existing 32-byte base64url secret; reused to encrypt conversation turns.
- `NATIVE_DB`: dedicated D1 binding for native conversations, tasks, notes, reminders, Shared Widgets, and native webhook update idempotency. Native-only readiness, webhook handling and Cron use this binding; the legacy `DB` binding is optional and reserved for Bridge/file-processing commands.
- `AI`: Workers AI binding.
- `ALLOWED_TELEGRAM_USER_ID`: numeric owner ID.
- `TELEGRAM_WEBHOOK_URL`: HTTPS URL ending in `/telegram/webhook`.
- `TELEGRAM_RUNTIME_MODE=native`.
- `AI_MODEL`: optional Workers AI model ID.

The Worker does not read or print secret values. Never place secrets in Wrangler vars or source files.

The isolated remote development D1 database `mr-siavash-el-ai-dev` (EU jurisdiction, ID `a2da93ba-7237-410b-9fd3-f31f72e7c205`) now has 14 application tables. Migration `0010_native_update_deduplication.sql` was applied as idempotent DDL through the Cloudflare D1 API; its four columns, required index, empty row count, and all 11 `checkNativeSchema` SQL probes were read back successfully. The `d1_migrations` ledger still contains ten filenames through `0009_shared_widget_state.sql`: direct SQL execution does not register a Wrangler migration. The Wrangler CLI `d1 migrations list` has not been independently run. Run `wrangler d1 migrations apply mr-siavash-el-ai-dev --remote --config wrangler.native.dev.jsonc` to reapply the `IF NOT EXISTS` DDL idempotently and register migration 0010 with Wrangler before deploying. This database is development-only; no production D1 migration was run.

## First supported slice

- Private owner-only Telegram chat.
- `/start`, `/help`, `/status`, and `/clear`.
- Natural-language conversation through Workers AI.
- `/task`, `/tasks`, and `/done` for owner tasks.
- `/memory`, `/memories`, and `/forget` for manually controlled encrypted notes.
- `/remind`, `/reminders`, and `/cancelremind` for scheduled reminders. Reminder times must be ISO-8601 with an explicit timezone.
- `/poll پرسش | گزینه ۱ ; گزینه ۲` and `/quiz پرسش | پاسخ درست ; گزینه دیگر` for owner-only private native Telegram polls and quizzes. Questions are limited to 300 UTF-16 code units; each of 2–12 options is limited to 100.
- Poll delivery uses a digest-only D1 outbox keyed by Telegram update ID. Question text and options are not stored in the outbox; an ambiguous Bot API result is quarantined and never automatically replayed.
- AES-GCM encrypted conversation, task, note, and reminder content in the dedicated D1 database.
- Eight-request-per-minute AI limit, bounded input/context/output, and 30-day conversation retention.
- Reminder delivery runs on a one-minute Cron Trigger and uses a lease plus a no-automatic-retry failure state to avoid duplicate notifications after ambiguous network failures. Daily maintenance remains on the existing 03:17 UTC trigger.
- No tools, arbitrary code execution, Hub integration, EL_AGENT integration, public chat, or group chat.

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

The production Worker now has the Workers AI binding, the verified webhook URL variable, and a dedicated native D1 binding. Native migrations `0001_native_runtime.sql`, `0002_productivity.sql`, `0002z_public_user_rate_limits.sql`, `0003_native_poll_deliveries.sql`, `0004_public_user_dashboard.sql`, `0005_private_topic_isolation.sql`, `0006_topic_delete_confirmation.sql`, `0007_generation_stop_controls.sql`, `0008_bot_invite_audit.sql`, `0009_shared_widget_state.sql`, and `0010_native_update_deduplication.sql` must be applied in filename order to that dedicated database only; do not migrate or repurpose the legacy bridge database. Before each subsequent production release:

1. Verify the exact production Worker name and current deployment version.
2. Create a dedicated D1 database for native conversations and apply all files under `native-migrations/` in filename order to that database only.
3. Add `NATIVE_DB` and `AI` bindings plus non-secret runtime/webhook vars while preserving all current secret bindings by inheritance.
4. Deploy the exact CI-verified commit with `TELEGRAM_RUNTIME_MODE=legacy_bridge` first.
5. Verify `/health`, `/ready`, the current webhook URL, and legacy bridge routes before switching modes.
6. Enable native mode only after the new bindings and D1 schema have been read back successfully.
7. Verify an owner-only private-message round-trip while the PC is offline, and confirm non-owner/group messages are ignored and `/clear` works.
8. Retain the previous Worker version and legacy bridge mode as rollback.

A successful repository test or Worker readiness response alone is not end-to-end acceptance.
