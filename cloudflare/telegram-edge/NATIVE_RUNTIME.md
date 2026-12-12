# Native Cloudflare runtime

## Current source checkpoint — 2026-12-12

The current EL_AI source mainline is `5a51741e7d171a4a12eea686a1207b44142e71ea`. Combined PR #325 supersedes PR #318 and adds the owner-scoped HUB device bridge, bounded read-only `/winprocesses`, and the scoped `/agents` and `/agent` commands. It depends on HUB PR #737 for the v1.3 Agent registry/run API. These changes remain unmerged in this checkpoint and are not available in the deployed Worker; they require successful exact-head CI, source merge, a production Worker deployment and owner-side Telegram round-trip acceptance. Historical Worker version/deployment notes below are dated evidence, not a claim about the latest deployment.


The production Telegram Worker is currently running `TELEGRAM_RUNTIME_MODE=native`. Cloudflare's live deployment API read-back on 2026-12-09 confirms Worker version 62 (`5b9fa7b9-8975-4607-bf42-f9b1e4d5ebdd`) serving 100% of traffic from EL_AI main commit `23b9fb5057814f897f7da7e0402fd618ee1eb129`, in deployment `77b32ef1-a673-4055-994f-c0a0467a887e`. The owner-focused Main Mini App remains served at `/app`. The legacy `DB` file/command bridge remains a separate optional adapter; it is not the production Native conversation store and must not be used as a second Telegram update poller.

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

## Supported Cloudflare-native Telegram experience

The production Native Worker accepts Telegram **private-chat** messages. Every private user receives the public assistant and the public command set. Owner-only commands are accepted only from the configured owner in that owner's private chat. Group, supergroup and channel messages are outside this native conversation runtime.

### Dashboard and Telegram command menu

- `/start` and `/menu` send the self-contained Telegram Widget dashboard. If Widget delivery or the client is unavailable, the Worker falls back to a Rich Message with inline navigation.
- `/guide` and `/help` render the Persian command guide. Pages are `start`, `public`, `privacy`, `ai`, `work` and `tools`; owner pages are redirected to the public guide for non-owners.
- On dashboard launch, the Worker calls Telegram `setMyCommands` with `all_private_chats` scope for the curated public shortcuts. In the configured owner's private chat, it applies a narrower `chat` scope with the curated owner shortcuts as well.
- The proposed PR #325 menu exposes 9 public and 58 owner-only primary shortcuts; this count describes the unmerged source branch, not the deployed Worker. The owner catalogue now includes task completion, note deletion, reminder cancellation, local tools, deterministic calculator/text/JSON tools, polls/quizzes and Business profile/availability controls. Other implemented commands remain available through the Persian topic guide or direct invocation; hiding a command from the menu does not remove its handler or grant/revoke its authorization.
- Telegram command names follow Bot API constraints (lowercase English letters, digits and underscore, up to 32 characters). `/tools_local` is the menu-compatible name; `/tools-local` remains accepted as a backward-compatible text alias.
- The Worker uses `setMySettings` only for inline-query support and a Persian inline placeholder. It does not silently alter privacy mode, group access, callback-query mode or private-topic settings.
- Widget actions are a strict allowlist. The page has no external network requests; viewer identity is derived from Telegram's authenticated update.

### Optional Native Worker to local HUB Bridge

