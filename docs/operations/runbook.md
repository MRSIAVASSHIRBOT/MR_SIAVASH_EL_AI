# Operations Runbook

## Local development

1. Install Python 3.11 or newer.
2. Create and activate a virtual environment.
3. Install `pip install -e ".[dev]"`.
4. Copy `.env.example` to `.env` and set the bot token locally.
5. Set `TELEGRAM_OWNER_IDS` to the numeric ID of the owner.
6. Keep `TELEGRAM_PUBLIC_ENABLED=false` until public capabilities have been reviewed.
7. Start with `python -m el_ai`.
8. On startup, the bot registers `/start` and `/help` for private chats and a separate command menu for each configured owner; menu registration failure is non-fatal and polling continues.

## Secret handling

Never commit `.env`, bot tokens, Hub credentials or provider keys. Rotate a token immediately if exposed. Do not send tokens through Telegram messages or chat.

## Owner video commands

The owner-only `/videoproviders`, `/videohistory` and `/videostatus` commands use the Hub's paired Telegram API. Grant `video:read` for provider metadata, history, status, and the read-only `/videoroute SECONDS ASPECT [720p|1080p] [remote-ok spend-ok USD_CAP]` preview. The preview evaluates local/hosted route policy and explicit consent caps only; it starts no job, submits no prompt or media, and incurs no provider charge. Grant `video:cancel` separately only when pending-generation cancellation is required. Existing pairings do not gain these scopes automatically; the authenticated Hub owner can explicitly update the active client's scopes with `PUT /integrations/telegram/clients/{client_id}/scopes`. Cancellation is limited to prepared or queued work before provider submission; active or ambiguous provider jobs are never reported as cancelled.
## Shutdown and failure

The polling loop handles SIGINT/SIGTERM and uses bounded exponential backoff for Telegram API failures. When the Bot API returns HTTP 429 (or an explicit JSON error code 429), EL_AI reads only the structured `parameters.retry_after` integer and waits for that duration when it is within the configured safe bound. Missing or invalid hints use the bounded exponential fallback. A confirmed 429 rejection returns only the rejected chunk to the outbox's pending state and leaves the Telegram update cursor unchanged; the next poll can resume the same response while skipping chunks whose delivery was already confirmed. Transport timeouts, connection failures, malformed success responses, and other ambiguous outcomes remain quarantined and are never automatically resent. The outbox stores content digests and delivery state, not response text.

Long responses are split into ordered messages that stay within Telegram's 4096 UTF-16 code-unit limit; the complete response text is preserved.

## Production

Production deployment is not included in the bootstrap. Before webhook deployment, define TLS termination, exact webhook secret validation, request size/rate limits, replay/update deduplication, monitoring, log retention and rollback. Never expose the local Hub API or create a public tunnel to a development machine.


## Task status notifications

- Owner-only `/taskwatch TASK_ID` persists a watch for an active Hub task and sends a Telegram message when its status changes.
- Use `/taskwatches` to list the current owner's watches and `/taskunwatch TASK_ID` to stop one.
- Watches are stored locally in `task-watches.json` with mode 0600 where supported; only task IDs, Telegram owner IDs and last-known statuses are stored.
- Notifications are polled while the bot process is running. A restart resumes persisted watches; terminal tasks are removed after a successful notification. Delivery is best-effort and an ambiguous Telegram send can be repeated.



## Legacy local-polling Telegram Business update subscription

This section describes the separate Python local-polling processor only. It is not the Cloudflare Native Worker implementation and does not control the production Worker webhook. Business updates for that legacy runtime remain disabled by default. Its parser and isolated processor handle connection lifecycle events and metadata-only customer context resolution; they do not create customer conversations, invoke models, access Hub, download media or send customer replies.

Keep `TELEGRAM_BUSINESS_UPDATES_ENABLED=false` for local polling unless the negative authorization matrix and a dedicated non-production Business-account acceptance have passed. This setting is supported only with `TELEGRAM_TRANSPORT=local_polling` and a non-empty `TELEGRAM_OWNER_IDS` allowlist. It adds only the four normalized Business update types to `getUpdates` and does not enable replies or media.


## Cloudflare Native Telegram Business Companion

**Production status (2026-12-08): deployed and active.** The Worker `mr-siavash-el-ir-bot` is serving version `ac6f226f-886f-47a1-af2f-6b29109f5c29` on 100% traffic under deployment `11664e09-f5fe-42d5-bd81-432f8fb856aa`. The explicit Worker variable `TELEGRAM_BUSINESS_UPDATES_ENABLED=true` is present. Cloudflare Observability recorded `telegram_webhook_already_registered` after rollout; the scheduled handler writes this event only when the configured webhook URL and all required Business update subscriptions already match.

