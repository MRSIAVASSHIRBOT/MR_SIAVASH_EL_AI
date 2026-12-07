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

## Current deployment topology (2026-11-30)

The Cloudflare Worker mr-siavash-el-ir-bot is deployed in native webhook mode with 100% of traffic on Worker version 39. The local Python consumer and Windows Agent integration are additive paths; neither is required for the native Cloudflare assistant to start or answer its existing commands. EL_AI main includes the owner-scoped encrypted queue adapter and read-only local Agent commands. The last post-deploy check recorded successful Telegram webhook POSTs (HTTP 200, outcome ok) with no error-level events. A live Windows pull/complete round-trip and live HUB pairing are still pending the owner’s local setup and acceptance steps in [the resilient bridge runbook](docs/operations/cloudflare-local-agent-bridge-runbook.md).

## Current implementation status

Latest coordinated GitHub source and CI evidence: [portfolio checkpoint — 2026-11-26](docs/operations/portfolio-checkpoint-2026-11-26.md). This dated checkpoint supersedes older source/CI values below; historical Cloudflare, Telegram, Hub-staging and physical-device notes are not fresh live acceptance evidence.

The Telegram application foundation, owner/public separation, scoped HUB client, stable local client identity, OS-backed Keyring storage and public MR_SIAVASH_AI assistant client are implemented on `main`. Public conversations and HUB access remain opt-in. **Live Telegram acceptance is not complete:** the local Python polling runtime remains unconfigured, no current test-bot end-to-end result is claimed, and no current production bot activation is claimed. Historical notes about a separate Cloudflare edge Worker/Bridge are retained only for traceability and are not a dependency of the four-product target architecture.

MR_SIAVASH_AI Cloudflare Gateway deployment details below are historical observations, not fresh live inventory. The 2026-11-22 edge-Worker read-only checkpoint is historical evidence only. Current portfolio execution places Telegram transport and bot lifecycle inside EL_AI; do not treat that historical edge service as an active dependency or release target. The last recorded Production deployment was Worker version `62e8a337-d804-4748-8bb2-d5e0180ee2f8` (version 14), annotated with MR_SIAVASH_AI source commit `1616545a2e204cb378e2c824299412ca20ef598b` and recorded on 2026-11-11. Historical notes describe the production D1 binding as `mr-siavash-ai-prod`, Workers AI configuration, query-string redaction, and a daily `0 3 * * *` UTC cleanup schedule; none of those live settings were re-read in this source refresh. Historical cleanup telemetry recorded `support_retention_cleanup_completed` events on 2026-11-12 and 2026-11-13, including aggregate deletion counts, but those events are not proof of current retention state.

As rechecked on 2026-11-22, Website `main` is `fe48ad35320b5f595c2b14ec0f199967449aa87d`. Website PR [#249](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_AI/pull/249) merged a read-only Cloudflare Production/Preview source and privacy audit as this commit. The exact-main Quality/GitHub Pages workflow [44950311746](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_AI/actions/runs/44950311746) completed successfully, including the static Pages deployment. Gateway CI [44950311810](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_AI/actions/runs/44950311810), Workflow Security Audit [44950311790](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_AI/actions/runs/44950311790), OpenSSF Scorecard [44950311821](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_AI/actions/runs/44950311821), Production Gateway runtime smoke [44950311773](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_AI/actions/runs/44950311773), and Preview Gateway runtime smoke [44950311840](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_AI/actions/runs/44950311840) also completed successfully on the same source SHA. GitHub compare reports the current source is **106 commits ahead and 0 behind** the last recorded Production Worker source annotation `1616545a2e204cb378e2c824299412ca20ef598b`; this is source drift, not a deployment claim.

The MR_SIAVASH_AI Production and Preview Gateway versions, D1 state, bindings, routes, secrets, schedules, and traffic weights were not re-read in this verification and remain unverified live facts. Separately, the Telegram edge Worker was inspected read-only: its deployment, secret-binding names, and health/readiness responses are recorded in docs/architecture/cloudflare-telegram-edge-bridge.md. No Telegram webhook registration, Telegram API token validation, D1 schema/data query, bridge pull/complete round-trip, or user-message delivery was performed.

See docs/architecture/overview.md, docs/security/threat-model.md, and docs/roadmap/implementation-plan.md.

Telegram transport operations and Cloudflare/Windows Agent bridge recovery are documented in [the resilient bridge runbook](docs/operations/cloudflare-local-agent-bridge-runbook.md). Historical Cloudflare bridge observations remain in [the architecture note](docs/architecture/cloudflare-telegram-edge-bridge.md).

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

## Cloudflare-native Telegram interface and user guide

The operational Cloudflare Worker uses the native EL_AI runtime. Its private-chat dashboard is opened with `/start` or `/menu`; `/guide` and `/help` open the Persian in-chat guide. The Telegram command menu is registered with separate scopes: public commands for all private chats and the expanded owner catalogue only for the configured owner's private chat. The server independently checks authorization; the command list is not an access-control boundary.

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
