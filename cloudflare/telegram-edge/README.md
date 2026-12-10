# Cloudflare Telegram Edge Worker

This directory versions the Cloudflare Worker that receives Telegram webhook updates and exposes the signed bridge pull/complete protocol used by the Python EL_AI consumer.

## Source provenance and current production read-back

This repository owns the source for the production Cloudflare Worker `mr-siavash-el-ir-bot`. The Worker is an EL_AI transport/runtime adapter, not a separate product.

Cloudflare API read-back on 2026-12-10 confirms:

- Active Worker version: `0a770531-42ce-46ff-9a2e-bf55904d68f8` (version 64).
- Active deployment: `539b74c9-9ca3-4c24-9c45-c6c8f8f0b7f6`, serving 100% of traffic.
- Source annotation: `6bbe1a1d88daca2e48f0d42f4d967b7c4c27bcc7` (current EL_AI `main`).
- Compatibility date: `2026-11-30`; observability and existing Cron schedules remain configured.
- Runtime mode: `native`; the Worker has separate `DB` and `NATIVE_DB` D1 bindings.
- All 13 expected binding names/types are present. Secret values are not recorded here and were not read during this audit.

The active version includes the public `/website` command and the owner-only private-chat Mini App menu button. PR #286 configures Telegram's `setChatMenuButton` for the owner chat only when the owner invokes `/start` or `/menu`; public chats do not receive that button. Actual owner-chat visibility and interaction still require an owner Telegram acceptance test.

### Live D1 schema evidence

The legacy `DB` binding's `telegram_jobs` table contains both `output_delivered_at` and `output_sha256`, required by the signed file-output receipt path. The D1 `d1_migrations` ledger does not contain a row for migration 0003 even though both columns are present. The schema shape is verified; the migration's historical application record is not. Do not blindly rerun the `ALTER TABLE` statements.

The separate `NATIVE_DB` contains the Native core/productivity tables and all five Native Business tables. Their required columns were checked against `scripts/native-business-schema.mjs`. This database does not expose a `d1_migrations` table; the Business migration uses idempotent `CREATE TABLE IF NOT EXISTS` statements.

### Deployment automation status

The current Worker v64 is independently confirmed active through Cloudflare read-back. The GitHub Actions deploy workflow [48446396506](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/actions/runs/48446396506) failed before D1 preflight because the repository's `CLOUDFLARE_API_TOKEN` secret and `CLOUDFLARE_ACCOUNT_ID` variable are not configured. Its D1/deploy steps were skipped. Configure these through GitHub's secret/variable settings for future automated releases; never place values in source code or chat.

The direct version upload/deployment recorded in Cloudflare is separate from that failed GitHub Actions run. The current v64 deployment was read back at 100%, but its public `/health` and `/ready` endpoints were not independently re-probed in this audit. Previous smoke checks must not be presented as v64 evidence.

## Tests

The tests use Node's built-in test runner and require no third-party Node packages. The suites cover:

- bounded webhook-registration network diagnostics and rejection of unknown error codes;
- successful `setWebhook` plus `getWebhookInfo` read-back;
- fail-closed readiness for missing or invalid `TELEGRAM_WEBHOOK_URL` values; and
- a Worker-level bridge round-trip using an in-memory D1 test double: private owner webhook ingress and non-owner filtering, encrypted queue insertion, duplicate-update idempotency, signed HMAC pull and nonce replay rejection, invalid/expired lease fencing with recovery, re-queue and fresh-lease retry after a transient Telegram delivery failure, Telegram reply delivery through a mocked HTTP boundary, duplicate-completion prevention, and empty-queue read-back after completion;
- command-dispatch regression proving allowlisted Hub commands enter the encrypted bridge queue while background-notification commands remain outside the bridge.

A shared deterministic HMAC-SHA256 vector at `test/fixtures/bridge-hmac-v1.json` is consumed by both the Worker E2E test and the Python `TelegramBridgeClient` unit tests. This catches cross-language drift in newline separators, body serialization, hashing, and signature generation.

The Python suite also applies `migrations/0001_initial.sql` to an in-memory SQLite database and checks the application tables, named indexes, unique keys, state constraints, and exclusion of Cloudflare's internal `_cf_KV` table.

These checks exercise Worker routes, the Python request signer, and SQLite-compatible migration syntax. They do not start the Python EL_AI consumer against a deployed Worker, nor contact Telegram/Cloudflare; real Telegram-to-Hub acceptance remains a separate release gate.

Run from this directory:

```bash
npm test
```

No third-party Node dependencies are required.

## Owner command dispatch

The Worker forwards private owner document, photo, audio and voice attachments as encrypted jobs, and a fixed allowlist of owner Hub commands as encrypted `{ command: "dispatch", text: ... }` jobs after checking the private-chat owner identity, bridge configuration and bounded single-line text. The Python consumer applies a second independent owner check, exact payload-key validation, text bounds and its own command allowlist before invoking the existing Hub handler. `/pair` remains a distinct one-time-code payload.

