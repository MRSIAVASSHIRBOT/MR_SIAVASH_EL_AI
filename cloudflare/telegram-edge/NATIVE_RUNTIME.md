# Native Cloudflare runtime

The native runtime is selected with `TELEGRAM_RUNTIME_MODE=native`. The default remains the legacy bridge mode until the production release is explicitly approved and verified.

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
- On dashboard launch, the Worker calls Telegram `setMyCommands` with `all_private_chats` scope for public commands. In the configured owner's private chat, it applies a narrower `chat` scope containing the public and owner-only catalogue.
- Telegram command names follow Bot API constraints (lowercase English letters, digits and underscore, up to 32 characters). `/tools_local` is the menu-compatible name; `/tools-local` remains accepted as a backward-compatible text alias.
- The Worker uses `setMySettings` only for inline-query support and a Persian inline placeholder. It does not silently alter privacy mode, group access, callback-query mode or private-topic settings.
- Widget actions are a strict allowlist. The page has no external network requests; viewer identity is derived from Telegram's authenticated update.

### Public commands

- `/start`, `/menu`, `/guide`, `/help`: dashboard and guide.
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

- Conversation: `/model`, `/session`, `/persona [balanced|concise|technical|reset]`, `/intent GOAL`, `/translate LANGUAGE | TEXT`, `/summarize TEXT`.
- Allowlisted tools: `/tools_local` (legacy `/tools-local` alias), `/research`, `/calc`, `/textstats`, `/jsoncheck`.
- Tasks: `/task TITLE`, `/tasks`, `/done TASK_ID`.
- Encrypted notes: `/memory TEXT`, `/memories`, `/forget MEMORY_ID`.
- Reminders: `/remind ISO-8601 | TEXT`, `/reminders`, `/cancelremind REMINDER_ID`.
- Interactive: `/poll QUESTION | OPTION 1 ; OPTION 2` and `/quiz QUESTION | CORRECT OPTION ; OTHER OPTION`.
- Telegram Business: `/biz` panel, `/bizpause` emergency stop, `/bizstatus`, `/bizassist on|off`, `/bizquick [list|add|del]`, `/bizreadmode on|off`, `/bizafk`, `/bizbio`, `/bizname`. On a replied Business customer message, `/bizsuggest`, `/bizquick KEY`, `/bizread`, `/bizsticker`, `/bizsummarize`, and `/biztranslate LANGUAGE` operate only on that replied message.

The owner-only `/persona` command stores one fixed response-style key (`balanced`, `concise`, or `technical`) in the native D1. The setting is read only for the owner's private model context; public requests keep the unchanged baseline prompt. Unknown values fall back to `balanced`, and free-form prompt text is never persisted. Migration `0009_native_owner_preferences.sql` creates the constrained preferences table.

Owner sessions have independent encrypted context. The default session cannot be deleted or renamed. Task and note content is encrypted in the dedicated native D1. Reminder times require an explicit timezone and must be between one minute and one year in the future. Polls/quizzes accept 2–12 options; question and option lengths are bounded in UTF-16 units. Poll delivery uses a digest-only outbox and an ambiguous send is never automatically replayed.

### Tool and privacy boundaries

- `/research` uses only the curated education catalogue: Python, software engineering, artificial intelligence, machine learning, computer networking, Linux, mathematics, astronomy, geography and technical English. Arbitrary search strings and URLs are not accepted.
- `/calc`, `/textstats` and `/jsoncheck` are bounded deterministic tools. The registry does not expose arbitrary code execution or a state-changing external action.
- Public conversation archives are opt-in, AES-GCM encrypted, per-user scoped and retained for at most 30 days. Owner context, notes, tasks, reminders and session history are never read for public requests.
- Owner AI and tool requests have request limits, bounded context/output and audit records. Partial AI output is not saved as a completed conversation.
- Business updates use a separate event route. Customer updates are never parsed as owner commands or stored in the assistant conversation tables. The AI suggestion path sends the message text/caption to Workers AI only when `/bizassist on` is enabled; encrypted reply drafts contain only connection/chat/message identifiers and generated suggestions. No customer message body is persisted in EL_AI.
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

The production Worker runs the Native runtime with separate bindings for the legacy file-bridge database (`DB`) and owner assistant database (`NATIVE_DB`). Keep those stores separate.

The GitHub Actions deploy pipeline is the only supported Business activation path. It runs only after a CI-verified commit reaches `main` (or an explicitly dispatched main-branch workflow). Before uploading the Worker it:
### Required GitHub Actions deployment credentials

The deployment job requires repository Actions configuration before it can reach D1 preflight:

- Add repository secret `CLOUDFLARE_API_TOKEN`. Use a Cloudflare token restricted to the intended account with `Workers Scripts Write` and `D1 Write`; include the read permissions required to inspect Worker settings/deployments and D1 metadata/bookmarks. Do not copy this token into source, workflow YAML, Telegram or issue comments.
- Add repository variable `CLOUDFLARE_ACCOUNT_ID` with the production account identifier `ae50292f7e60c0d6d0052727e61c4033`.
- Run `Deploy Cloudflare Telegram Edge` manually from the `main` branch through GitHub Actions (`workflow_dispatch`) after both values are configured.

The 2026-12-08 main-branch attempt stopped at `Verify deployment credentials are configured`: both environment values were empty. The queue preflight, Native D1 bookmark/migration, Worker version upload and deployment promotion were all skipped. This is a safe stop; no production D1, webhook, Worker variable, secret or deployment was changed by that attempt.


1. Verifies the Worker binding inventory and active 100% deployment.
2. Checks the file-bridge queue schema only against the exact `DB` binding.
3. Resolves `NATIVE_DB` by binding name, verifies its database name and an existing EL_AI core table, and records a pre-migration D1 Time Travel bookmark.
4. Applies the additive `native-migrations/0010_telegram_business.sql` migration only to `NATIVE_DB`, then verifies the required columns in all five Business tables.
5. Uploads the CI-verified Worker version with `TELEGRAM_BUSINESS_UPDATES_ENABLED=true`, preserving all existing bindings and secrets.
6. Promotes only if the previous 100% version is still active, then verifies deployment percentage, binding inventory, compatibility date, Cron schedules, `/health` and `/ready`. Any failed post-deploy verification attempts an automatic rollback to the recorded previous version.

The Business event subscription does not become active from a local code change alone. The migration must be applied and the released Worker must carry the explicit variable. The away reply, AI suggestions and automatic read mode remain individually disabled until the owner opts in through the bot.

Do not apply Native migrations to `DB` or to the legacy file-bridge state store. D1 migrations are additive and idempotent; future column/table changes after migration 0010 must use a new numbered migration instead of editing an already-applied migration.

A successful repository test or Worker readiness response alone is not end-to-end acceptance.


## Owner-only Bot API settings report

The `/botsettings` command calls only Telegram `getMe` and renders a bounded, sanitized BotFullInfo readout for the configured owner in a private chat. It does not call `setMySettings`, change group/privacy permissions, alter webhook subscriptions, or modify Callback Query Mode. Unknown fields are shown as unavailable rather than guessed. The command appears in the owner-only Bot command menu.


## Owner-only private bot invite link

The `/botinvite` command reads the bot's official username through Telegram `getMe` and displays the documented `https://t.me/botinvite/<username>` link. The command does not invite or message anyone by itself; the owner must open the link and choose recipients in Telegram. Telegram documents a maximum of 10 invitees per action. The command is private to the configured owner.
