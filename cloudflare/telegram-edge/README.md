# Cloudflare Telegram Edge Worker

This directory versions the Cloudflare Worker that receives Telegram webhook updates and exposes the signed bridge pull/complete protocol used by the Python EL_AI consumer.

## Source provenance

The initial source snapshot was retrieved read-only from the live Worker `mr-siavash-el-ir-bot` on **2026-11-22**. The latest observed deployment was:

- Deployment: `c22cef09-77f8-494f-a668-e22d51bd497c`
- Worker version: `f8ec5020-6041-4436-bfa4-f5a8ad89d1b6`
- Traffic assigned to that version at inspection: 100%
- Compatibility date: `2026-11-11`

The tracked `src/index.js` is based on that deployed source. This branch adds bounded, allowlisted network error metadata to the existing webhook-registration diagnostics. It does not log exception messages, request headers, Telegram updates, credential values, owner identifiers, or raw network causes.

The diagnostic metadata is deliberately limited to:
- the existing operation stage and coarse failure kind;
- a known-safe cause name; and
- a cause code from a fixed allowlist (for example `EAI_AGAIN` or `ECONNRESET`).

Unknown cause names/codes are omitted. This makes DNS/TLS/connection investigations more actionable when the runtime exposes a recognized code, without recording arbitrary exception text.

## Live configuration snapshot

Only binding names and types were read. Secret values and database identifiers are intentionally not stored here.

| Binding | Cloudflare binding type |
| --- | --- |
| `ALLOWED_TELEGRAM_USER_ID` | `plain_text` |
| `BRIDGE_SHARED_SECRET` | `secret_text` |
| `DB` | `d1` |
| `QUEUE_ENCRYPTION_KEY` | `secret_text` |
| `TELEGRAM_BOT_TOKEN` | `secret_text` |
| `TELEGRAM_WEBHOOK_SECRET` | `secret_text` |
| `WEBHOOK_SETUP_SECRET` | `secret_text` |

Workers Logs and Traces were enabled at inspection. The D1 snapshot contains four application-owned tables (`bridge_nonces`, `telegram_jobs`, `telegram_processed_updates`, and `telegram_sessions`) and four named indexes. The Cloudflare-internal `_cf_KV` table is deliberately excluded from `migrations/0001_initial.sql`.

## Tests

The tests use Node's built-in test runner and require no third-party Node packages. The suites cover:

- bounded webhook-registration network diagnostics and rejection of unknown error codes;
- successful `setWebhook` plus `getWebhookInfo` read-back;
- fail-closed readiness for missing or invalid `TELEGRAM_WEBHOOK_URL` values; and
- a Worker-level bridge round-trip using an in-memory D1 test double: private owner webhook ingress and non-owner filtering, encrypted queue insertion, duplicate-update idempotency, signed HMAC pull and nonce replay rejection, invalid/expired lease fencing with recovery, re-queue and fresh-lease retry after a transient Telegram delivery failure, Telegram reply delivery through a mocked HTTP boundary, duplicate-completion prevention, and empty-queue read-back after completion;
- command-dispatch regression proving allowlisted Hub commands enter the encrypted bridge queue while background-notification commands remain outside the bridge;
- native Widget and Shared Widget authorization, empty/background query responses, bounded stateless wallet-query fallbacks, and chat/public Widget data editing;
- native Poll and Quiz payload validation, media-bearing `InputPollOption` values, poll-level/explanation media, correct-answer indices and idempotent delivery through the native poll receipt table;
- per-method ephemeral send/edit/delete payload validation, including callback and receiver targets, Live Photos, voice/video-note, location, venue, contact, and Rich Message editing;
- Telegram Mini App HTML, Worker HTTP routes and signed `initData` verification, including stale, tampered, duplicate-field and cross-origin rejection.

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

## Telegram Widgets, Shared Widgets, Poll media and Ephemeral replies