Bridge mode loads the private local `task-plans.json` store and runs a bounded five-second dependency scheduler. It advances only plans explicitly started by the owner with `/taskplanrun`, submits dependent steps only after every prerequisite succeeds, and reuses stable Hub idempotency keys. `/taskplanstatus` is available for manual inspection. No `TaskWatchStore` is started in bridge mode, so this scheduler does not send Telegram progress notifications. Background-notification commands (`/taskwatch`, `/taskunwatch`, `/taskwatches`, `/taskplanwatch`) and binary `/videorenderdownload` remain excluded until a separate notification loop and Telegram file-upload path are implemented.

## Audio and voice bridge

Owner-private Telegram audio and voice uploads use the browser workbench rather than the local Bridge queue. After the owner selects 3D or 8D, the Worker offers an inline Telegram Mini App button. The Mini App's signed `initData` is verified against the bot token and configured owner ID before the Worker downloads the original Telegram file and returns it to that authenticated session. Web Audio API decodes and renders the selected spatial preset on the owner's phone. The resulting PCM-16 stereo WAV is returned to the Worker, which checks the RIFF/WAVE structure, format, duration, and 20 MB bound before sending it to the same private chat with Telegram `sendDocument`. File bytes are not stored in D1 or sent to a third-party audio provider.

Telegram `audio` and `voice` uploads are not processed until the owner selects a profile. The Worker stores encrypted attachment metadata for 10 minutes and presents `3D` and `8D` inline buttons. The callback is owner-private, single-use, and bound to the original attachment; replayed, expired, malformed, or foreign callbacks cannot open the source-file route. The selected profile is recorded in D1 as `web_ready`. The follow-up Mini App session must pass Telegram HMAC validation, match the owner, and use the exact unexpired request ID. The phone applies the preset through Web Audio and submits a WAV; the Worker atomically claims the output state and sends one file to the same chat. Presets: 3D uses a 12-second rotation and wet reflection 0.08; 8D uses a 6-second rotation and wet reflection 0.22. Audio input/output remains capped at 20 MB, decoded duration at 90 seconds, and accepted WAV output is stereo PCM-16 at 8–48 kHz. This Mini App path does not require a local consumer or Containers. Document/photo and command Bridge jobs still require the local EL_AI consumer.

## Production and development deployment boundaries

Production is deployed to the Worker `mr-siavash-el-ir-bot`. Do not use the development configuration or development D1 database for production operations.

The production Worker requires the existing binding inventory and secret values to remain intact. The repository's deployment script performs checks before upload: it validates the legacy `DB` output-receipt columns, confirms the dedicated `NATIVE_DB` identity and core schema, applies the idempotent Native Business schema, verifies its required columns, checks the previous active deployment, preserves bindings/observability/Cron settings, and performs post-deploy verification with rollback on failure. GitHub Actions must have its Cloudflare credential secret and account-ID variable configured before this automation can run.

Production schema facts from the latest read-back:
- Legacy `DB.telegram_jobs` already contains the two file-output receipt columns from migration 0003. The migration ledger does not record 0003, so verify schema columns before any manual migration attempt.
- `NATIVE_DB` contains Native core/productivity state and all five Business tables. The Native database has no Wrangler migration ledger table.
- The current Worker version 64 is active at 100% traffic from current main. No new D1 migration was required for PR #286.

A production release still requires current-head tests, a reviewed schema plan where applicable, exact production binding verification, version deployment, health/readiness checks, webhook read-back, and real owner Telegram acceptance. Do not infer successful Telegram delivery or owner UX from a successful upload or CI run.

## Non-production development setup

Use `wrangler.dev.jsonc.example` as the starting point for an isolated Worker. It uses the Worker name `mr-siavash-el-ai-edge-dev`, a separate `workers.dev` endpoint, a non-production D1 database name, no production route, and **no Cron trigger**. The production Worker's scheduled cleanup/webhook-registration handler therefore does not run in this development configuration.

The sample contains two intentional placeholders:
- `ALLOWED_TELEGRAM_USER_ID`: replace with the numeric ID of the test account that is allowed to use the test bot.
- `d1_databases[0].database_id`: the all-zero UUID is a local-only placeholder, not a real Cloudflare database ID.

Copy the sample before editing; the local copy is ignored by Git:

```bash
cp wrangler.dev.jsonc.example wrangler.dev.jsonc
```

### Local-only D1 and Worker test

Wrangler's default local development mode uses local storage. Apply the migration locally and start the Worker without deploying it:

```bash
npx wrangler d1 migrations apply mr-siavash-el-ai-edge-dev --local --config wrangler.dev.jsonc
npx wrangler dev --config wrangler.dev.jsonc
```

The local Worker is not a public Telegram webhook target. Use the existing Node unit tests for offline verification.

### Separate remote development resources

A remote development test requires a **new D1 database** and a **separate test Telegram bot**. Never reuse the production Worker, D1 database, bot token, webhook secret, bridge secret, or queue-encryption key.

