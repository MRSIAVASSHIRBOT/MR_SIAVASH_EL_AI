# Legacy Cloudflare Telegram Bridge Compatibility Runbook

> [!WARNING]
> **Historical compatibility procedure — not the current production architecture or recommended setup.** The canonical Telegram runtime is EL_AI local polling. The Worker/D1/Bridge path is retained in source for isolated migration and parity testing only; `MR_SIAVASH_EL_IR_BOT` is outside the active four-product production scope. Do not execute these procedures against the production bot token, register a production webhook, deploy Worker changes, or alter live D1/secrets. Any isolated test must use a separate test bot, separate development D1, separate secrets, and an explicit owner-approved acceptance plan.

This historical runbook records the legacy Cloudflare webhook ingress and Python EL_AI bridge consumer. It intentionally keeps all credential values out of Git, chat, command output, and logs.

## Architecture and operating modes

- **Canonical local polling**: the current EL_AI runtime calls Telegram `getUpdates`; this is the supported development path described in the main README.
- **Legacy Cloudflare bridge**: historical alternative retained only for isolated compatibility and migration tests. The Python consumer pulls signed, encrypted jobs from a Worker and sends completion acknowledgements; bridge mode does not start `getUpdates`.
- Never run two Telegram update transports against the same bot token. An isolated bridge test must use a separate test bot, separate Worker/D1 development resources, and non-production secrets.
- The Worker is not the current production target. The procedures below are reference material only and do not establish deployment or end-to-end acceptance.

## Preflight (read-only)

Run:

```sh
el-ai doctor
el-ai doctor --json
```

The preflight is offline and read-only. A passing result checks local configuration shape; it does not validate the token, webhook, Hub connectivity, or message delivery.

## Cloudflare edge checks

Confirm the deployed Worker responds:

```sh
curl -fsS --connect-timeout 10 https://mr-siavash-el-ir-bot.mrsiavashirbot.workers.dev/health
curl -fsS --connect-timeout 10 https://mr-siavash-el-ir-bot.mrsiavashirbot.workers.dev/ready
```

- `/health` checks that the Worker is serving.
- `/ready` checks configured bindings and basic configuration shape. It does **not** call Telegram or prove webhook registration.
- Never treat HTTP success on these endpoints as end-to-end acceptance.

## Secret inventory (names only)

The Worker uses these secret bindings. Secret values must never be printed or committed:

- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_WEBHOOK_SECRET`
- `WEBHOOK_SETUP_SECRET`
- `BRIDGE_SHARED_SECRET`
- `QUEUE_ENCRYPTION_KEY`

If a BotFather token was exposed, revoke it and replace the Cloudflare binding. Secret inventory/readback must only report binding names and types, never values.

## Webhook registration and read-back

The guarded `POST /admin/register-webhook` route is the setup entry point. It requires the dedicated setup authorization secret and must be invoked only from an authorized environment. Do not put that secret in repository files, Telegram messages, screenshots, shell history, or this runbook.

Registration is accepted only when Telegram's `setWebhook` response succeeds and a subsequent `getWebhookInfo` read-back confirms the configured URL. The Worker reports sanitized diagnostic categories (stage/kind/status) on failure; logs must not contain the Bot Token, setup secret, webhook secret, bridge secret, raw request body, or user message.

## Bridge consumer configuration

The Python runtime requires the following settings in its trusted local environment for bridge mode:

- `TELEGRAM_TRANSPORT=cloudflare_bridge`
- `TELEGRAM_BRIDGE_URL` set to the Worker HTTPS base URL
- `TELEGRAM_BRIDGE_SHARED_SECRET` (minimum 32 characters)
- `TELEGRAM_OWNER_IDS` containing the numeric owner ID
- `HUB_INTEGRATION_ENABLED=true`
- `HUB_API_BASE_URL` reachable by the local consumer
- `EL_AI_CREDENTIAL_STORE=encrypted_file` with `EL_AI_CREDENTIAL_ENCRYPTION_KEY` set to a base64-encoded 32-byte host secret on POSIX hosts; local Windows installations should retain the OS keyring

The Worker currently uses the plain-text binding `ALLOWED_TELEGRAM_USER_ID` (singular). Its numeric value must match the single owner ID configured in the Python runtime's `TELEGRAM_OWNER_IDS`. Verify the names and compare values only inside the authorized secret/configuration interfaces; do not copy the ID into Git, logs, screenshots, or chat. Public chat is disabled by default; this bridge runbook does not enable it.

Start the consumer only after the local preflight passes and the configured credential backend is confirmed. The encrypted-file backend is POSIX-only and uses AES-256-GCM; Windows hosts must use the OS keyring. No plaintext fallback is supported. Stop it with a normal SIGINT/SIGTERM so the worker cancels active handlers without acknowledging their lease; the lease can then expire and allow redelivery.

## Historical bridge-based local profile (isolated tests only)

> Do not treat this as the current zero-cost profile. The current profile uses EL_AI local polling, as described in the main README. The commands below are preserved only for a separately approved compatibility test using a dedicated Telegram test bot, isolated development Worker/D1, and test-only secrets.

Start the Hub first from its repository root:

```powershell
.\scripts\start-local.ps1
```

Confirm that `http://127.0.0.1:8000/ready` reports the API and worker ready. Then configure EL_AI's ignored local `.env` file with the following shape (replace every placeholder locally; never commit real values):

```dotenv
TELEGRAM_TRANSPORT=cloudflare_bridge
TELEGRAM_BRIDGE_URL=https://mr-siavash-el-ir-bot.mrsiavashirbot.workers.dev
TELEGRAM_BRIDGE_SHARED_SECRET=<same independently generated secret on the Worker and local consumer>
TELEGRAM_OWNER_IDS=<numeric owner Telegram ID>
HUB_INTEGRATION_ENABLED=true
HUB_API_BASE_URL=http://127.0.0.1:8000
HUB_ALLOW_REMOTE=false
HUB_ALLOW_RENDER_PRIVATE_NETWORK=false
EL_AI_CREDENTIAL_STORE=keyring
EL_AI_STATE_DIR=./data
TELEGRAM_PUBLIC_ENABLED=false
```

The bridge transport does not need `TELEGRAM_BOT_TOKEN` in the local Python process; Telegram ingress and reply delivery are performed by the Worker. Keep `TELEGRAM_BRIDGE_SHARED_SECRET` in the local secret environment and the Worker's secret binding only. The owner ID must match the Worker's `ALLOWED_TELEGRAM_USER_ID`. On Windows, retain the OS-backed Keyring credential store; do not switch to plaintext or the POSIX encrypted-file backend.

Run `el-ai doctor` and then `python -m el_ai` from the EL_AI repository root. The consumer makes outbound HTTPS requests to the Worker, pulls one signed job at a time, and calls the Hub through loopback. It must not expose port 8000 to the public internet. Do not run local polling at the same time as an active Telegram webhook.

When the PC is asleep, powered off, or disconnected, Hub processing and local inference stop. Edge ingress may accept and queue updates while available, but this is not a 24/7 processing guarantee or a substitute for a tested backup. After restart, verify Hub `/ready`, run `el-ai doctor`, start the consumer, and test one harmless owner command before relying on the integration.

**Historical compatibility gate:** the Worker settings described in this dated record are not a current production configuration baseline. No production Worker deployment, webhook registration, D1 migration, or secret change is authorized by this runbook. Re-check the approved architecture and create a separately reviewed release plan before any future reactivation.

## Command support boundary

