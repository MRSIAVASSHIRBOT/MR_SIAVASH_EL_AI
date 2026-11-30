# Native Cloudflare runtime

The native runtime is selected with `TELEGRAM_RUNTIME_MODE=native`. The default remains the legacy bridge mode until the production release is explicitly approved and verified.

## Required bindings

- `TELEGRAM_BOT_TOKEN`: existing secret binding.
- `TELEGRAM_WEBHOOK_SECRET`: existing secret binding.
- `QUEUE_ENCRYPTION_KEY`: existing 32-byte base64url secret; reused to encrypt conversation turns.
- `NATIVE_DB`: dedicated D1 binding for native conversation data. The legacy `DB` binding remains reserved for the bridge.
- `AI`: Workers AI binding.
- `ALLOWED_TELEGRAM_USER_ID`: numeric owner ID.
- `TELEGRAM_WEBHOOK_URL`: HTTPS URL ending in `/telegram/webhook`.
- `TELEGRAM_RUNTIME_MODE=native`.
- `AI_MODEL`: optional Workers AI model ID.

The Worker does not read or print secret values. Never place secrets in Wrangler vars or source files.

## First supported slice

- Private owner-only Telegram chat.
- `/start`, `/help`, `/status`, and `/clear`.
- Natural-language conversation through Workers AI.
- AES-GCM encrypted conversation history in D1.
- Eight-request-per-minute AI limit, bounded input/context/output, and 30-day conversation retention.
- No tools, arbitrary code execution, Hub integration, EL_AGENT integration, public chat, or group chat.

Commands outside this slice are explicitly reported as unsupported rather than being forwarded to the legacy bridge.

## Development

Copy `wrangler.native.dev.jsonc.example` to an ignored local config file, create a separate development D1 database and test Telegram bot, and configure independent development secrets. Do not reuse the production D1 database or production bot token in development.

Apply the native runtime's standalone migration to the isolated development database:

```bash
npx wrangler d1 migrations apply mr-siavash-el-ai-native-state-dev --local --config wrangler.native.dev.jsonc
npm test
npx wrangler dev --config wrangler.native.dev.jsonc
```

For remote development, create a dedicated development database and test bot first, set the five secret bindings, and use only that local development config with `--remote`. Never use the all-zero placeholder database ID remotely.

## Production release gate

The current production Worker does not yet have a Workers AI binding or a verified `TELEGRAM_WEBHOOK_URL` variable. Create a dedicated native D1 database and apply only `native-migrations/0001_native_runtime.sql`; do not migrate or repurpose the legacy bridge database. Before native mode can be enabled:

1. Verify the exact production Worker name and current deployment version.
2. Create a dedicated D1 database for native conversations and apply `native-migrations/0001_native_runtime.sql` to that database only.
3. Add `NATIVE_DB` and `AI` bindings plus non-secret runtime/webhook vars while preserving all current secret bindings by inheritance.
4. Deploy the exact CI-verified commit with `TELEGRAM_RUNTIME_MODE=legacy_bridge` first.
5. Verify `/health`, `/ready`, the current webhook URL, and legacy bridge routes before switching modes.
6. Enable native mode only after the new bindings and D1 schema have been read back successfully.
7. Verify an owner-only private-message round-trip while the PC is offline, and confirm non-owner/group messages are ignored and `/clear` works.
8. Retain the previous Worker version and legacy bridge mode as rollback.

A successful repository test or Worker readiness response alone is not end-to-end acceptance.