PR [#264](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/pull/264) is merged and included in Worker version 62. Native Worker owner commands are routed only through the allowlisted signed/encrypted D1 Bridge queue. The local EL_AI consumer pulls jobs using signed outbound HTTPS and uses the existing scoped HubClient to contact the HUB bound to loopback. The Worker does not hold HUB access or refresh tokens and does not connect directly to HUB.

- `/pairinfo` returns the stable client UUID from the local consumer, the same identity used by HubClient.
- `/pair CODE` sends a dedicated encrypted one-time pairing payload; only the local consumer exchanges it with HUB.
- `/hub`, `/tools`, `/note`, `/notes`, `/queue`, `/winstatus`, and `/wintasks` are relayed through the configured consumer according to owner and capability gates.
- HUB use remains opt-in: the local consumer must be running, `HUB_INTEGRATION_ENABLED=true`, the owner must complete pairing, and each required Hub scope must be granted separately.
- Native `/task`, `/tasks`, `/memory`, `/notes`, and reminders are not aliases for HUB canonical records. Native D1 and HUB state remain distinct.
- Do not run local Telegram polling while the production webhook owns the same bot token.

A successful Worker deployment proves only that the edge runtime is updated. It does not prove local consumer availability, HUB pairing, owner scopes, refresh/revocation, Bridge replay/lease/idempotency or physical EL_AGENT acceptance.

### Owner Main Mini App

- Production URL: `https://mr-siavash-el-ir-bot.mrsiavashirbot.workers.dev/app`.
- The Main Mini App is an owner-only Persian RTL workspace for Native EL_AI tasks, encrypted notes and reminders. It validates Telegram Web App `initData` server-side and uses the existing `NATIVE_DB` and encryption key.
- Its task, note and reminder records are Telegram-runtime-local. They are not HUB canonical tasks or private memory. The Mini App does not expose a HUB credential or connect to the local HUB.
- BotFather must be configured with this URL as the Main Mini App URL. Deployment alone does not configure BotFather or prove owner-device visual/CRUD acceptance.

### Public commands

- `/start`, `/menu`, `/guide`, `/help`: dashboard and guide.
- `/website`: return the official public MR_SIAVASH_AI website as a fixed Telegram URL button; it does not establish a website account, shared session, or identity link.
- Voice transcription: send a voice/audio file and choose **تبدیل به متن**; transcription is owner-private, one-use, and limited to 2 MB. Audio is sent to Cloudflare Workers AI only after the owner selects transcription; the Worker persists neither audio contents nor the resulting transcript. Encrypted file metadata expires after 10 minutes and is removed by the minute maintenance job.
- `/me`, `/user`, `/stats`: the invoking user's own Telegram profile fields and this bot's per-user conversation counts. Public history is off by default.
- `/history on|off|clear`: opt-in, disable-and-delete, or clear the current per-user public archive.
- `/search QUERY`: search only the invoking user's own archive; public users must first enable `/history on`.
- `/gpinfo @GROUP`: aggregate group/member/admin counts only after Telegram confirms both the bot and requester are administrators.
- `/uchk @GROUP` and `/namechk @GROUP`: current public group/channel details; no private account or username-history lookup.
- `/number +E164`: formatting validation only, not identity or subscriber lookup.
- `/sticker`: safe metadata for a sticker sent in the same private chat.
- `/stop`, `/status`, `/clear`: stop active generation, inspect readiness, or clear this user's public archive. For the owner, `/clear` clears only the active conversation session.

### Owner-only commands

- Local Bridge and HUB: `/pairinfo` shows the local EL_AI installation identity, `/pair CODE` completes one-time HUB pairing through the local consumer, `/hub` checks the local HUB connection, `/tools` reads the permitted tool catalogue, and `/note` / `/notes` manage private HUB notes. `/queue` shows aggregate Bridge queue counts. `/winstatus` and `/wintasks` are read-only EL_AGENT checks relayed through the same local consumer.

- Conversation: `/model`, `/session`, `/persona [balanced|concise|technical|reset]`, `/intent GOAL`, `/translate LANGUAGE | TEXT`, `/summarize TEXT`.
- Productivity completion: `/done TASK_ID`, `/forget MEMORY_ID`, `/cancelremind REMINDER_ID`.
- Allowlisted tools: `/tools_local` (legacy `/tools-local` alias), `/research`, `/calc`, `/textstats`, `/jsoncheck`, `/poll`, `/quiz`.
- Tasks: `/task TITLE`, `/tasks`, `/done TASK_ID`.
- Encrypted notes: `/memory TEXT`, `/memories`, `/forget MEMORY_ID`.
- Reminders: `/remind ISO-8601 | TEXT`, `/reminders`, `/cancelremind REMINDER_ID`.
- Interactive: `/poll QUESTION | OPTION 1 ; OPTION 2` and `/quiz QUESTION | CORRECT OPTION ; OTHER OPTION`.
- Telegram Business: `/biz` panel, `/bizpause` emergency stop, `/bizstatus`, owner-only `/biztestai` synthetic Workers AI Binding probe, `/bizassist on|off`, `/bizautonomy off|draft|allowlist|all`, `/bizstyle on|off|status|add`, `/bizcontacts`, `/bizreport`, `/bizquick [list|add|del]`, `/bizreadmode on|off`, `/bizafk`, `/bizbio`, `/bizname`. On a replied Business customer message, `/bizcontact allow|block|default`, `/bizforget`, `/bizsuggest`, `/bizquick KEY`, `/bizread`, `/bizsticker`, `/bizsummarize`, and `/biztranslate LANGUAGE` operate only on that replied message.

The owner-only `/persona` command stores one fixed response-style key (`balanced`, `concise`, or `technical`) in the native D1. The setting is read only for the owner's private model context; public requests keep the unchanged baseline prompt. Unknown values fall back to `balanced`, and free-form prompt text is never persisted. Migration `0009_native_owner_preferences.sql` creates the constrained preferences table.

Owner sessions have independent encrypted context. The default session cannot be deleted or renamed. Task and note content is encrypted in the dedicated Native D1. Reminder times require an explicit timezone and must be between one minute and one year in the future. Polls/quizzes accept 2–12 options; question and option lengths are bounded in UTF-16 units. Poll delivery uses a digest-only outbox and an ambiguous send is never automatically replayed.

**HUB ownership boundary:** the Native Worker's `/task`, `/tasks`, `/done`, `/memory`, `/memories`, `/forget` and reminder commands use owner-scoped Native D1 tables. They are Telegram-local records and are not synchronized with HUB's canonical cross-product task or private-memory repositories. Do not describe them as shared HUB state. The separate local Python runtime has its own paired HubClient and scope checks.

### Optional HUB bridge

A subset of owner commands (including `/pairinfo`, `/pair`, `/hub`, `/tools`, `/taskplan`, `/agentplan`, task-plan lifecycle/evidence commands, selected memory/context commands and video metadata commands) is forwarded by the Native Worker as encrypted, signed queue jobs. The local Python EL_AI consumer must be running in `cloudflare_bridge` mode; HUB access additionally requires `HUB_INTEGRATION_ENABLED=true`, the owner-initiated one-time pairing flow, an OS-backed credential store and each independently granted HUB scope. The Worker does not store the HUB access or refresh token.

In Native mode, `/pairinfo` is routed through the Bridge to the local consumer. It returns the Telegram owner ID and the stable UUID from `state_dir/client-id`, the same identity used by `HubClient`. `/pair CODE` is delivered as a dedicated encrypted one-time-code payload and exchanged only by the local consumer. If the consumer or HUB is offline, the Native assistant remains available and delegated jobs stay subject to the Bridge lease policy. The Worker never sees HUB access or refresh tokens.

This is an optional owner-controlled local path, not a direct Worker-to-HUB network connection. It does not forward ordinary free-form Native Worker chat to HUB. Native `/task`, `/tasks`, `/memory`, `/memories` and reminder commands remain in Native D1; they are not aliases for HUB task/memory endpoints.

### Tool and privacy boundaries

- `/research` uses only the curated education catalogue: Python, software engineering, artificial intelligence, machine learning, computer networking, Linux, mathematics, astronomy, geography and technical English. Arbitrary search strings and URLs are not accepted.
- `/calc`, `/textstats` and `/jsoncheck` are bounded deterministic tools. The registry does not expose arbitrary code execution or a state-changing external action.
- Public conversation archives are opt-in, AES-GCM encrypted, per-user scoped and retained for at most 30 days. Owner context, notes, tasks, reminders and session history are never read for public requests.
- Owner AI and tool requests have request limits, bounded context/output and audit records. Partial AI output is not saved as a completed conversation.
- Business updates use a separate event route. Customer updates are never parsed as owner commands and never enter the owner's assistant sessions, memory, tasks, Hub scopes or device tools. Draft mode sends bounded message text/captions to Workers AI only when `/bizassist on` is enabled; drafts remain encrypted and owner-approved.
- Autonomous Business replies remain off by default. `/bizautonomy allowlist` replies only to contacts explicitly allowed through `/bizcontact allow`; `/bizautonomy all` replies to any private Business customer except blocked contacts. Every generated reply is labeled as AI-generated. The first reply also discloses the limited encrypted same-contact conversation context.
- Per-contact context is keyed by a keyed HMAC of the connection/chat identity, encrypted in the dedicated Native D1, bounded to eight messages and 30 days, and kept separate for every connection/customer pair. The owner can erase one customer's context with `/bizforget`. Customer chat IDs and raw customer text are not stored in plaintext in these autonomy tables.
- Writing-style adaptation uses only explicit owner-provided samples (`/bizstyle add`); the samples are encrypted, expire after 90 days and affect tone/structure only. This is example-conditioned prompting, not model fine-tuning or autonomous identity imitation.
- Important, urgent, ambiguous or sensitive messages are sent to the owner for review, not automatically answered. Delivery outcomes, escalation and errors are recorded without customer message text or raw chat IDs, and retained for up to 30 days. `/bizpause` disables the new autonomy level as well as previous Business automations.
- The autonomous extension requires migration `0011_business_ai_autonomy.sql` on `NATIVE_DB`. Do not enable the new mode until its schema verification and real owner-controlled Business-account acceptance tests pass.
- The local Python polling runtime has a broader, separate command catalogue. Do not copy its commands into this Cloudflare Native menu unless the Native Worker dispatcher and tests are updated too.

### Explicitly not enabled

Private Topic Sidebar, topic-scoped conversations, `callback_query_mode=inline/auto`, callbacks handled through `inline_message_id`, group Widgets, Shared Widgets, Guest Mode and unfinished Rich/ephemeral features are not exposed as working menu items by this release. Bot API 10.5 provides some of these platform-level capabilities, but the corresponding EL_AI authorization, storage isolation and callback dispatch are not complete. In particular, do not enable Topic Sidebar until conversations, tasks, notes, reminders, generations and deletion confirmations are all scoped by `message_thread_id`.

The complete user-facing command reference, syntax and examples lives in [USER_GUIDE_FA.md](../../docs/telegram/USER_GUIDE_FA.md).
## Development

Copy `wrangler.native.dev.jsonc.example` to an ignored local config file, create a separate development D1 database and test Telegram bot, and configure independent development secrets. Do not reuse the production D1 database or production bot token in development.

Apply the native runtime's standalone migrations to the isolated development database:

```bash
npx wrangler d1 migrations apply mr-siavash-el-ai-native-state-dev --local --config wrangler.native.dev.jsonc
npm test
npx wrangler dev --config wrangler.native.dev.jsonc
```

For remote development, create a dedicated development database and test bot first, set the five secret bindings, and use only that local development config with `--remote`. Never use the all-zero placeholder database ID remotely.

## Production release gate

The Cloudflare production Worker `mr-siavash-el-ir-bot` is running Native mode. The legacy file-bridge database (`DB`) and owner assistant database (`NATIVE_DB`) are separate and must remain separate.

### Historical production Business release (2026-12-08)

The following version 60 record documents the Business Companion rollout at 00:24 UTC. It was superseded later on 2026-12-08 by Native Worker version 61; it is retained below as rollout history, not as the current active deployment.

- Historical Worker version: `ac6f226f-886f-47a1-af2f-6b29109f5c29` (version 60), 100% traffic at that rollout.
- Deployment ID: `11664e09-f5fe-42d5-bd81-432f8fb856aa`.
- Source commit annotation: `3f2d0240c58d560aee42218bec50b18b1d3f7d14`.
- Active Worker binding: `TELEGRAM_BUSINESS_UPDATES_ENABLED=true`.
- `native-migrations/0010_telegram_business.sql` has been applied only to `NATIVE_DB` (`mr-siavash-el-ai-native-state`, UUID `4cb156b8-2c80-41a4-afe8-8966b04515cc`). A pre-migration D1 Time Travel bookmark was captured: `00000041-00000000-0000513b-f191a11c013681bc4e67470fa04b691d`.
- All five Business tables and required column sets passed production read-back; all five were empty at rollout. The legacy `DB` file-bridge store (`mr-siavash-el-ir-bot-state`, UUID `2caf5405-9da6-48c0-b92f-d79ed40f2915`) was not migrated.
- Cloudflare Observability recorded `telegram_webhook_already_registered` after rollout. In the Worker code this event is emitted only after the scheduled handler finds both the webhook URL and the required update subscription set (including `business_connection`, `business_message`, `edited_business_message`, and `deleted_business_messages`) correct.
- Scheduled Worker invocations after deployment show outcome `ok`; Cron schedules, compatibility date, observability and existing bindings/secrets were read back and preserved.

Live `/health` and `/ready` checks now pass: `/health` returned `status=ok` and `/ready` returned `status=ready`. Cloudflare API/Observability read-back also confirmed the active 100% version, binding inventory, Native D1 schema, scheduled Worker outcome and Business webhook reconciliation. The remaining end-to-end acceptance is an owner-initiated test message through the connected Telegram Business account, which confirms the live permission set and customer delivery.

### Future GitHub Actions deployments

The post-merge GitHub Actions deployment run [#101](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/actions/runs/48371529746) stopped at its credential preflight because repository Actions secret `CLOUDFLARE_API_TOKEN` and variable `CLOUDFLARE_ACCOUNT_ID` were empty; the workflow skipped D1 and deployment steps. Independent Cloudflare API read-back nevertheless confirms that Worker version 62 for merged main commit `23b9fb5057814f897f7da7e0402fd618ee1eb129` is active at 100% traffic. The version annotation records a version upload. Do not attribute that release to the failed Actions job.

For future automatic GitHub Actions deployments, configure:

- Secret `CLOUDFLARE_API_TOKEN`: scoped to this Cloudflare account with `Workers Scripts Write` and `D1 Write`, plus the read permissions needed for deployment and schema preflight.
- Variable `CLOUDFLARE_ACCOUNT_ID`: `ae50292f7e60c0d6d0052727e61c4033`.

Then run `Deploy Cloudflare Telegram Edge` from `main` or allow the next main push to trigger it. The deployment workflow verifies `DB` independently, resolves `NATIVE_DB` by binding name, validates the EL_AI core schema, captures a D1 bookmark, applies migration 0010 only to Native D1, checks the five Business tables, publishes the CI-verified Worker, and reads back deployment percentage, binding inventory, compatibility date, Cron, `/health` and `/ready`. If preflight fails, deployment stops before migration; if post-deploy verification fails, the workflow attempts to restore the prior 100% version.

### Current production read-back (2026-12-10)

The latest verified Cloudflare deployment remains Worker version 64 (`0a770531-42ce-46ff-9a2e-bf55904d68f8`), deployment `539b74c9-9ca3-4c24-9c45-c6c8f8f0b7f6`, serving 100% of traffic from runtime source commit `6bbe1a1d88daca2e48f0d42f4d967b7c4c27bcc7`. EL_AI main is now `0c8f0ec2f48cea57aadd7605ed60d7a1af42870d` and includes PR #291's OpenMontage command/Bridge source, but this source is not deployed. The post-merge deployment workflow [48560825919](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/actions/runs/48560825919) passed the Python/Worker verification jobs, then stopped at credential preflight because the repository Actions secret `CLOUDFLARE_API_TOKEN` and variable `CLOUDFLARE_ACCOUNT_ID` were empty. D1 schema preflight and Worker upload were skipped. No D1 migration, webhook, secret, or production setting was changed by this release attempt.

The active version's binding inventory, compatibility date, observability settings and two Cron schedules remain as previously read back; secret values were not read or exposed. Public `/health` and `/ready` have not been independently re-probed after v64 in this audit. Live `/openmontage` export, `/openmontageimport` MP4 return, owner Telegram delivery, HUB pairing/refresh/revocation and connected-account acceptance must not be claimed until the updated source is deployed and real owner-side checks pass.

### Business automation defaults

The webhook subscription is enabled in the production Worker, but the owner-level automations remain off until explicitly enabled in the private bot chat. `/bizassist on` enables AI drafts (owner approval required), `/bizreadmode on` enables automatic read receipts, and `/bizafk on` enables the static away responder. `/bizpause` disables all three without deleting the Business connection or saved quick replies.

Do not apply Native migrations to `DB` or to the legacy file-bridge state store. Migration 0010 is additive and idempotent; future schema changes require a new numbered migration rather than editing an already-applied migration.

A successful repository test or Worker readiness response alone is not end-to-end acceptance.
## Owner-only Bot API settings report

The `/botsettings` command calls only Telegram `getMe` and renders a bounded, sanitized BotFullInfo readout for the configured owner in a private chat. It does not call `setMySettings`, change group/privacy permissions, alter webhook subscriptions, or modify Callback Query Mode. Unknown fields are shown as unavailable rather than guessed. The command appears in the owner-only Bot command menu.


## Owner-only private bot invite link

The `/botinvite` command reads the bot's official username through Telegram `getMe` and displays the documented `https://t.me/botinvite/<username>` link. The command does not invite or message anyone by itself; the owner must open the link and choose recipients in Telegram. Telegram documents a maximum of 10 invitees per action. The command is private to the configured owner.
