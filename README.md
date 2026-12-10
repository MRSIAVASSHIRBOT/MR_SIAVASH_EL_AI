# MR_SIAVASH_EL_AI

Advanced Telegram interface for the MR_SIAVASH ecosystem.

> **Current portfolio alignment (2026-11-27):** EL_AI is one of the four canonical ecosystem products and owns the complete Telegram bot implementation boundary: update intake, polling/webhook adapters, identity, commands, conversation, delivery state and user-facing responses. The Cloudflare Worker deployed from this repository is an EL_AI transport adapter, not a fifth product or a separate bot repository. EL_AI owns Telegram command semantics and delivery policy; the Worker provides webhook ingress and an encrypted, signed queue for the optional local consumer. The local consumer never starts a second Telegram polling connection in bridge mode.
>
> **Canonical governance:** [ADR-0051 — four-product scope and EL_AI Telegram ownership](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_HUB_AI/blob/main/docs/architecture/decisions/ADR-0051-four-product-ecosystem-scope-and-telegram-ownership.md) · [G0–G12 governance](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_HUB_AI/blob/main/docs/GOVERNANCE_PRODUCT_STRATEGY_G0_G12.md) · [EL_AI phases E0–E14](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_HUB_AI/blob/main/docs/roadmap/FOUR_PRODUCT_TECHNICAL_PHASES.md) · [Requirements](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_HUB_AI/blob/main/docs/requirements/ECOSYSTEM_REQUIREMENTS.md)


**Operational capabilities:** [AWI, GPI, CGI, PAIOS, gap detection, planning, self-evaluation, quality and security requirements](docs/OPERATIONAL_CAPABILITIES.md).

**Product scope:** hybrid public + owner experience, with private memory, task planning and policy-controlled execution delegated to MR_SIAVASH_HUB_AI.

## Trust boundaries

- EL_AI owns Telegram transport, Telegram identity mapping, command routing and user-facing delivery.
- MR_SIAVASH_HUB_AI remains authoritative for private memory, tasks, agents, approvals, tool policy and audit.
- MR_SIAVASH_AI is a public website and public-knowledge Gateway only.
- No shared database, browser-held Hub credential, public tunnel, or implicit trust between projects.
- Private Hub access uses owner-initiated, Telegram-ID-bound pairing and dedicated scoped API routes.
- Hub credentials are stored in an OS-backed credential manager by default. Headless deployments may explicitly select AES-256-GCM encrypted file storage with a 32-byte key injected by the host secret manager; no plaintext fallback, owner password, or unrestricted Hub session is stored by EL_AI.
- Public website queries send only the current message to the allowlisted public Gateway; private Hub context is never forwarded.

## Current production topology (Cloudflare read-back and main refresh 2026-12-10)

The production Telegram ingress is the Cloudflare Worker `mr-siavash-el-ir-bot`, running EL_AI Native mode. Cloudflare API read-back on 2026-12-10 confirms active Worker version `0a770531-42ce-46ff-9a2e-bf55904d68f8` (version 64), deployment `539b74c9-9ca3-4c24-9c45-c6c8f8f0b7f6`, serving 100% of traffic from EL_AI main source commit `6bbe1a1d88daca2e48f0d42f4d967b7c4c27bcc7`.

The Worker has two deliberately separate D1 bindings:
- `NATIVE_DB`: the EL_AI Native conversation, owner context, session, productivity and Business state store (`mr-siavash-el-ai-native-state`, UUID `4cb156b8-2c80-41a4-afe8-8966b04515cc`).
- `DB`: the isolated legacy signed file/command bridge store (`mr-siavash-el-ir-bot-state`, UUID `2caf5405-9da6-48c0-b92f-d79ed40f2915`).

The Business release has `TELEGRAM_BUSINESS_UPDATES_ENABLED=true` on the active Worker. The scheduled Worker reconciled the existing webhook/update subscription set, scheduled invocations reported `ok`, and the live `/health` and `/ready` endpoints returned `status=ok` and `status=ready`. The current release evidence and the remaining Business acceptance check are listed below.

**State ownership clarification:** Native Worker `/task`, `/memory` and `/remind` records are owner-scoped Telegram-runtime records in `NATIVE_DB`. They are not synchronized with HUB's canonical cross-product tasks or private memory. Shared tasks, plans, memory, policy, approvals and audit remain HUB-owned. The separate local Python runtime uses HubClient/pairing for scoped HUB operations; it does not share the Native Worker's conversation/session database.

The local Python `local_polling` mode is an alternate development/local transport. Do not run it against the same production bot token while the Cloudflare Worker owns the webhook. In `cloudflare_bridge` mode, the local consumer pulls only allowlisted, signed jobs; that is a separate adapter and does not create a second Telegram update poller.