The existing `/start` and `/menu` commands keep using the private dashboard Widget. Bot API 10.4 Shared Widget support is added separately:

- `/sharedwidget create` creates a shared Widget from the owner's private bot chat and returns its Telegram Widget ID.
- `/sharedwidget send <widget_id>` resends a previously created shared Widget.
- `/sharedwidget data <widget_id> | <public text>` updates the shared public data. Treat that content as public; never put private IDs, owner records or secrets in it.
- Owner-only `/botinvite` reads the canonical username through `getMe` and displays Telegram's official `https://t.me/botinvite/<bot_username>` link. The owner must open it and select up to ten invitees; the command does not invite anyone automatically.
- Owner-only `/inviteaudit` reports up to ten recent accepted owner-invitation events. The Worker records only the invited user ID, chat ID, configured owner ID, Telegram update ID and timestamp, deduplicated by update ID. It does not store names, message bodies, or send an automatic greeting; native migration `0008_bot_invite_audit.sql` is required.
- Normal `widget_query` updates are bound to the viewer's own private chat. Forwarded `shared_widget_query` updates are handled statelessly and never read private history. Plain `data` queries are handled; wallet-signature and transaction query types receive an explicit unsupported response.

Telegram currently allows production HTML Widgets only in private chats. Forwarded Shared Widget queries and inline/group Widget variants are test-server-only; the current branch does not promise those flows in production.

Owner Poll and Quiz commands:

- `/poll` and `/quiz` retain the compact question/options syntax.
- `/pollmedia JSON` and `/quizmedia JSON` accept typed media for poll questions, answer options and quiz explanations.
- The parser follows Telegram's 1–12 option range and validates media identifiers, URLs, text sizes, answer indexes and closing times.
- Native migration `0003_native_poll_deliveries.sql` stores an idempotency digest and delivery status, so an ambiguous send is not blindly repeated.

The native ephemeral helpers support callback-query replies and receiver-targeted messages across Telegram's documented send methods. Separate helpers edit text/Rich Message content, media, captions and reply markup, or delete an ephemeral message. The per-method parameter validator rejects fields that the selected Telegram method does not support. Callback-query ephemeral sends must still be followed by `answerCallbackQuery`; the callback navigation handler does this before sending its response.

Ephemeral lifetime is managed by Telegram clients: messages may disappear after an unspecified period or when the app is restarted. Delivery and edit/delete events are not guaranteed when the user is offline. Telegram may reuse an `ephemeral_message_id` after the message is deleted or expires. EL_AI therefore does not persist ephemeral message IDs in D1 or invent its own TTL; edit/delete calls must use a fresh, exact `chat_id` + `receiver_user_id` + `ephemeral_message_id` tuple obtained from the current interaction. The helper tests validate request contracts only; they do not establish live delivery, expiry timing or client behaviour.

## Personal Telegram Mini App workspace

- `/app` sends a Telegram keyboard button that opens `/miniapp`.
- `GET /miniapp` serves the Persian workspace shell.
- `POST /miniapp/session` verifies Telegram's signed `initData` with the bot token, applies an `auth_date` freshness check and returns only the validated viewer identity and owner/user role.
- The page does not use `initDataUnsafe` or browser-supplied user IDs as authorization. Its current shortcuts use `Telegram.WebApp.sendData`, which returns a service message to the normal private bot command path.
- `TELEGRAM_MINI_APP_URL` is an optional non-secret HTTPS URL override. When absent, the launch URL is derived from the origin of `TELEGRAM_WEBHOOK_URL` plus `/miniapp`.

This is a functional launch, session-authentication and command-navigation foundation, not a finished replacement for every bot feature. It has not been deployed to the production Worker or accepted against a real test bot. Do not treat successful local HMAC/HTTP unit tests as proof of deployment or Telegram UI acceptance.

## Native private-topic migrations and guarded Topic Mode

