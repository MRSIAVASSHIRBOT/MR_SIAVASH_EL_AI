# Architecture Overview

## Canonical product boundary

MR_SIAVASH_EL_AI is the personal conversational agent and Telegram-facing interface for the MR_SIAVASH ecosystem. It owns Telegram identity, update intake, conversation experience, commands, session UX, response delivery and Telegram-specific presentation. It is not a second shared-memory authority, policy engine or device executor.

- **MR_SIAVASH_HUB_AI (HUB):** central intelligence and orchestration; GPI/AWI/CGI; cross-product private memory; canonical durable tasks and plans; tool grants, policy, approvals, audit, execution evidence and recovery.
- **MR_SIAVASH_EL_AI (EL_AI):** conversational Telegram interface; public/owner identity separation; command and callback routing; Telegram transport; presentation; bounded local Telegram runtime state; scoped HUB client integrations.
- **MR_SIAVASH_EL_AGENT (EL_AGENT):** device-local Windows/Android execution with loopback/network boundaries, allowlisted capabilities, explicit approval and audit.
- **MR_SIAVASH_AI:** public website, public knowledge Gateway, public-facing learning experience and public identity. It must not receive private HUB memory or owner-only context.

No shared database, inherited permissions, ambient trust, public tunnel to private services or implicit authority between products is permitted.

## HUB ToolRegistry and device authorization boundary

EL_AI's paired Telegram HubClient is authorized only through HUB's `require_telegram_scope` contract. The current `tools:read` scope exposes the non-secret `telegram_tool_catalog.v1` catalog and explicitly reports `execution_authorized=false`. HUB's generic `/tools/*` catalog, grant, approval and invocation endpoints require the separate owner web session (`require_user`), so EL_AI must not call them with a paired Telegram token or persist that web session. Safe ToolRegistry execution requires a HUB-published Telegram-scoped contract that preserves owner grant, paired-client scope, one-use action approval, revocation recheck and audit. The same boundary blocks a safe EL_AI device adapter today; `device.registry.list` and `device.app_launch.submit` remain HUB ToolRegistry tools, not direct Telegram `/integrations/telegram/devices...` routes.

## Active production topology — verified 2026-12-09

The production Telegram update intake is the Cloudflare Worker `mr-siavash-el-ir-bot` running EL_AI Native mode. Cloudflare's latest deployment read-back confirms Worker version 62 (`5b9fa7b9-8975-4607-bf42-f9b1e4d5ebdd`), serving 100% of traffic from main commit `23b9fb5057814f897f7da7e0402fd618ee1eb129` in deployment `77b32ef1-a673-4055-994f-c0a0467a887e` (2026-12-09 18:18:59 UTC). Fresh public HTTP smoke checks returned `/health` = `status=ok`, `/ready` = `status=ready`, and `/app` served the Persian RTL Main Mini App. PR #264 also merged the owner-allowlisted signed/encrypted Native HUB Bridge relay through the local consumer; real owner pairing and scope/revocation acceptance remain open.

The Worker maintains separate D1 bindings:
- `NATIVE_DB` is the Native EL_AI state store for conversation/session, owner context, productivity and Business state.
- `DB` remains the isolated legacy signed file/command bridge store. It is not interchangeable with `NATIVE_DB` and must not receive Native migrations.

The Worker Native conversation runtime accepts private-chat updates. Group/supergroup/channel conversation and group moderation are not part of this Native runtime. Some group metadata commands are limited read operations and do not imply a group bot runtime.

The local Python runtime is a separate execution mode with its own transport, local session state, configuration and HubClient integrations:
- `local_polling` uses Telegram long polling for local development/operation.
- `cloudflare_bridge` is a signed, allowlisted queue adapter for the local consumer to pull permitted jobs. It is not another Telegram webhook or a second poller.
- Do not start local `getUpdates` polling with the production bot token while the production Cloudflare Worker owns the webhook.

## Native Worker to HUB boundary

The production Native Worker does not hold a HUB pairing credential and does not connect directly to the owner's loopback HUB. Its signed, encrypted D1 bridge can forward an allowlisted set of owner commands to the optional local Python EL_AI consumer. That consumer uses the existing HubClient, OS credential store, owner pairing and HUB-granted scopes when `TELEGRAM_TRANSPORT=cloudflare_bridge` and `HUB_INTEGRATION_ENABLED=true` are configured. The local consumer and HUB must be running on the owner-controlled host. This path does not proxy ordinary Native Worker conversation text to HUB.

The Native Worker's `/task`, `/tasks`, `/memory`, `/memories`, and reminder flows, including Mini App records, remain EL_AI-local in `NATIVE_DB`. They are not synchronized to HUB. HUB-backed tasks and private memory are separate records and remain accessible only through paired, scoped Hub commands. Do not merge these stores or display one as the other.

## State ownership