The optional Native-to-local HUB Bridge was merged in [PR #264](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/pull/264) and remains included in active Worker version 64. The Native Worker forwards only its allowlisted owner commands through the existing signed/encrypted D1 Bridge queue. The owner-controlled local EL_AI consumer pulls the jobs over signed outbound HTTPS, exchanges a one-time pairing code with the loopback HUB, and stores HUB credentials in the OS credential vault. The Worker never holds HUB access/refresh tokens and never connects directly to HUB. The local consumer must be running, and HUB integration and each scope remain explicit opt-ins. Native D1 tasks, notes and reminders stay separate from HUB canonical state. Live pairing, refresh/revocation and owner Telegram acceptance remain open.

## Current implementation and production status (main and production Worker read back 2026-12-10)

**Main/production release boundary — 2026-12-10:** main is `6bbe1a1d88daca2e48f0d42f4d967b7c4c27bcc7`. PR [#286](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/pull/286) adds the owner-scoped Telegram Mini App menu button; PR [#366](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_AI/pull/366) updates the public Contact page with the Telegram deep link and owner entry instructions. The website change is published on GitHub Pages. Exact-head EL_AI Python 3.11/3.12 CI, Telegram Edge Worker tests, Workflow Security Audit and OpenSSF Scorecard passed. The post-merge deployment workflow [#48446396506](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/actions/runs/48446396506) stopped at the known Cloudflare credential preflight; D1 and deployment steps were skipped. A separate direct Cloudflare API upload and 100% traffic deployment succeeded. Read-back confirms Worker v64 (`0a770531-42ce-46ff-9a2e-bf55904d68f8`), deployment `539b74c9-9ca3-4c24-9c45-c6c8f8f0b7f6`, sourced from this main commit. This change adds no D1 migration and did not change the webhook, secrets, bindings, Cron or observability settings. The owner must still invoke `/start` or `/menu` in the private bot chat and confirm the menu button opens a valid Telegram-authenticated Mini App session.

Telegram Business Companion is merged into `main` in [PR #258](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/pull/258) and its Worker code and Native D1 schema are deployed. Its owner-only control panel, Persian AI reply drafts with explicit owner approval, encrypted quick replies, read receipts, private translation and summary tools, away responder, profile edits, and emergency pause are available in production. Real connected-account message acceptance is still a separate owner-side test. `/bizsticker` currently re-sends an existing sticker; it does not convert arbitrary text or pictures into a new WebP sticker file.

The owner-focused Persian RTL Main Mini App was added in [PR #260](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/pull/260) and remains included in active Worker version 64. It opens at `/app` and manages Native EL_AI tasks, encrypted notes and reminders. Its data remains Telegram-runtime-local; it is not HUB shared memory or task state. A profile-level BotFather Main Mini App deep link is optional; owner-device visual/CRUD acceptance remains outstanding.

### Production deployment evidence

- Cloudflare Worker: `mr-siavash-el-ir-bot`.
- Active version: `0a770531-42ce-46ff-9a2e-bf55904d68f8` (version 64), serving 100% of traffic.
- Deployment: `539b74c9-9ca3-4c24-9c45-c6c8f8f0b7f6`, created 2026-12-10 at 01:14:42 UTC.
- Source annotation: `6bbe1a1d88daca2e48f0d42f4d967b7c4c27bcc7` (PR #286).
- `TELEGRAM_BUSINESS_UPDATES_ENABLED=true` is present on the active Worker version. Cloudflare Observability recorded `telegram_webhook_already_registered` after rollout; this event is emitted only after the scheduled handler finds the production webhook URL and required Business update subscriptions already correct.
- Worker scheduled invocations in Observability report outcome `ok` after rollout. Existing Cron schedules, compatibility date, observability settings, and all prior bindings/secrets were read back and preserved.

### Production D1 migration

Migration `0010_telegram_business.sql` was applied only to `NATIVE_DB` (`mr-siavash-el-ai-native-state`, UUID `4cb156b8-2c80-41a4-afe8-8966b04515cc`). A pre-migration D1 Time Travel bookmark was recorded: `00000041-00000000-0000513b-f191a11c013681bc4e67470fa04b691d`. All five new Business tables and their required columns were read back successfully; each contained zero rows at rollout.

The legacy file-bridge `DB` (`mr-siavash-el-ir-bot-state`, UUID `2caf5405-9da6-48c0-b92f-d79ed40f2915`) was not migrated or modified. Its queue schema was checked independently.

### Test and rollout status

On merged commit `cde975493cb8958a8b5e09369d9cc984eeb24460`, GitHub Actions CI run [48403087882](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/actions/runs/48403087882), Telegram Edge Worker tests [48403087947](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/actions/runs/48403087947), Workflow Security Audit [48403087903](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/actions/runs/48403087903), and OpenSSF Scorecard [48403087823](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/actions/runs/48403087823) passed. GitHub Actions deployment run [48403087904](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/actions/runs/48403087904) stopped at credential preflight because `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` were empty; its D1 and deployment steps were skipped. A separate direct Cloudflare API upload/deployment succeeded, and read-back confirms Worker version 63 for this exact commit is active at 100% traffic. Configure the GitHub Actions secret and variable for future automatic deployments; never place the token in source or chat.

Cloudflare API read-back on 2026-12-10 confirms deployment `94010af9-cdd3-48c1-aa31-8668e8b49d41`, Worker version 63 (`4743a19b-c909-4ac9-b7e6-29a5366a430a`), source commit `cde975493cb8958a8b5e09369d9cc984eeb24460`, and 100% traffic allocation. All 13 expected binding names/types, compatibility date `2026-11-30`, observability settings and both Cron schedules were preserved. The independent DB read-back confirms `telegram_jobs.output_delivered_at` and `telegram_jobs.output_sha256`; Native D1 contains the existing owner tasks, notes/reminders, Business and core tables. Secret values were not read. Post-deployment public HTTP smoke checks returned `/health` = `status=ok`, `/ready` = `status=ready`, and `/app` served the Persian RTL Main Mini App. These checks do not prove owner-device initData authentication/CRUD, a real Business message, or live HUB pairing.


### Latest website ↔ Telegram Mini App release — 2026-12-10

- Website PR [#366](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_AI/pull/366) is merged and GitHub Pages publication succeeded; the live Contact page now links to `https://t.me/MR_SIAVASH_EL_AI?start=website` and explains the owner flow.
- EL_AI PR [#286](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/pull/286) is merged. The owner-only `setChatMenuButton` entry is configured when the owner sends `/start` or `/menu`; public chats do not receive the personal workspace menu item.
- Post-deploy HTTP smoke checks: `/health` returned `status=ok`; `/ready` returned `status=ready`; `/app` served the Persian RTL Mini App.
- Cloudflare read-back verified all 13 binding names/types, the two existing D1 binding targets, Observability, Cron schedules, and 100% traffic on Worker v64. No D1 write/migration, webhook change, or secret change was performed.
- Owner-device acceptance remains open: send `/start` or `/menu` in the private bot chat, open **فضای شخصی**, and verify the authenticated owner workspace and a basic task/note/reminder round trip. See the [dated production release checkpoint](docs/operations/production-release-checkpoint-2026-12-10-telegram-mini-app.md) for the full deployment and CI evidence.

The Business feature guide is [docs/telegram/business-companion-v1.md](docs/telegram/business-companion-v1.md); the complete Persian command guide is [docs/telegram/USER_GUIDE_FA.md](docs/telegram/USER_GUIDE_FA.md); the Worker rollout gate is in [cloudflare/telegram-edge/NATIVE_RUNTIME.md](cloudflare/telegram-edge/NATIVE_RUNTIME.md).
## Future self-mode architecture

The product roadmap separates three concerns: (1) the current Telegram Business Bot API adapter, (2) a future local-first owner-account adapter kept on the owner-controlled device, and (3) optional AI/provider API credentials. These are separate permission and credential boundaries. The proposed setup never collects passwords, login codes, session strings or provider API keys in ordinary chat text; the bot may initiate a secure one-time WebApp or local setup flow instead. See [ADR: Dual Telegram Self Modes](docs/architecture/ADR-dual-telegram-self-modes.md). The owner-account adapter and provider vault are proposed only and are not implemented in this release.

See docs/architecture/overview.md, docs/security/threat-model.md, and docs/roadmap/implementation-plan.md.

Telegram transport operations and Cloudflare/Windows Agent bridge recovery are documented in [the resilient bridge runbook](docs/operations/cloudflare-local-agent-bridge-runbook.md). The older Cloudflare bridge observations remain in [the architecture note](docs/architecture/cloudflare-telegram-edge-bridge.md).
## Development

Python 3.11+.

```bash
python -m venv .venv
# activate the virtual environment, then:
python -m pip install -e ".[dev]"
# Only needed for local Python/offline audio processing:
python -m pip install -e ".[audio]"
cp .env.example .env
python -m el_ai
```

The default Python transport is local Telegram long polling. The Cloudflare Worker is the owner-private Telegram webhook and serves the optional local Bridge for non-audio files and commands. Audio/voice uploads instead offer 3D and 8D buttons; after selection, an inline Telegram Mini App opens on the user's phone. The Worker verifies Telegram `initData`, fetches the original file from Telegram, and streams it to that authenticated Mini App. The phone's Web Audio API decodes and spatially renders the file, then uploads a bounded PCM-16 stereo WAV to the Worker, which validates the WAV and sends it back to the same chat with `sendDocument`. Audio processing therefore does not require the Windows PC, local Python consumer, Cloudflare Containers, or a Workers Paid upgrade. Browser codec support and available phone memory still determine which source formats can be decoded. Audio input/output is capped at 20 MB and decoded duration at 90 seconds. The Python `[audio]` extra remains available for standalone or local Python processing, not for the Mini App path. Other file processing and optional Agent/Hub commands may still require the local Bridge. Windows Agent tokens and Hub credentials remain in the OS credential vault when those optional adapters are enabled. The Cloudflare Worker does not need inbound access to the PC. A deployed Worker and green repository CI do **not** by themselves prove live Telegram acceptance; the deployed Worker, applied D1 migration, webhook, and actual Telegram round-trip must all be checked.

Run the read-only local preflight before configuring or starting the bot:

```bash
el-ai doctor
el-ai doctor --json
# or:
python -m el_ai doctor
```

The preflight does not contact Telegram, Hub, or the public Gateway, does not write files, and never prints credentials. It checks required environment settings, local state-directory access, Hub URL policy and trusted keyring availability (only when Hub integration is enabled). It does not prove that a Telegram token is valid or that remote services are reachable. See [docs/operations/preflight.md](docs/operations/preflight.md).

## Configuration

- TELEGRAM_BOT_TOKEN: required only for `TELEGRAM_TRANSPORT=local_polling`; the Cloudflare Worker owns Telegram ingress and delivery in bridge mode.
- TELEGRAM_TRANSPORT: `local_polling` (default) or `cloudflare_bridge`. Select exactly one; bridge mode never starts the local Telegram update poller.
- TELEGRAM_BRIDGE_URL: HTTPS origin of the Cloudflare Telegram Worker, without `/telegram/webhook` or any other path.
- TELEGRAM_BRIDGE_SHARED_SECRET: bridge HMAC secret, at least 32 characters; it must match the Worker’s existing `BRIDGE_SHARED_SECRET` binding and stay only in the trusted local runtime secret environment and Cloudflare secret binding.
- TELEGRAM_BRIDGE_TIMEOUT_SECONDS: bridge HTTP timeout from 3 to 30 seconds (default 8).
- TELEGRAM_OWNER_IDS: comma-separated numeric Telegram user IDs allowed to use owner commands.
- LOCAL_AGENT_CONTROL_ENABLED: opt-in for the loopback-only Windows Agent adapter; default false.
- EL_AGENT_API_BASE_URL: HTTP loopback origin for the Windows Agent API (default `http://127.0.0.1:8765`). Remote hosts and non-loopback addresses are rejected.
- TELEGRAM_PUBLIC_ENABLED: whether public conversations are enabled (default false).
- EL_AI_ENVIRONMENT: development, test or production.
- EL_AI_STATE_DIR: local state directory containing a non-secret, stable client UUID.
- HUB_API_BASE_URL: local Hub URL (example: http://127.0.0.1:8000); remote URLs are rejected by default. A Render background worker may use a bare single-label internal `host:port` only when the private-network flag below is explicitly enabled.
- HUB_INTEGRATION_ENABLED: opt-in for paired Hub commands; defaults to false.
- HUB_ALLOW_REMOTE: defaults to false; enabling remote Hub URLs requires a separate hosting/security decision and HTTPS.
- HUB_ALLOW_RENDER_PRIVATE_NETWORK: defaults to false; when enabled, accepts only Render's bare private `host:port` binding. Public DNS names, IP literals, localhost, and arbitrary HTTP URLs remain rejected.
- Bridge mode requires a non-empty `TELEGRAM_OWNER_IDS` allowlist, a matching Worker owner ID, a valid HTTPS Worker origin, and the shared bridge secret. Owner-private audio/voice spatial processing uses the phone-side Telegram Mini App and does not require the local consumer or `[audio]` extra. Other document/photo processing continues through the local Bridge. `LOCAL_AGENT_CONTROL_ENABLED=true` independently enables only the loopback Windows Agent read-only commands; `HUB_INTEGRATION_ENABLED=true` independently enables the optional Hub adapter.
- SITE_PUBLIC_API_BASE_URL: public-only MR_SIAVASH_AI Gateway URL.
- SITE_PUBLIC_WEB_BASE_URL: base URL used to validate and render public source links.

## Zero-cost local operation

The default zero-cost topology keeps the EL_AI consumer and optional EL_AGENT/HUB services on the owner-controlled Windows PC. EL_AGENT exposes only its authenticated loopback API at `http://127.0.0.1:8765`; HUB, when enabled, remains loopback-only at `http://127.0.0.1:8000`. For Cloudflare bridge mode, the local consumer pulls signed jobs over outbound HTTPS. No public tunnel, inbound firewall rule, or local Telegram Bot API token is required.

For an Agent-only profile, set `TELEGRAM_TRANSPORT=cloudflare_bridge`, `LOCAL_AGENT_CONTROL_ENABLED=true`, the Worker origin, the matching bridge secret and owner-ID allowlist, and store the Agent API token in Windows Credential Manager using `el-ai agent-token set`. Keep `HUB_INTEGRATION_ENABLED=false` until the local Hub is intentionally paired. For a Hub profile, additionally start the Hub with `scripts/start-local.ps1`, set `HUB_API_BASE_URL=http://127.0.0.1:8000`, keep `HUB_ALLOW_REMOTE=false`, and opt in with `HUB_INTEGRATION_ENABLED=true`. No shared database or inherited permissions are introduced. See the [resilient bridge runbook](docs/operations/cloudflare-local-agent-bridge-runbook.md) for setup, startup recovery, and rollback.

When the PC is offline, local Hub execution and inference are unavailable. The edge may buffer updates within provider limits, but this is not a 24/7 availability guarantee. Do not expose the local Hub API publicly, configure a paid Render service, or enable a paid model fallback for the zero-cost profile.

## Telegram Mini App

The owner-only Persian RTL workspace is served by the existing production Worker. Configure the following Main Mini App URL in BotFather:

`https://mr-siavash-el-ir-bot.mrsiavashirbot.workers.dev/app`

It manages Native EL_AI tasks, encrypted notes and reminders; it does not display or modify HUB's canonical shared records. See [docs/telegram/MINI_APP.md](docs/telegram/MINI_APP.md) for functionality and security boundaries.

## Cloudflare-native Telegram interface and user guide

The operational Cloudflare Worker uses the native EL_AI runtime. Its private-chat dashboard is opened with `/start` or `/menu`; `/guide` and `/help` open the Persian in-chat guide. The Telegram command menu is intentionally curated to 9 public and 27 owner-only primary shortcuts. Main includes the public `/website` command, which opens the official MR_SIAVASH_AI site without creating a shared account or session; this command is present in active production Worker v63. The GitHub Actions deploy workflow still needs Cloudflare credentials for future automated releases, but that separate preflight failure did not prevent the direct Cloudflare API deployment of v63. Other implemented commands remain available through the Persian topic guide or direct invocation; hiding a command from the menu does not remove its handler. The server independently checks authorization; the command list is not an access-control boundary.

- Complete Persian command guide: [docs/telegram/USER_GUIDE_FA.md](docs/telegram/USER_GUIDE_FA.md)
- Telegram presentation and API compatibility: [docs/telegram/bot-api-10.5-rich-ux.md](docs/telegram/bot-api-10.5-rich-ux.md)
- Native Worker support matrix: [cloudflare/telegram-edge/NATIVE_RUNTIME.md](cloudflare/telegram-edge/NATIVE_RUNTIME.md)
## Owner Telegram commands

- `/pairinfo`: show the numeric Telegram ID and stable EL_AI client UUID needed to create a Hub pairing challenge.
- `/pair CODE`: exchange a five-minute, one-time Hub pairing code and store credentials in the OS credential vault.
- `/owner`: confirm that the sender is the configured owner.
- `/persona [balanced|concise|technical|reset]`: in the Cloudflare-native runtime, choose the owner's fixed response style; this does not change public-user prompts or the separate Python polling runtime.
- `/preferences`: manage the owner's local consent-based profile (language, response style, explanation level, learning mode, goals, timezone, export and deletion). Available in local polling mode; profile data is not sent to Hub or the public Gateway by this feature.
- `/session`: manage owner-private multi-session history in local Python polling mode. Explicitly enable with `/session enable`; list, create, title, switch, inspect, pause, resume, or delete local sessions. Local data is AES-256-GCM encrypted with a dedicated OS-keyring key. Upgrade existing v1 plaintext history using `/session encrypt-migrate CONFIRM`. This command does not control the separate Cloudflare-native encrypted owner context.
- `/context QUERY`: retrieve a bounded preview of owner-private HUB memory and source-backed knowledge. Requires the separately granted `context:assemble` scope; results are untrusted evidence, never tool instructions or execution authorization.
- `/me` and `/user`: show the invoking owner's own Telegram fields plus counts from the private EL_AI conversation archive; account creation date and whole-Telegram statistics are not exposed by the Bot API.
- `/menu` and `/start`: show the public Persian Telegram dashboard and persistent command keyboard for every private-chat user.
- `/me` and `/stats` are public commands but return only the invoking user's own Telegram fields and, when explicitly enabled, that user's own EL_AI conversation counts.
- `/history on|off|clear`: public users can opt in to an AES-GCM encrypted per-user archive. It is off by default; `/history off` deletes that user's archive and preference. Public archives are retained for at most 30 days.
- `/search QUERY`: available to every user, but searches only their own archive after they opt in with `/history on`; it never searches group history or another user's messages.
- `/gpinfo @GROUP`: available to any private-chat user who is an administrator in the target chat, provided the bot is also an administrator. Only aggregate counts are returned.
- `/uchk` and `/namechk`: resolve current public group/channel details; personal-account reverse lookups and historical usernames are not queried.
- `/number +E164` and `/sticker`: available to all users; phone validation is format-only, while sticker output contains bounded pack metadata.
- `/stats`: show counts and first/last timestamps for the same EL_AI archive.
- `/search QUERY`: search up to 500 recent encrypted owner-private messages stored by this bot; this is not a search across Telegram groups or other users' histories.
- `/gpinfo @GROUP`: read group/channel title, member count and administrator count only after both the bot and the owner are verified as administrators.
- `/uchk @GROUP`: resolve current public group/channel metadata only; it does not search people's username history or identify user accounts.
- `/number +E164`: validate phone-number formatting only. It never identifies the subscriber, location, owner or active status.
- `/sticker`: send a sticker to inspect its safe metadata and public pack title/count; file identifiers and creator identity are not disclosed.
- `/menu`: show the owner's persistent command keyboard. Group chats remain outside the native runtime; group statistics require explicit Telegram admin access.
- `/start` and `/menu`: open the native Telegram Widget dashboard in production private chats; Rich-message fallback and inline callback navigation remain available on unsupported clients.
- `/telegram`: see current Bot API presentation features and feature availability. The Worker enables inline queries but does not silently change privacy or group settings.
- `/export`: download a versioned JSON file containing only the invoking user's local bookmarks, habits, reminders, Pomodoro sessions, gamification and Wordle data. It is private-chat only and deliberately excludes Hub memory/tasks, chat history and external accounts.
- `/analytics`: owner-only 30-day usage summary based on daily UTC/category counters; the aggregate store contains no Telegram IDs, update IDs or message text.
- `/hub`: check the paired Hub connection.
- `/tasks [STATUS] [CURSOR]`: list this paired bot's tasks with bounded cursor-based pagination.
- `/task TYPE | DESCRIPTION`: submit a task through Hub policy and idempotency controls.
- `/taskstatus TASK_ID`, `/taskhistory TASK_ID [CURSOR]`, and `/taskresult TASK_ID`: inspect the status, paged event history, or final result of a task submitted by this paired client.
- `/taskprogress TASK_ID`: view a compact status summary and the latest safe lifecycle events; audit metadata and private payloads are not included.
- `/taskplan TYPE | STEP 1 ; STEP 2`: save a bounded owner-authored plan preview locally. Sequential shorthand remains supported; explicit 1-based dependencies use `1: Collect ; 2: Validate <- 1 ; 3: Publish <- 1,2`. Plans contain 2–8 non-empty steps, and preview creates no Hub task.
- `/intent [local|remote] GOAL`: request a typed GPI/AWI intent preview from HUB. It displays goal, intent, scope, assumptions, constraints, complexity, information gaps, clarification/research questions, acceptance criteria and proposed steps. It does not save a local plan, create tasks, execute tools or check permissions. Local inference is the default; remote inference must be selected explicitly and may incur provider charges. The paired client needs the `tasks:create` scope because HUB currently shares the planning-preview endpoint under that scope.
- `/agentplan [local|remote] TYPE | GOAL`: generate a bounded AI plan preview through Hub and save it locally; local inference is the default, remote Kimi is explicit, and no task is created or executed during preview. Validated dependency metadata is preserved when returned by the planner.
- `/taskplanrun PLAN_ID`: explicitly start a saved plan. Only root steps are initially submitted as separate policy-gated Hub tasks; dependent steps are submitted automatically only after every prerequisite reports `succeeded`. Advancement is bounded, checkpointed, and uses stable idempotency keys for ambiguous network outcomes. Failed or blocked prerequisites block descendants; unavailable status never unlocks a step.
- `/taskplans`: list the owner's saved plans and per-plan submission counts. Local plan drafts expire after seven days and are stored in a private state file; do not include credentials in step text.
- `/taskplanstatus PLAN_ID`: inspect each step, its dependencies, and persisted blocked reason without exposing task result payloads.
- `/taskplanwatch PLAN_ID`: add active submitted steps in the plan to owner-only progress notifications.
- `/taskwatch TASK_ID` notifications now include a bounded lifecycle timeline on status transitions; if event history is temporarily unavailable, the status notification still goes through.
- `/taskcancel TASK_ID`: cancel a task only while it is queued or waiting for approval.
- `/taskwatch TASK_ID`, `/taskwatches`, and `/taskunwatch TASK_ID`: persist, list, or stop owner-only task status notifications. Watches store task IDs, Telegram owner IDs, status checkpoints, and bounded retry deadlines only; transient Hub or Telegram failures use persisted exponential backoff (30 seconds to 30 minutes). Delivery remains at-least-once when Telegram reports an unknown outcome.
- `/memory QUERY`: search the owner's Hub memory.
- `/memoryentry MEMORY_ID`: inspect one active owner-owned entry before approving it.
- `/memoryapprove MEMORY_ID`: explicitly mark one reviewed entry as user-approved. This requires the separately granted `memory:write` scope and cannot edit or delete memory.
- `/memorydream`: run a bounded, read-only duplicate-memory review; every proposal requires owner review and no entry is merged or deleted.
- `/memorycheck`: run a bounded, read-only review for possible same-category polarity conflicts, expired notes, and unapproved or low-confidence entries. Results are heuristic hints, not factual verification, and no memory is changed.
- `/videoproviders`: inspect the non-secret configured video provider catalog.
- `/videoroute SECONDS ASPECT [720p|1080p] [remote-ok spend-ok USD_CAP]`: request a read-only local-first route preview. It starts no generation, submits no prompt or media, and creates no provider charge.
- `/videohistory [CURSOR]` and `/videostatus GENERATION_ID`: inspect bounded, owner-scoped video generation history and status.
- `/videocancel GENERATION_ID`: cancel only a prepared or queued generation before provider submission; active or ambiguous provider work is not reported as cancelled.
- `/videodrafts ANALYSIS_ID`: list up to five owner-scoped storyboard drafts and whether each has a saved renderer-compatible timeline.
- `/videorender DRAFT_ID`: submit a deterministic local FFmpeg render from a prepared draft. Telegram update IDs are used for idempotent retries; the Hub freezes the exact draft revision into an immutable snapshot.
- `/videorenders [CURSOR]`: list recent local renders with owner-scoped cursor pagination.
- `/videorenderstatus RENDER_ID` and `/videorendercancel RENDER_ID`: inspect or cancel the local render.
- `/videorenderdownload RENDER_ID`: explicitly send a completed private MP4 to the owner’s current private Telegram chat. The Hub verifies ownership, MP4 signature, SHA-256 and size; uploads above 48 MB remain available through the authenticated Hub dashboard.
- `/videoscenes ASSET_ID [THRESHOLD] [MAX_CHANGES]`: queue bounded local FFmpeg scene-cut detection; `/videoscenestatus JOB_ID` reads timestamp-only results and `/videoscenecancel JOB_ID` cancels an owned job. This does not perform semantic scene recognition or call a remote provider. `/videoscenehistory [CURSOR]` lists owner-scoped jobs with stable pagination, and `/videosceneexport JOB_ID` returns a small CSV of scene start times for use in an editor.
- `/queue`: inspect aggregate encrypted-queue counters; it does not claim that Windows is online.
- `/winstatus` and `/wintasks [1..15]`: read-only access to the local Windows Agent device contract and scheduled-task list. These commands require the optional local bridge and its OS-vault token.
- `/health`: inspect aggregate polling health and counters (owner-only; no message or user data is exposed).
- `/site QUERY`: query public website knowledge without sending private Hub context.

### Telegram Business Companion (owner only; Worker production deployment complete)

- `/biz`: open the Business control panel.
- `/bizpause`: immediately disable AI suggestions, the away responder and automatic read receipts without deleting connections or saved quick replies.
- `/bizstatus`: inspect the latest Business connection and permissions.
- `/bizassist on|off`: receive three Persian AI draft replies for each eligible new text message; the owner must select one before it is sent.
- `/bizquick add KEY | TEXT`, `/bizquick`, `/bizquick del KEY`: manage up to 20 encrypted response snippets. Reply to a customer message with `/bizquick KEY` to use one.
- `/bizreadmode on|off` and `/bizread`: optionally mark new messages or one replied-to message as read.
- `/bizsummarize` and `/biztranslate LANGUAGE`: summarize or translate a replied-to customer message privately for the owner.
- `/bizsticker`: resend an existing sticker from a replied-to message; it does not create new sticker files.
- `/bizafk set TEXT`, `/bizafk on|off`, `/bizbio`, `/bizname`: configure the encrypted away responder and, when live permissions permit, edit Business profile fields.

These Business commands are merged in PR #258 and included in the deployed Worker. Their use still depends on a live Telegram Business connection and the rights granted to that connection; `/bizstatus` reports the latest recorded permissions, and the real connected-account acceptance test remains pending.

Video catalog, route preview, generation history, render-draft listing, render history, render status and private render download require `video:read`. Scene analysis submission separately requires the explicitly granted `video:analyze` scope; scene-job status requires `video:read`, and cancellation requires `video:cancel`. Local deterministic FFmpeg render submission separately requires the opt-in `video:render` scope; cancellation of local renders or pending provider generations requires `video:cancel`. Render submission never calls a generative provider or sends source media to a remote service. Existing pairings do not receive new scopes automatically; the authenticated Hub owner must explicitly grant `memory:write` for approvals and update the client scope set

When TELEGRAM_PUBLIC_ENABLED=true, public users can send normal text in a private chat and receive answers from the public website Gateway. Group chats remain blocked.

Pairing is owner-initiated from the local Hub. The bot must run in a private Telegram chat. Never send the Hub owner password or access/refresh tokens to Telegram.

For the Cloudflare bridge runtime, configure the bridge variables in the trusted Windows host environment and run `python -m el_ai`. The Worker forwards only allowlisted owner commands as encrypted dispatch jobs. Python independently validates private owner identity, exact payload shape, command allowlist, and text bounds. Native `/task`, `/tasks`, and `/memory` commands stay on the existing Cloudflare assistant and are not shadowed by the Hub adapter. `/pair` is a separate one-time-code payload; `/winstatus` and `/wintasks` call only the local Agent's read-only endpoints. Background-notification commands (`/taskwatch`, `/taskunwatch`, `/taskwatches`, `/taskplanwatch`) and binary `/videorenderdownload` remain unavailable in bridge mode because periodic notification delivery and file upload are not implemented. See the [resilient bridge runbook](docs/operations/cloudflare-local-agent-bridge-runbook.md).

## Conversation sessions in local polling mode

The local Python polling runtime stores no conversation content until the configured owner sends `/session enable`. It then records only successful owner `/site` exchanges in `EL_AI_STATE_DIR/conversation-sessions.json`. Ordinary owner messages, public-user messages, attachments, and failed Gateway requests are not captured. The file remains local to EL_AI and is not sent to HUB or the public Website Gateway. It is plaintext at rest, not encrypted, with POSIX mode 0600; up to 10 sessions and 40 messages per session are retained, and inactive sessions expire after 30 days. `/session delete ALL CONFIRM` removes local state and withdraws consent, but is not a forensic secure-erase guarantee.

The Cloudflare-native Worker has a separate owner-only encrypted rolling conversation context used by its model path and governed by its own D1 retention policy. The two runtime histories are not synchronized. The local `/session` commands manage only the local Python store. See [the privacy-aware native toolkit](docs/telegram/privacy-aware-toolkit.md) and [local session contract](docs/telegram/conversation-sessions.md).

The bounded `ConversationStore.recent_context()` API provides a local context-window contract (up to eight messages / 6,000 characters) for future approved consumers. This E3 slice does not inject E2 profile settings or local session history into a model prompt. The Cloudflare-native Worker already has its separate model-history path; this local feature does not alter it.

## Safety

Public users cannot access owner commands or private state. All privileged operations must be explicitly allowlisted by capability and authorized by Hub policy. Sensitive or consequential actions require Hub approval. See the security documentation before enabling integrations.

## Structured intent preview

The owner-only `/intent [local|remote] GOAL` command exposes HUB's existing versioned `telegram_agent_plan.v1` planning contract without creating a local TaskPlan. It is an ephemeral GPI/AWI preview, not a free-form local parser or an authorization decision. The local provider is the default; remote inference is explicit. HUB's preview endpoint requires the paired client's `tasks:create` scope even though this command does not create a task. The UI displays the contract's goal, intent, scope, assumptions, constraints, dependencies, required capabilities, complexity, advisory risk, missing information, clarification and research questions, acceptance criteria, verification methods and proposed steps. It labels all plans as planning-only, keeps authorization unchecked and does not claim goal satisfaction. The current contract has no standalone deliverables field, so the command explicitly reports that gap rather than deriving deliverables from task descriptions.
