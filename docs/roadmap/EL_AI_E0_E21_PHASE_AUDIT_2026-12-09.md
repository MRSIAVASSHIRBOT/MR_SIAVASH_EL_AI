# Audit refresh

Current baseline: `7837ffda89dfd0f0d8961817cabd45129264318c` (`main`, refreshed 2026-12-12 after PR #323). Production Worker version 82 runs this exact source commit.

This source-level audit supersedes the 2026-11-29 snapshot. It separates source implementation, integration, automated tests, live acceptance and production deployment.

## Latest production release overlay — 2026-12-12

- Main `7837ffda89dfd0f0d8961817cabd45129264318c` includes PR #323: stage-safe Business AI diagnostics, embedded provider HTTP-status classification and delivery-aware recovery.
- Cloudflare Worker `mr-siavash-el-ir-bot` is active at version 82, ID `52462bc0-3099-48d5-81e3-6c6b10ec3b6a`, with 100% traffic from the exact current main commit. Deployment `4a7ea621-7d1d-4185-9c81-c3bc3b62620f` is confirmed by Cloudflare read-back.
- Production deploy run [48974755481](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/actions/runs/48974755481) passed Python 3.11/3.12 tests, Worker tests, production D1 file-bridge schema preflight and Worker upload. No D1 migration was applied.
- The Worker settings read-back confirms Business updates are enabled and observability/query-string redaction are enabled. Secret values were not read.
- The deployed source does not prove a live connected-account Business conversation, owner Telegram menu visibility, OpenMontage round-trip, HUB pairing or physical Windows/Android acceptance. Those remain owner-side gates.

## Phase ownership and taxonomy

The canonical executable EL_AI workstream in HUB's [four-product technical phase inventory](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_HUB_AI/blob/main/docs/roadmap/FOUR_PRODUCT_TECHNICAL_PHASES.md) is **E0–E14**. E15–E21 are expanded long-range crosswalk capabilities, not extra product repositories or permission to duplicate another product. Their owner and dependency must follow the [Extended Phase Crosswalk](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_HUB_AI/blob/main/docs/roadmap/EXTENDED_PHASE_CROSSWALK.md):

- **E15 Learning and Development:** MR_SIAVASSHIRBOT/MR_SIAVASH_AI owns the public Academy, learning content and browser-local learning experience. EL_AI may later consume/coordinate learning flows, but must not duplicate the Academy or claim curriculum ownership.
- **E16 Local Agent interface:** EL_AGENT owns device-local execution. EL_AI owns only an optional, explicitly scoped Telegram adapter; no new direct device API is valid unless it is published by HUB or follows a separately approved EL_AGENT contract.
- **E21 Advanced Personal Intelligence:** a future, owner-governed Digital Twin/personal graph capability. It requires a separate data model, provenance, scope, retention, export/deletion and privacy decision before implementation.

The expanded E15–E21 statuses below are retained for traceability, but they do not extend the compact EL_AI release baseline beyond E14.

| Phase | Current status | Remaining gate |
|---|---|---|
| E0 | Foundation complete | Does not imply production readiness. |
| E1 | Partial | Fixed owner persona only; no complete personality profile. |
| E2 | Partial | No canonical structured profile lifecycle. |
| E3 | Partial | Native Worker and Python sessions remain separate. |
| E4 | Partial | Intent preview exists; no complete general intent model. |
| E5 | Partial | No unified Telegram private knowledge/context interface. |
| E6 | Partial, strong | Semantic goal evaluation and shared state remain incomplete. |
| E7 | Partial | Native-to-local signed/encrypted HUB Bridge is integrated; live pairing, delegated lifecycle and recovery acceptance remain open. |
| E8 | Partial, contract-boundary verified | Paired Telegram can read the versioned catalog with `tools:read` only (`execution_authorized=false`). Generic `/tools/*` grants/approval/invoke endpoints require a HUB owner web session (`require_user`); no Telegram-scoped invocation/approval adapter is published. |
| E9 | Partial; production Worker v82 verified | Worker v82 is active at 100% from exact current main `7837ffda89dfd0f0d8961817cabd45129264318c`, including PR #323. Production D1 file-bridge schema preflight passed. A fresh v82 HTTP health/readiness probe and owner Telegram menu-button acceptance remain separate. |
| E10 | Partial | Mini App and polls exist; callback/topic UX and Business acceptance remain open. |
| E11 | Partial | Generation/rendering exists; incoming multimodal understanding is incomplete. |
| E12 | Partial | Owner-consented transcription merged; no TTS or voice conversation. |
| E13 | Partial | Curated research/public Gateway; private knowledge workflow incomplete. |
| E14 | Partial | Tasks/notes/reminders exist in distinct Native D1 and HUB stores. |
| E15 | Planned / gated | Public Academy and learning content belong to MR_SIAVASH_AI; an EL_AI learning-consumer/orchestration flow is not yet accepted. Do not duplicate the Academy. |
| E16 | Partial; device adapter source available, live bridge gated | HUB PR #734 is merged and adds owner-scoped Telegram device registry, fixed-alias app-launch and task-status routes. EL_AI PR #318 contains the corresponding Telegram client commands but remains unmerged until the current local-first HUB API is deployed and verified in the configured owner environment. EL_AGENT Windows/Android consumers are merged; pairing, grants, revocation, task reconciliation and physical-device acceptance remain. |
| E17 | Partial | Memory review exists; complete edit/export/retention lifecycle missing. |
| E18 | Partial | Explicit durable plans exist; recurring general workflows missing. |
| E19 | Partial, strong | Isolation foundation exists; unified export/deletion controls incomplete. |
| E20 | Partial, production source deployed, owner acceptance gates remain | Production Worker v82 is active at 100% from exact current main `7837ffda89dfd0f0d8961817cabd45129264318c`; the GitHub Actions production deployment and D1 schema preflight passed. Owner pairing, Telegram/Business acceptance and physical-device acceptance remain. |
| E21 | Planned / gated | No accepted Digital Twin or personal knowledge graph. Define data provenance, ownership, retention, export/deletion, consent and privacy boundaries before implementation. |

## Post-merge update — PR #283 (2026-12-10)

- PR [#283](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/pull/283) merged the public Telegram `/website` command, its localized guide/fallback entry and regression coverage. Main baseline is `cde975493cb8958a8b5e09369d9cc984eeb24460`.
- Exact-head tests before merge passed: Telegram Edge Worker tests, Python CI, Workflow Security Audit and the PR's other applicable checks. Post-merge main CI, Worker tests, Workflow Security Audit and OpenSSF Scorecard passed.
- Post-merge GitHub Actions deployment run [48403087904](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/actions/runs/48403087904) failed at credential preflight because `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` were empty; its D1 and deploy steps were skipped.
- A separate direct Cloudflare API upload and traffic deployment succeeded. Read-back on 2026-12-10 confirms Worker v63 (`4743a19b-c909-4ac9-b7e6-29a5366a430a`), deployment `94010af9-cdd3-48c1-aa31-8668e8b49d41`, serving 100% of traffic from PR #283 source commit `cde975493cb8958a8b5e09369d9cc984eeb24460`. The only later main commit is documentation. PR #283 changes no D1 schema, so no migration was required.

## Latest production refresh — PR #286 (2026-12-10)

PR #289 subsequently refreshed the release README, Worker README and this phase audit as documentation-only changes. It did not alter Worker source or D1 state. Current main is `6d143f4f7f8cd459933a18238327e698e7105`; production Worker v64 remains tied to runtime source `6bbe1a1d88daca2e48f0d42f4d967b7c4c27bcc7`.

- PR [#286](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/pull/286) merged the owner-only Telegram Mini App chat-menu button. The Worker calls `setChatMenuButton` only for the owner chat during `/start` or `/menu`; regression tests assert public chats do not receive the owner-only entry.
- Current `main` is `6d143f4f7f8cd459933a18238327e698e7105` after documentation-only PR #289; the runtime source SHA remains `6bbe1a1d88daca2e48f0d42f4d967b7c4c27bcc7`. The PR #286 post-merge CI [48446396990](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/actions/runs/48446396990), Worker tests [48446396569](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/actions/runs/48446396569), Workflow Security Audit [48446396435](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/actions/runs/48446396435), and OpenSSF Scorecard [48446396971](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/actions/runs/48446396971) passed.
- GitHub Actions deployment [48446396506](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/actions/runs/48446396506) failed at credential preflight; D1 preflight and deploy steps were skipped. Cloudflare API read-back independently confirms Worker v64 `0a770531-42ce-46ff-9a2e-bf55904d68f8`, deployment `539b74c9-9ca3-4c24-9c45-c6c8f8f0b7f6`, at 100% traffic from the exact current main SHA.
- Live `DB.telegram_jobs` contains both `output_delivered_at` and `output_sha256`. The D1 migration ledger does not list 0003 despite the columns being present; schema presence is verified, migration history is not. Do not rerun the ALTER migration blindly.
- Live `NATIVE_DB` contains the core Native state and all five Native Business tables. Required columns were checked against the repository schema contract. No secret values were read.
- The v64 upload did not run the repository's post-deploy HTTP smoke script. Current `/health`, `/ready`, owner Telegram menu-button visibility, real Business update acceptance, HUB pairing/revocation, and physical-device acceptance remain unverified.

## Evidence updates

- PR #260 merged: owner Main Mini App with Native D1 tasks, encrypted notes and reminders. This is not HUB shared state.
- PR #255 merged: owner-consented, one-use Telegram voice transcription through Workers AI Whisper with bounded input. This upgrades E12 from the old not-implemented status to partial; it does not add TTS.
- PR #254 merged: fixed allowlisted owner response styles (`balanced`, `concise`, `technical`), not a full personality engine.
- PR #252 merged: read-only HUB model catalogue, not inference health or execution.
- PR #253 merged: rollback-aware deployment workflow; GitHub Actions deployment still requires its Cloudflare credential preflight, while a separate Cloudflare API read-back now confirms Worker v62 for the merged bridge commit.
- PR #261 merged: reconciled production and architecture documentation.
- PR #265 merged as `b4b4fdbaee3a4656c35d5ea7239087fb483edf99`; post-merge Python 3.11/3.12 CI, security audit and Scorecard passed.

## Open integration PRs

### PR #264 — merged

PR [#264](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/pull/264) merged on 2026-12-09 as `23b9fb5057814f897f7da7e0402fd618ee1eb129`. It integrates owner-only Native Worker routing through the signed/encrypted Bridge to the local EL_AI consumer, including `/pairinfo` and encrypted one-time `/pair CODE`. The Worker never receives HUB credentials and does not connect directly to the loopback HUB. Exact-main Python 3.11/3.12 CI, Worker tests, Workflow Security Audit and OpenSSF Scorecard passed. Live local pairing, scopes, refresh/revocation, replay/lease/idempotency and owner Telegram acceptance remain unverified.

### PR #262

Keep Draft and do not merge as written. HUB main exposes `device.registry.list` and `device.app_launch.submit` through the authenticated ToolRegistry, not direct Telegram device endpoints. PR #262 calls `/integrations/telegram/devices...`, which is not present in HUB main or the published hybrid contract. The current `/integrations/telegram/tools` endpoint is catalog-only and returns `execution_authorized=false` under Telegram `tools:read`; generic `/tools/{tool_name}/invoke` and action-approval endpoints require a HUB owner web session (`require_user`), not the paired Telegram token. A safe EL_AI adapter therefore cannot call those generic endpoints using the current HubClient credential. A HUB-owned, versioned Telegram authorization/approval contract is required before implementation. Preserve separate Telegram paired-client scope, active owner grant, paired-device `app.launch` scope, action-bound one-use approval, revocation recheck, idempotency and audit. Do not store the owner's web session in EL_AI or bypass HUB policy.

### PR #259

Keep Draft and reconcile it against current main, ADR-0051 and the latest Native runtime. Its proposed role separation is useful, but it explicitly lacks real user/retention evidence.

## Latest main refresh — PRs #274–#276

- PR #274 merged the explicit HUB ToolRegistry / Telegram authentication boundary. The paired Telegram client can read only the metadata-only catalogue through `tools:read`; generic owner-web `/tools/*` grant, approval and invocation endpoints require the separate HUB owner web session. Do not send the paired Telegram token to those routes.
- PR #275 added a negative compatibility regression test ensuring generic owner-web ToolRegistry routes and unpublished direct Telegram device routes remain absent from the pinned Telegram manifest and unknown to HubClient route-template logging. Exact-head Python 3.11/3.12 CI and Workflow Security Audit passed; main commit `f6dd4d431b5e4ddfde1fd687d2c981e42d5aee1c` merged the test.
- PR #276 updated the Persian user guide with owner-only Native Bridge commands, one-time pairing safeguards, HUB/Native D1 separation and current read-only EL_AGENT boundaries. Exact-head Python 3.11/3.12 CI and Workflow Security Audit passed; merged main is `5807bd9328f40b753c13cc338ec9ef31a79582aa`.
- Post-merge main CI #3253, Workflow Security Audit #1173 and OpenSSF Scorecard #237 passed. These were test/documentation changes only; they did not change Worker runtime code or require another deployment.
- At the 2026-12-09 PRs #274–#276 checkpoint, Cloudflare Worker v62 remained active at 100% for runtime source commit `23b9fb5057814f897f7da7e0402fd618ee1eb129`; public `/health`, `/ready` and `/app` smoke checks were documented as passed. PR #283 later advanced the active Worker to v63. Owner pairing, owner Mini App CRUD and Business account acceptance remain open.

## E8 / E16 ToolRegistry authorization boundary

The current HUB main contract was inspected at `4d6b46c1a712ae89ddfc276de4128eb2d83110e7`:

- Paired Telegram authentication is provided by `require_telegram_scope(scope)`: a HUB-issued paired-client Bearer token plus `X-Telegram-User-Id`, followed by client identity and explicit Telegram scope checks.
- `GET /integrations/telegram/tools` is protected by `tools:read` and returns the versioned `telegram_tool_catalog.v1` metadata contract. It deliberately omits input/output schemas and returns `execution_authorized=false`; catalog visibility is not execution permission.
- The generic `GET /tools`, `GET /tools/grants`, grant/revoke, action-approval and `POST /tools/{tool_name}/invoke` routes use `CurrentUser = Depends(require_user)`, backed by the HUB owner's local web-session AuthService. They are not Telegram-pairing endpoints.
- EL_AI's current HubClient stores only the paired Telegram client's scoped credentials. It must not impersonate the owner's web session or store that session in the bot. Calling generic `/tools/*` with a paired Telegram token would cross the authentication boundary and should be rejected.
- Consequently E8 remains partial until HUB publishes a versioned Telegram-scoped authorization/approval/invocation contract that binds paired-client scope, owner permission grants, exact action payload approval, grant revocation rechecks, replay/idempotency and audit. EL_AI-only changes cannot safely manufacture this missing HUB authorization surface.

For E16, HUB's existing `device.registry.list` and `device.app_launch.submit` tools require the separate owner grants `device.registry.read` and `device.app_launch`; launch also requires the paired device's `app.launch` scope and a one-use action-bound approval. EL_AI must use the future Telegram-scoped adapter for those exact ToolRegistry tools, not introduce direct `/integrations/telegram/devices...` routes or arbitrary shell/device control.

## Important discrepancies and limits

- `src/el_ai/capabilities.py` has 61 catalogue rows including two aliases; hard-coded counts are 2 configured, 12 implemented, 13 partial and 34 planned. These labels are not runtime evidence.
- Latest Cloudflare API read-back on 2026-12-10 confirms Worker v64 (`0a770531-42ce-46ff-9a2e-bf55904d68f8`), deployment `539b74c9-9ca3-4c24-9c45-c6c8f8f0b7f6`, serving 100% of traffic from runtime source commit `6bbe1a1d88daca2e48f0d42f4d967b7c4c27bcc7` (current main is the documentation-only descendant `6d143f4f7f8cd459933a18238327e698e7105ad5`). The expected 13 binding names/types, compatibility date and observability settings were preserved. D1 read-back confirms Bridge output columns and Native core/productivity/Business tables; secret values were not read.
- The 2026-12-08 production documentation says the connected Business webhook and D1 schema were read back, but still requires an owner-initiated test message through the connected Business account.
- GitHub Actions post-merge deploy run #101 (PR #264) failed at its explicit credential preflight because the Cloudflare Actions secret and variable were empty; D1 and deployment steps were skipped. A separate direct Cloudflare API deployment later published PR #264's bridge source as v62, then PR #283's `/website` source as v63. Configure repository Actions credentials for future automated releases; never put credentials in source or chat.
- GitHub branch metadata reports `main` as unprotected (`protected=false`) on 2026-12-09. No repository protection settings were changed; require current-head CI and appropriate review rules before treating `main` as guarded.
- No local Windows/Android runtime, owner Telegram account or live HUB instance was exercised in this audit. Cloudflare production Worker v64 and D1 schema were read back without reading secret values. Public HTTP `/health` and `/ready` were not independently re-probed after v64; previous smoke evidence applies to an earlier release. Owner `/website` invocation, private menu-button visibility, Business message, HUB pairing and device acceptance remain unverified.

## Completion standard

Track these separately for every phase: (1) source implemented, (2) versioned integration works, (3) automated tests exercise real contracts rather than assumed mocks, (4) live owner acceptance recorded, and (5) exact production version/bindings/schema/health read back. No phase is fully production-accepted by this audit.

## Security boundaries

No Telegram login codes, passwords, 2FA codes, session strings, provider secrets or access/refresh tokens in chat. No arbitrary shell, arbitrary scripts, unrestricted remote device control or silent consequential action. No public Gateway access to private HUB context. No shared database between EL_AI, HUB, EL_AGENT and website. Native D1 data remains Telegram-local unless an explicit versioned synchronization contract is accepted. `MR_SIAVASH_EL_IR_BOT` remains outside this active scope.

**Decision: EL_AI is materially advanced but remains in active development; it is not complete or fully production-accepted.**


## Bridge lifecycle regression coverage — PR #280

PR [#280](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/pull/280) merged as `8128572767639c74a0711ab8bee3704aef2b57d1`. It adds two Worker fetch-path End-to-End regression tests:

- An expired lease cannot complete or deliver a reply; the retry receives a fresh lease token, and only that token can complete the job.
- A job is quarantined after the configured five lease attempts; a sixth lease is not issued.

Exact-head Worker tests, Python 3.11/3.12 CI, and Workflow Security Audit passed. These tests use the in-memory D1 adapter and do not prove live Cloudflare D1 concurrency, local HUB pairing, or Telegram owner acceptance. At that PR #280 checkpoint, the production Worker source did not change and version 62 remained active at 100% traffic from runtime commit `23b9fb5057814f897f7da7e0402fd618ee1eb129`; PR #283 later deployed v63.


## Remaining owner/environment gates — refreshed 2026-12-10

- Configure the repository Actions secret `CLOUDFLARE_API_TOKEN` and variable `CLOUDFLARE_ACCOUNT_ID` through GitHub's secret-management UI. Values were not read or changed. This is required for future automatic deployments; current Worker v64 was published separately and read back at 100%.
- The active production Worker is v64 / runtime source commit `6bbe1a1d88daca2e48f0d42f4d967b7c4c27bcc7` (current main `6d143f4f7f8cd459933a18238327e698e7105ad5` is documentation-only); `/website` and owner-only menu-button code are deployed, but actual owner Telegram invocation/acceptance has not been independently exercised.
- Live local HUB pairing, actual Telegram owner acceptance, Business account message acceptance and physical Windows/Android acceptance remain separate gates.
- PR #262 remains Draft because it requests direct HUB device routes not published on HUB main; PR #277 remains Draft until HUB publishes/tests the owner-scoped OpenMontage export contract and manifest entry.

## Remaining integration dependencies

- PR [#277](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/pull/277) proposes `/openmontage`, but its HUB endpoint `GET /integrations/telegram/video/content-drafts/{draft_id}/openmontage-export` is absent from HUB main and the published hybrid manifest. Keep Draft until HUB publishes and tests the owner-scoped `video:read` export contract, archive bounds/integrity rules, and manifest entry. Do not treat MockTransport as cross-repository proof.
- PR #174 was closed as incompatible with the merged Native Worker → signed/encrypted Bridge → local EL_AI consumer architecture: its production guard would disable the `cloudflare_bridge` local consumer. No source from that PR was merged.
- PR #279 was superseded by PR #280 because its branch was behind current main; the rebuilt current-main test PR is the only accepted test change.


## Post-merge verification and deployment boundary — PR #281

- PR #281 merged as `80b376cc8931c0f67e9402b775698e8eb3987c59`; main CI Python 3.11/3.12 and Workflow Security Audit passed. OpenSSF Scorecard run #240 was still running at the last read.
- Post-merge deployment workflow run #104 completed its test/bundle jobs successfully, but the `Deploy production Worker` job failed at `Verify deployment credentials are configured`. The subsequent D1 preflight and Worker deploy steps were skipped. The repository Actions Cloudflare token/Account ID configuration is still missing; no secret values were read.
- At the PR #281 checkpoint, this main delta contained only test/documentation changes, so no new Worker bundle was required. The then-current Cloudflare API GET read-back confirmed Worker v62 (`5b9fa7b9-8975-4607-bf42-f9b1e4d5ebdd`) served 100% traffic in deployment `77b32ef1-a673-4055-994f-c0a0467a887e`, sourced from runtime commit `23b9fb5057814f897f7da7e0402fd618ee1eb129`. PR #283 later advanced production to v63. Bindings and secret names/types remained intact; secret values were not accessed.
- Do not claim run #104 deployed the Worker. A future code-changing release requires fixing the repository deployment credential preflight through the approved secret-management UI, then re-running the rollback-safe deployment workflow and reading back the exact new version.