1. Create a D1 database named `mr-siavash-el-ai-edge-dev` in the intended Cloudflare account. Copy only the newly created development database ID into the local `wrangler.dev.jsonc`.
2. Create a separate test bot and configure the development owner's numeric Telegram ID in the local configuration.
3. Set these five values as Wrangler **secrets**, not `vars`: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, `WEBHOOK_SETUP_SECRET`, `BRIDGE_SHARED_SECRET`, and `QUEUE_ENCRYPTION_KEY`. Generate independent development-only secrets with the lengths/formats required by the runtime. Do not paste them into chat or commit them.
4. Apply the migration only to the named development database, then deploy only with the explicit development config:

```bash
npx wrangler d1 migrations apply mr-siavash-el-ai-edge-dev --remote --config wrangler.dev.jsonc
npx wrangler deploy --config wrangler.dev.jsonc
```

5. Confirm the deployed URL matches `TELEGRAM_WEBHOOK_URL` in the development configuration before registering the test bot webhook. Do not use the production setup endpoint or its setup secret.

These remote commands create/update Cloudflare resources and can have account-level cost or external effects. They are documentation only and have **not** been executed as part of this PR. The all-zero placeholder database ID must never be used with `--remote`.

### Configuration references

- [Wrangler JSONC configuration](https://developers.cloudflare.com/workers/wrangler/configuration/)
- [Cloudflare D1 migrations](https://developers.cloudflare.com/d1/reference/migrations/)
- [Worker environment variables](https://developers.cloudflare.com/workers/configuration/environment-variables/)


## Owner-only signed file bridge

The current native runtime can queue an owner-private Telegram document or photo for the local EL_AI consumer. The file bridge uses a separate signed binary transfer path; file bytes are never stored in D1.

- The encrypted queue row contains only the Telegram file ID, a bounded size hint, a caption and a coarse media kind. Telegram filenames, MIME declarations and unique file IDs are not retained.
- The local consumer obtains the file only after validating the leased job. The Worker rechecks owner/chat binding, exact job lease, expiry, Telegram file metadata and a 20 MB streamed byte ceiling before returning a no-store binary response.
- The file response is signed with HMAC-SHA256 over its timestamp, request nonce, HTTP method, route, status, content type and SHA-256 digest. Python verifies the signature, nonce, timestamp, digest, content length and media type before processing.
- The Python processor is shared with local polling. ZIP, PDF and image processing stays in memory; no uploaded file is executed or extracted to a filesystem. OCR/PDF/image work runs outside the event loop so the lease heartbeat can continue.
- The local consumer renews the lease while a handler is active and cancels work if renewal fails. Output uploads use a job-bound binary frame, strict filename and file-signature checks, a 20 MB ceiling, and a durable D1 output receipt. A retry sees that receipt and does not send the same document again.
- The Worker sends the final document to the same owner-private Telegram chat. Only supported output signatures are accepted: PDF, ZIP, PNG, JPEG and WebP.
- OpenMontage reuses these same Bridge paths: `/openmontage CONTENT_DRAFT_ID` is an allowlisted owner dispatch whose local consumer downloads an owner-scoped ZIP from HUB and returns it as a signed, lease-bound ZIP document; `/openmontageimport CONTENT_DRAFT_ID` is accepted only as the caption of an owner-private Telegram Document, and the existing signed file-download response is validated as MP4 before the separately scoped HUB upload. Both paths remain within the 20 MB Bridge transfer ceiling and do not start a second Telegram poller.

The current implementation is deliberately owner-only even when ordinary text chat is public. It does not expose customer files to the local owner consumer, and it does not enable group or channel file processing.

### Required schema and rollout order

Migration \`migrations/0003_bridge_file_output.sql\` adds nullable \`output_delivered_at\` and \`output_sha256\` columns to \`telegram_jobs\`. Existing text jobs remain valid and default to no file receipt.

The new Worker source selects those columns in the signed Bridge pull route. **The migration must be applied to the target D1 database before deploying this Worker source.** Deploying the Worker first would make the Bridge pull query fail on a database that has not received migration 0003.

For a separate non-production environment:

1. Create a dedicated test D1 database and test Telegram bot. Keep its credentials and identifiers separate from production.
2. Apply migrations 0001–0003 to that development D1 database.
3. Deploy the Worker with the development-only Wrangler configuration, then verify \`/health\`, \`/ready\`, webhook read-back and the D1 migration list.
4. Start the Python consumer in \`cloudflare_bridge\` mode on the owner-controlled PC. Do not start local \`getUpdates\` polling while the Worker owns the webhook.
5. Test a small harmless PDF and PNG from the owner-private test account; verify the returned file digest and that a duplicate delivery does not cause a second Telegram document.
6. Test oversized files, malformed Telegram file paths, expired leases, consumer shutdown, and retry after an ambiguous send.

The test suite uses an in-memory D1 double and mocked Telegram API. It does not contact a production Worker, modify production D1, or prove delivery on a real Telegram account.

**Production remains a separate release gate.** This branch does not run \`wrangler deploy\`, apply D1 migration 0003 to a live database, change Telegram webhook registration, or mutate Cloudflare secrets/bindings. A production rollout requires explicit approval for both the D1 migration and Worker deployment, followed by a real owner-account end-to-end acceptance test.