The native Telegram runtime uses the D1 binding `NATIVE_DB` and the separate `native-migrations/` directory. These migrations are not the Worker bridge migrations in `migrations/`; use the native-only config example, whose D1 binding sets `migrations_dir: "native-migrations"`.

The current branch adds:

- `0005_private_topic_isolation.sql`: thread-scoped columns and indexes for owner/public conversation history, tasks, encrypted memory and reminders. Legacy rows remain in Topic 0.
- `0006_topic_delete_confirmation.sql`: one-time, five-minute deletion proofs bound to owner/user scope, private chat and exact topic. Only the SHA-256 token hash is stored; the proof is atomically consumed.
- `0007_generation_stop_controls.sql`: active rich-message generation state keyed by owner/user scope, private chat, topic and draft ID. Stop requests are one-draft-only and expire automatically.
- `0008_bot_invite_audit.sql`: minimal, idempotent record of owner-invited private-chat access grants. Only numeric user/chat/inviter IDs, Telegram update ID and event time are stored; message content and profile names are excluded.
- `0009_shared_widget_state.sql`: persists the versioned Shared Widget lifecycle and per-viewer data state.
- `0010_native_update_deduplication.sql`: adds a native-only Telegram update lease/ledger so `/ready`, webhook deduplication and Cron do not require the legacy Bridge `DB` binding.
- `0011_group_interaction_consent.sql`: adds group-scoped consent, HMAC pseudonyms and aggregate reply-edge counters; no raw user IDs, names, usernames, or message bodies are stored.

### Isolated local development

From `cloudflare/telegram-edge`, copy the native Worker config and set a valid local/test-only D1 database identifier and test owner ID:

PowerShell:

```powershell
Copy-Item wrangler.native.dev.jsonc.example wrangler.native.dev.jsonc
```

Bash:

```bash
cp wrangler.native.dev.jsonc.example wrangler.native.dev.jsonc
```

Apply and inspect the native migrations locally, then start the Worker:

```bash
npx wrangler d1 migrations apply mr-siavash-el-ai-dev --local --config wrangler.native.dev.jsonc
npx wrangler d1 migrations list mr-siavash-el-ai-dev --local --config wrangler.native.dev.jsonc
npx wrangler dev --config wrangler.native.dev.jsonc
```

The development config must be copied and edited locally; never commit bot tokens or secrets. Use only the isolated `mr-siavash-el-ai-dev` database and a separate test Telegram bot for remote acceptance. The branch's migration `0010_native_update_deduplication.sql` has been applied to this development D1 with idempotent DDL through the Cloudflare D1 API and its table/index/readiness probes were read back. Its `d1_migrations` ledger entry is still pending Wrangler reconciliation; do not treat direct SQL execution as a Wrangler migration run.

For a real remote development deployment, set the independent test-bot secrets through Wrangler's interactive secret prompts (never paste them into source or chat), then reconcile the migration ledger and deploy only the isolated config:

```bash
npx wrangler secret put TELEGRAM_BOT_TOKEN --config wrangler.native.dev.jsonc
npx wrangler secret put TELEGRAM_WEBHOOK_SECRET --config wrangler.native.dev.jsonc
npx wrangler secret put QUEUE_ENCRYPTION_KEY --config wrangler.native.dev.jsonc
npx wrangler secret put WEBHOOK_SETUP_SECRET --config wrangler.native.dev.jsonc
npx wrangler d1 migrations apply mr-siavash-el-ai-dev --remote --config wrangler.native.dev.jsonc
npx wrangler d1 migrations list mr-siavash-el-ai-dev --remote --config wrangler.native.dev.jsonc
npx wrangler deploy --config wrangler.native.dev.jsonc
```

Only after deployment should the isolated test bot webhook be registered and `/health` plus `/ready` checked. Do not use the production bot token, production Worker config, or production D1 database for this sequence.

### Required rollout order