Migration `0010_telegram_business.sql` has been applied only to Native D1 (`NATIVE_DB`, database `mr-siavash-el-ai-native-state`, UUID `4cb156b8-2c80-41a4-afe8-8966b04515cc`). A pre-migration Time Travel bookmark was captured. All five Business tables and their required column sets passed read-back; the five tables contained zero rows at rollout. The legacy file-bridge database (`DB`, UUID `2caf5405-9da6-48c0-b92f-d79ed40f2915`) was not modified.

Owner commands:
- `/biz` opens the owner-only inline control panel.
- `/bizstatus` shows the latest recorded Business connection and permission snapshot.
- `/bizassist on|off` enables/disables three Persian AI draft replies. The owner must select one approval button before a Business reply is sent.
- `/bizquick add KEY | TEXT`, `/bizquick`, `/bizquick del KEY` manage encrypted quick replies; reply to a customer message with `/bizquick KEY` to use one.
- `/bizreadmode on|off` toggles automatic read receipts; `/bizread` marks one replied-to message read.
- `/bizsummarize` and `/biztranslate LANGUAGE` return private owner-only results for a replied-to customer message.
- `/bizafk set|on|off` configures the encrypted static away responder. AI suggestions take precedence to prevent duplicate responses.
- `/bizbio`, `/bizname` edit Business profile values only when the corresponding live permission is granted.
- `/bizsticker` resends an existing sticker from a replied-to message; it does not convert arbitrary text or photos into a new sticker file.
- `/bizpause` disables AI suggestions, away replies and automatic read receipts immediately while preserving the Business connection and saved quick replies.

Keep automation opt-in: AI drafts, automatic read mode and away replies start off. The subscription to Business updates is active, but it does not itself enable any of those automations. Use `/biz` and `/bizstatus` before opting in. `/bizpause` is the emergency stop.

Business customer message bodies are not stored in Native D1 conversation history and are not passed into owner memory, tasks, Hub, or device tools. AI summary/translation/draft tools send the selected message text to Workers AI only when explicitly invoked/enabled; generated draft buttons are single-use and expire. Away-reply rate limiting stores only a keyed HMAC digest with update/timestamp/delivery metadata.

Live `/health` and `/ready` checks have passed (`status=ok` and `status=ready`). Cloudflare deployment, active 100% version, bindings, D1 schema, scheduled Worker outcome and webhook reconciliation were also verified via Cloudflare API/Observability. A real owner-side message through the connected Business account is still needed to confirm its live rights and end-to-end customer delivery.

Future GitHub Actions deployments need repository secret `CLOUDFLARE_API_TOKEN` and variable `CLOUDFLARE_ACCOUNT_ID`; the automated deployment stopped at credential preflight because those were empty. This release was uploaded and promoted directly through the authenticated Cloudflare connector with the CI-verified main source. No token or secret was copied into chat or source.


## OpenMontage handoff and media import

- `/openmontage CONTENT_DRAFT_ID` requests the owner-scoped ZIP export through HUB `video:read`. The Python Bridge consumer returns it through the existing signed `/bridge/deliver` route. The Worker validates the ZIP signature and size, binds delivery to the active job lease, and stores a SHA-256 receipt so an uncertain retry does not send the same document twice.
- `/openmontageimport CONTENT_DRAFT_ID` is the caption of an MP4 sent as a Telegram **Document**. The Native Worker accepts only the configured owner in a private chat, queues the attachment in encrypted D1 metadata, and the local consumer downloads bytes through the signed `/bridge/download` route. The consumer checks the MP4 container marker, enforces the 20,000,000-byte limit and uploads to HUB using a Telegram-job-derived idempotency key.
- Grant `video:read` and `video:write` separately in the authenticated HUB pairing UI; neither scope is added to existing clients automatically. HUB attaches imported media only to a Telegram `video_brief` or `reel_script` Draft, creates a new revision and clears earlier approval. No publishing, generation, approval or external OpenMontage execution is triggered.
- These commands become production-active only after the updated EL_AI Worker and local consumer are deployed together and an owner Telegram ZIP export + MP4 import round-trip is verified. The currently deployed production Worker v64 is unchanged by this source PR. In Cloudflare Bridge mode, the existing owner-private encrypted attachment queue and signed binary download path carry the MP4 to the local consumer; the consumer validates the MP4 signature and calls the HUB's separately scoped, idempotent upload endpoint. This requires the updated Worker and EL_AI consumer to be deployed together. The current production Worker v64 does not contain this PR's OpenMontage Bridge allowlist change, so do not treat the feature as production-active until deployment and a real owner Telegram round-trip are verified.
