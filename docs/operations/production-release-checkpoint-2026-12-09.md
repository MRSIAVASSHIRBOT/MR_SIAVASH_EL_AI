# EL_AI Production Release Checkpoint — 2026-12-09

## Release identity

- Repository: `MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI`
- Main source commit: `23b9fb5057814f897f7da7e0402fd618ee1eb129`
- Merged PR: [#264 — Native HUB Bridge integration](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/pull/264)
- Cloudflare Worker: `mr-siavash-el-ir-bot`
- Active Worker version: **62**
- Version ID: `5b9fa7b9-8975-4607-bf42-f9b1e4d5ebdd`
- Deployment ID: `77b32ef1-a673-4055-994f-c0a0467a887e`
- Version created: 2026-12-09T18:17:36.191059Z
- Deployment created: 2026-12-09T18:18:59.544051Z
- Traffic allocation: **100%**
- Previous version retained for rollback: `5d2b9914-3197-43cc-b422-6eb204a30edb` (version 61)

## What was released

PR #264 added an owner-only Native Telegram bridge to HUB pairing and allowlisted command relay. The Worker places owner-authorized commands in the existing signed/encrypted Bridge queue. The local EL_AI consumer pulls the job over signed outbound HTTPS and uses its scoped HubClient to communicate with the loopback HUB. The Worker does not connect to HUB directly and never receives HUB access or refresh tokens.

The local consumer uses the stable UUID from its existing state directory as the paired client identity. Native D1 tasks, notes and reminders remain separate from canonical HUB state. The Worker menu and Native runtime tests were updated with this feature.

The uploaded Worker version exposes `fetch` and `scheduled` handlers and contains seven ES modules: `index.js`, `mini_app.js`, `native.js`, `speech_transcription.js`, `telegram_presentation.js`, `telegram_webapp_auth.js` and `tool_registry.js`.

## Validation evidence

### GitHub Actions

- CI run #3227: Python 3.11 and 3.12 passed.
- Telegram Edge Worker Tests run #1098: passed.
- Workflow Security Audit run #1157: passed.
- OpenSSF Scorecard run #231: passed.
- Deploy workflow run #101: its Python/Worker test jobs passed; the production job stopped at credential preflight because the repository Actions secret `CLOUDFLARE_API_TOKEN` and variable `CLOUDFLARE_ACCOUNT_ID` are not configured. No deployment was performed by that job. The same CI-verified source was then directly uploaded and promoted through the authenticated Cloudflare API.

### Cloudflare read-back

- Active deployment serves version 62 at 100%.
- Version annotation identifies the exact main commit above.
- Thirteen expected bindings and their types match the existing production inventory.
- `TELEGRAM_RUNTIME_MODE=native` and `TELEGRAM_BUSINESS_UPDATES_ENABLED=true`.
- Compatibility date remains `2026-11-30`.
- Existing Cron schedules remain `* * * * *` and `17 3 * * *`.
- Observability setting was unchanged.
- No secret values were read or changed.

### D1 preflight

- Legacy queue DB `mr-siavash-el-ir-bot-state`: `telegram_jobs` includes the required `output_delivered_at` and `output_sha256` columns.
- Native DB `mr-siavash-el-ai-native-state`: `native_owner_preferences` and all five Business tables are present.
- A Native D1 Time Travel bookmark was available.
- No D1 migration was run for this release; both D1 bindings and their schemas were left unchanged.

### HTTP smoke tests

Post-deployment public HTTP checks returned:

- `/health`: `{"status":"ok","service":"mr-siavash-el-ir-bot-edge"}`
- `/ready`: `{"status":"ready","service":"mr-siavash-el-ai-edge"}`
- `/app`: Persian RTL Main Mini App page was returned.

These checks establish Worker reachability/readiness and public page delivery, not authenticated owner CRUD or live Telegram acceptance.

## Changes intentionally not made

- No Telegram webhook URL or subscription was changed.
- No Cloudflare secret, bot token or owner identifier was read, rotated or changed.
- No D1 migration or data mutation was performed.
- No Cron schedule or observability setting was changed.
- No EL_AGENT or separate `MR_SIAVASH_EL_IR_BOT` repository was modified.

## Remaining live acceptance

The release is deployed, but EL_AI is not declared fully complete or fully production-accepted. The following still require an owner-controlled live test:

1. Run the local EL_AI consumer against the local loopback HUB.
2. Complete owner-initiated one-time pairing and verify the stable client UUID.
3. Verify scoped read/command access and negative scope-denial behavior.
4. Verify refresh, revocation, Bridge lease expiry, replay resistance and idempotency.
5. Exercise the new owner-only Telegram commands from the owner's actual private chat.
6. Verify Mini App Telegram initData authentication and task/note/reminder create/read/update/delete from the owner's device.
7. Test a real connected Telegram Business account message and confirm its current permission behavior.
8. Test Windows/Android device flows only after the HUB-owned device contract is published; PR #262 remains blocked because its direct Telegram device routes are not present in the canonical HUB contract.

**Release conclusion:** Worker v62 is deployed at 100%, API binding/configuration read-back passed, and `/health`, `/ready` and `/app` public HTTP smoke tests passed. Source-level integration and automated validation are complete for the merged PR #264 slice. Live owner pairing, Telegram account acceptance and physical-device acceptance remain open.