1. Apply native migrations 0001–0010 to the dedicated development D1 database `mr-siavash-el-ai-dev` using only `wrangler.native.dev.jsonc`.
2. Confirm `wrangler d1 migrations list` reports all files through `0010_native_update_deduplication.sql` as applied.
3. Deploy the isolated development Worker and verify `/ready`, webhook read-back and the test-bot end-to-end flow.
4. Send messages in two separate private Topics; verify AI context, history, tasks, notes and reminders never cross Topic boundaries.
5. Verify create, rename and link commands. Verify delete preview produces a one-time code, missing/wrong/expired/replayed codes do not delete, and a valid code deletes only that Topic's data.
6. On the isolated test bot only, run `/topics status`, then explicitly `/topics on`. Enable Sidebar separately with `/topics sidebar on` only after that acceptance passes.
7. Verify streamed drafts include `can_stop` and `keep_on_stop`, the webhook subscribes to `stopped_message_generation`, a stop event cancels only the matching topic draft, and partial text is not added to conversation history.

The runtime fails closed: `/topics on` and Topic lifecycle commands report schema-not-ready until migrations 0005 and 0006 exist; stop-controlled streaming requires migration 0007; `/ready` checks the owner-invite audit, Shared Widget state, viewer state and native webhook idempotency tables from migrations 0008–0010. If an owner-invitation event cannot be recorded, the webhook returns a temporary failure so Telegram can retry rather than silently acknowledge the event. `/topics sidebar on` also requires Topic Mode to be enabled. Topic deletion must be initiated from the root private bot chat so the completion message is not routed into the Topic being deleted.

**Production status:** the branch contains native migrations 0005–0010 and automated migration, invite-audit, Shared Widget, webhook-idempotency and isolation tests, but no production D1 migration has been applied, no production Worker has been deployed, and no Telegram Topic Mode, Sidebar, stop-generation or invite-audit setting has been activated. Apply and verify native migrations 0001–0010 on the isolated development database before deploying this source version. Production remains a separately approved release gate.

## Deployment boundary

**This directory is not yet a production deployment configuration.** No production account ID, D1 database ID, token, secret, or Wrangler deployment target is committed. The Worker no longer hard-codes a production webhook URL: every environment must provide the non-secret `TELEGRAM_WEBHOOK_URL` variable. The runtime accepts only an HTTPS URL with the exact `/telegram/webhook` path and no credentials, query string, or fragment; readiness fails closed when the value is absent or invalid.

The live Worker settings inspected on 2026-11-22 did not include `TELEGRAM_WEBHOOK_URL`. **Do not deploy this source to the production Worker until that plain-text variable is added to the live configuration and read back with the current production webhook URL.** The development sample uses a different Worker URL and a different D1 name. There is intentionally no production `wrangler.jsonc` in this branch.

Do not deploy this snapshot directly to the live Worker. The live Worker, webhook, bindings, secrets, D1 data and deployment settings remain unchanged; production rollout requires a separately reviewed configuration change and release.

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


## Consent-based group interaction analytics

The optional `/intel` workflow is separate from the private assistant conversation. Group administrators must run `/intel enable`; each member must opt in with `/intel consent on`. A reply is counted only when both sides opted in. Opt-out deletes all edges touching that participant, and group disable deletes all group analytics data.

Only 64-character, per-group HMAC pseudonyms, reply counters and timestamps are persisted. A per-group HMAC key is derived from the existing encryption secret with HKDF-SHA-256 and a distinct group-specific info value; the conversation-encryption key is not used directly as an HMAC key. `/intel graph` requires at least five consenting members and an administrator requester. The graph and text fallback are delivered only to that administrator's private bot chat; the group receives only a generic delivery notice. If the private chat is unavailable, no graph or metrics are posted in the group. The SVG uses random per-report aliases. Messages and historical chats are never fetched or stored. Telegram's privacy mode is left unchanged, meaning observed interaction coverage can be incomplete.

The feature is retained for 14 days (consent records for at most 30 days) and is covered by Worker tests plus SQLite migration constraint tests.
