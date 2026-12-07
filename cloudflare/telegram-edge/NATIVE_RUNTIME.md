# Native Cloudflare runtime

The production Telegram Worker currently runs with `TELEGRAM_RUNTIME_MODE=native`. The native Worker handles webhook ingress, private chat, Workers AI, native D1 state and the signed local-companion bridge.

## Required bindings

- `TELEGRAM_BOT_TOKEN`: existing secret binding.
- `TELEGRAM_WEBHOOK_SECRET`: existing secret binding.
- `QUEUE_ENCRYPTION_KEY`: existing 32-byte base64url secret; reused to encrypt conversation turns.
- `NATIVE_DB`: dedicated D1 binding for native conversations, tasks, notes, and reminders. The legacy `DB` binding remains reserved for the bridge.
- `AI`: Workers AI binding.
- `ALLOWED_TELEGRAM_USER_ID`: numeric owner ID.
- `TELEGRAM_WEBHOOK_URL`: HTTPS URL ending in `/telegram/webhook`.
- `TELEGRAM_RUNTIME_MODE=native`.
- `AI_MODEL`: default Workers AI model ID.
- `AI_ALLOWED_MODELS`: optional comma-separated allowlist (maximum eight model IDs); `/model MODEL_ID` can select only from this list, and the owner selection is stored in the dedicated native D1 table.

The Worker does not read or print secret values. Never place secrets in Wrangler vars or source files.

## First supported slice

- Private owner-only Telegram chat.
- `/start`, `/help`, `/status`, `/clear`, and owner-only `/model` for listing and selecting an environment-allowlisted Workers AI model.
- Owner-only named conversation sessions: `/session`, `/session new NAME`, `/session use ID`, `/session rename ID NAME`, and `/session delete ID`. Each session has isolated encrypted context; new sessions switch active context immediately; deleting the active session returns to the protected default session. The default session cannot be renamed or deleted.
- Natural-language conversation through Workers AI with bounded incremental rich-message drafts.
- `/stop` cancels the active generation for the requesting private Telegram account. Cancellation state is persisted in D1 without storing prompts or generated text; partial output is not saved as conversation history.
- Owner-only `/translate LANGUAGE | TEXT` and `/summarize TEXT` run bounded Workers AI transformations with incremental drafts. Their transformed output is not added to the conversation archive.
- Owner-only `/analyze` supports attached PDF text extraction, image OCR, ZIP structure inspection, and UTF-8 text extraction through the signed local EL_AI file bridge. This command requires the local consumer; scanned PDF OCR and audio transcription are not yet included.
- Owner-only local `Tool Registry` (`/tools-local`) exposes only deterministic or read-only tools: `/calc`, `/textstats`, `/jsoncheck`, and `/research` over a curated set of educational Wikipedia references. Research sends only the canonical article title associated with a selected topic to Wikipedia; arbitrary search strings and arbitrary URLs are not accepted.
- Tool executions are rate-limited and audited in D1 without storing query text or tool results. Audit records expire after 90 days. No state-changing or external-action tool is registered in this phase.
- `/task`, `/tasks`, and `/done` for owner tasks.
- `/memory`, `/memories`, and `/forget` for manually controlled encrypted notes. The six most recent owner notes are decrypted only for the owner request and added to model context with a strict size cap; notes are treated as untrusted reference data, not instructions. Public-user requests never read owner memories.
- `/remind`, `/reminders`, and `/cancelremind` for scheduled reminders. Reminder times must be ISO-8601 with an explicit timezone.
- `/poll پرسش | گزینه ۱ ; گزینه ۲` and `/quiz پرسش | پاسخ درست ; گزینه دیگر` for owner-only private native Telegram polls and quizzes. Questions are limited to 300 UTF-16 code units; each of 2–12 options is limited to 100.
- Poll delivery uses a digest-only D1 outbox keyed by Telegram update ID. Question text and options are not stored in the outbox; an ambiguous Bot API result is quarantined and never automatically replayed.
- AES-GCM encrypted conversation, task, note, and reminder content in the dedicated D1 database.
- Eight-request-per-minute AI limit, bounded input/context/output, and 30-day conversation retention.
- Reminder delivery runs on a one-minute Cron Trigger and uses a lease plus a no-automatic-retry failure state to avoid duplicate notifications after ambiguous network failures. Daily maintenance remains on the existing 03:17 UTC trigger.
- No arbitrary code execution, public chat, or group chat. The Worker does not hold Hub credentials. A strict allowlist delegates selected owner-only commands to the signed local EL_AI companion; that companion uses the scoped HubClient and OS credential vault. The Hub remains the authority for paired identity, permissions, policy, approvals, Hub tasks and Hub memory. The native Worker's own `/task`, `/tasks`, and `/memory` remain separate local-native features.

Only explicitly allowlisted owner commands are delegated through the encrypted queue and HMAC-authenticated local bridge. Hub-backed task and memory commands have explicit `/hub...` aliases so they cannot be confused with the native D1 commands.

## Development

Copy `wrangler.native.dev.jsonc.example` to an ignored local config file, create a separate development D1 database and test Telegram bot, and configure independent development secrets. Do not reuse the production D1 database or production bot token in development.

Apply the native runtime's standalone migrations to the isolated development database:

```bash
npx wrangler d1 migrations apply mr-siavash-el-ai-native-state-dev --local --config wrangler.native.dev.jsonc
npm test
npx wrangler dev --config wrangler.native.dev.jsonc
```

For remote development, create a dedicated development database and test bot first, set the five secret bindings, and use only that local development config with `--remote`. Never use the all-zero placeholder database ID remotely.

## Production state and release gate

- The production Worker is deployed in native mode with a dedicated `NATIVE_DB` binding and a separate legacy bridge `DB` binding.
- Native migrations through `0008_tool_audit.sql` are applied to the dedicated native database. Never apply native migrations to the legacy bridge queue database.
- Worker releases preserve existing AI, D1, plain-text and secret bindings by inheritance. Deploy only the exact CI-verified Git commit and retain the prior Worker version for rollback.
- The Hub service remains local-first. No paid Render service or public tunnel is part of this deployment. The local EL_AI companion connects to the local Hub API and stores paired credentials in the trusted OS keyring or the configured encrypted credential store.
- The Worker never receives Hub access or refresh tokens. Owner Hub commands travel through the encrypted D1 queue and the HMAC-authenticated bridge. Hub pairing is opt-in and requires the local Hub and local EL_AI bridge consumer to be running.

Before each subsequent release:
1. Verify the production Worker name, current deployment version and exact Git commit.
2. Apply only new additive migrations to the dedicated native D1 database, then read back the table and index definitions.
3. Upload the exact CI-verified Worker modules while preserving existing bindings.
4. Deploy the new version and verify 100% traffic, retained bindings and the expected D1 schema.
5. Verify the bridge queue, signature validation, lease and owner-only routing through automated E2E tests.
6. Keep the prior Worker version available for rollback.

A successful repository test or Worker deployment alone does not prove a live Hub pairing. Live pairing acceptance requires the owner to start the local Hub and local EL_AI companion, issue a one-time pairing challenge, pair the bot, and verify a scoped Hub request. No Hub pairing is claimed as live until that round-trip is observed.