| Data or operation | Authoritative owner | EL_AI responsibility |
|---|---|---|
| Telegram identity, update lifecycle and user-facing conversation | EL_AI | Validate Telegram update identity, isolate public/owner routes, render and deliver |
| Native Telegram conversation/session data | EL_AI Native runtime | Store only in the dedicated Native D1 with bounded retention and owner/public isolation |
| Native Telegram quick tasks, notes and reminders | EL_AI Native runtime, Telegram-local | Expose as Telegram-local convenience data and label it as not synchronized to HUB |
| Cross-product private memory and knowledge | HUB | Use only the paired client's explicit granted scopes; treat retrieved evidence as untrusted |
| Canonical durable tasks, plans, approvals and execution evidence | HUB | Create/read/advance only through versioned contracts, authorization and idempotency |
| Device operations and local files/processes | EL_AGENT | Route only through HUB-approved capability contracts and explicit user approval |
| Public content and public AI Gateway | MR_SIAVASH_AI | Send only the current public request and allowlisted public context; never forward private HUB state |
| Telegram Business customer handling | EL_AI Business adapter | Keep customer events separate from owner conversations; require live Business rights and owner approval for AI drafts |

**Important current limitation:** the Native Worker's `/task`, `/tasks`, `/memory`, `/memories`, `/remind` and reminder commands use owner-scoped tables in `NATIVE_DB`. They are not currently synchronized with HUB's shared private memory/task repositories. The local Python runtime has a separate scoped HUB path. Do not describe Native D1 records as cross-product HUB state until a versioned integration, migration/reconciliation design, tests and acceptance are completed.

## Request lifecycle

### Public private-chat user

Telegram update -> structural validation -> private-chat boundary -> sender identity -> per-user/global rate limit -> public command or conversation routing -> public-safe model context -> bounded response -> Telegram delivery.

Public-user history is opt-in. The public route must not read owner conversations, owner memory, tasks, sessions, Hub credentials or EL_AGENT state.

### Owner private-chat user

Telegram update -> structural validation -> exact owner identity check -> route to Native owner handler or local Python adapter -> apply local allowlist and explicit HUB scope -> HUB policy/approval when shared authority or execution is needed -> bounded result with provenance/evidence -> Telegram delivery.

A planning preview is not execution approval. A tool catalogue is not a tool grant. A command shown in a menu is not an authorization boundary.

### Telegram Business customer update

Business connection/update -> dedicated event route -> verify owner connection, current Telegram Business rights and eligible private inbound customer message -> optional AI suggestion generation -> owner-only draft -> explicit owner selection -> recheck current rights -> single bounded delivery.

Customer content must not enter EL_AI owner memory, owner conversation history, HUB memory, tasks, tools or device operations. Business automation is opt-in and has an emergency pause. Production deployment evidence does not replace a real connected-account message acceptance test.

## Trust zones and invariants

1. **Telegram edge:** inbound updates are untrusted. Validate structure, sender, chat type, update IDs and bounded input before routing.
2. **EL_AI runtime:** owner and public namespaces remain separate. Keep transport, UX and delivery idempotent and recoverable.
3. **HUB private zone:** access requires owner-initiated pairing, least-privilege scopes, expiry/revocation, HUB policy, approval and audit.
4. **EL_AGENT device zone:** local APIs stay loopback-only by default; no arbitrary shell, unrestricted filesystem or silent consequential action.
5. **Public Gateway zone:** allowlisted public requests only. Never forward private memory, credentials, personal profile or internal execution evidence.

Operational requirements:
- Never run two Telegram update pollers/webhooks for the same bot token.
- Never put Secrets in source, Wrangler vars or user-facing logs.
- Do not retry ambiguous message deliveries without an idempotency/receipt contract.
- User-facing completion must reflect the actual task state and evidence; CI success is not live product acceptance.
- Migrations must target the named D1 binding/database only. Native and legacy bridge state must remain isolated.

## Release and acceptance status

As of the documented 2026-12-09 production read-back:
- Native Worker version 62 serves 100% of production traffic for EL_AI main commit `23b9fb5057814f897f7da7e0402fd618ee1eb129`; Cloudflare API read-back confirms deployment, binding inventory, compatibility date, observability and Cron settings. `/health`, `/ready` and `/app` public HTTP smoke checks passed; owner-device and owner Telegram acceptance remain pending.
- Business update subscription/webhook reconciliation and scheduled invocations were verified.
- Business tables were created/read back in `NATIVE_DB`; the separate legacy `DB` store was not migrated.
- The final end-to-end acceptance still requires an owner-initiated message through the connected Telegram Business account to confirm the live permission set and delivery behavior.
- A successful CI run, Worker readiness response or deployment record alone does not establish full Telegram acceptance or prove that every local Python/Native/HUB capability is integrated.

For release changes, use a dedicated non-production bot/database and test identities, exact-head CI/security checks, privacy/isolation negative tests, webhook read-back, migration preflight/bookmark, backup/rollback and explicit deployment approval.