The edge Worker accepts only private-chat updates from the configured owner ID. It queues `/pair` through a dedicated one-time-code payload and forwards a fixed allowlist of owner Hub commands through an encrypted `dispatch` payload. The Python consumer repeats the owner/private-chat check, enforces an exact payload shape and bounded single-line command text, and checks the command name against its own allowlist before calling the existing Hub handler. Hub scopes and policy remain authoritative for every operation.

Bridge mode loads a durable local `task-plans.json` store and advances dependencies on a stop-aware five-second scheduler. Only plans explicitly started by the owner with `/taskplanrun` are advanced; a dependent step is submitted only after all prerequisites succeed, using stable Hub idempotency keys. Use `/taskplanstatus PLAN_ID` to inspect progress manually. Bridge mode deliberately does not create a task-watch store or send progress notifications. Background-notification commands (`/taskwatch`, `/taskunwatch`, `/taskwatches`, `/taskplanwatch`) and binary `/videorenderdownload` remain excluded until a separate periodic notification sender and Telegram file-upload path are implemented and tested.

## Acceptance checklist

Mark each gate independently:

- [ ] Worker `/health` succeeds.
- [ ] Worker `/ready` succeeds.
- [ ] Secret-binding **names** are present (values never retrieved).
- [ ] Telegram webhook is registered and `getWebhookInfo` confirms the exact Worker URL.
- [ ] A private owner test message reaches the edge queue and is processed by the local consumer.
- [ ] The reply is received in Telegram.
- [ ] Owner pairing with Hub is tested separately; webhook success alone does not establish pairing.
- [ ] Retry, shutdown, and redelivery behavior is reviewed before production use.

## Troubleshooting boundaries

- **Telegram API timeout**: a client-side timeout is not proof of token rejection. Check whether the request received an HTTP/API response before diagnosing credentials.
- **Worker healthy but webhook absent**: health/readiness do not register a webhook; use the guarded registration route and read-back.
- **Webhook succeeds but no bot reply**: check the local consumer process, bridge pull/completion telemetry, Hub opt-in, protected credential storage, and owner allowlist. Do not enable public mode as a workaround.
- **No logs available**: use supported Worker Tail/telemetry surfaces, filtering for sanitized error events. Never dump complete request headers or payloads.
- **Rollback**: use the last known-good Worker deployment/version after reviewing traffic assignments. Do not delete the Worker, D1 database, queues, or secrets as a diagnostic shortcut.

## Release status

A Worker deployment and a passing `/ready` check are infrastructure evidence only. Production readiness requires verified webhook read-back and an end-to-end private owner message/reply test. Keep the release status **pending** until those gates have evidence.


## Local polling delivery recovery

Local polling stores outbound response progress in a private SQLite outbox at
`telegram-delivery.sqlite3` under the EL_AI state directory. Only update IDs, a digest of the chat ID, chunk SHA-256 digests, delivery states,
attempt counts and Telegram message IDs are stored; raw chat IDs, response text
and credentials are never written to this database.

Each response chunk is durably marked as sending before its Telegram request. A
confirmed API response marks that chunk sent. If the request times out, fails, or
the process stops before the result is durably recorded, that chunk becomes
unknown/quarantined and is never automatically sent again. Already confirmed
chunks are skipped on a safe resume; remaining pending chunks may continue only
when no chunk has an ambiguous outcome. A changed response for the same update ID
is quarantined instead of being sent.

Telegram Bot API sendMessage has no provider-side idempotency key. This design
therefore guarantees **no automatic replay after an ambiguous send**, not
exactly-once delivery. A quarantined item requires manual reconciliation outside
the automatic polling loop. Local polling stops safely when the state database is
unavailable or incompatible.

This outbox applies only to the local getUpdates polling path. The Cloudflare
Bridge transport is a separate transport and retains its own queue/acknowledgement
contract; this local outbox does not claim to protect that path.

The first increment covers replies to inbound updates in local polling. Background
task-watch and dependency-plan notifications still use their separate best-effort
notification path; they are not covered by this outbox and must not be described as
exactly-once or ambiguity-safe.
