# Production release checkpoint — website and Telegram Mini App

Date: 2026-12-10

## Source changes

- EL_AI PR [#286](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/pull/286) merged as `6bbe1a1d88daca2e48f0d42f4d967b7c4c27bcc7`.
- Website PR [#366](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_AI/pull/366) merged as `a1bb9efb56f73830f19687a75e7f01fd86796d14`.
- The website Contact page now links to the EL_AI bot using `https://t.me/MR_SIAVASH_EL_AI?start=website` and explains the owner flow.
- The Worker configures a per-owner private-chat Telegram Web App menu button on `/start` and `/menu`. It does not configure a global menu button or expose the personal workspace to public chats.

## CI and publication

EL_AI exact-head and post-merge checks passed:

- Python 3.11/3.12 CI: [48446396990](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/actions/runs/48446396990)
- Telegram Edge Worker tests: [48446396569](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/actions/runs/48446396569)
- Workflow Security Audit: [48446396435](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/actions/runs/48446396435)
- OpenSSF Scorecard: [48446396971](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/actions/runs/48446396971)

The GitHub Actions production deploy run [48446396506](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/actions/runs/48446396506) stopped at the existing Cloudflare credential preflight. Its D1 and deployment steps were skipped. The Worker was then uploaded and promoted directly through the authenticated Cloudflare API using the exact CI-verified main source.

Website post-merge Gateway CI, Workflow Security Audit, OpenSSF Scorecard, Preview/Production Gateway smoke checks and site quality/Pages deployment all passed:

- Gateway CI: [48446431777](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_AI/actions/runs/48446431777)
- Workflow Security Audit: [48446431764](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_AI/actions/runs/48446431764)
- OpenSSF Scorecard: [48446431845](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_AI/actions/runs/48446431845)
- Site quality and GitHub Pages: [48446431859](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_AI/actions/runs/48446431859)
- Production and Preview Gateway smoke: [48446431757](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_AI/actions/runs/48446431757), [48446431722](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_AI/actions/runs/48446431722)

## Cloudflare production read-back

- Worker: `mr-siavash-el-ir-bot`
- Active version: `0a770531-42ce-46ff-9a2e-bf55904d68f8` (version 64)
- Deployment: `539b74c9-9ca3-4c24-9c45-c6c8f8f0b7f6`
- Traffic: 100%
- Source commit: `6bbe1a1d88daca2e48f0d42f4d967b7c4c27bcc7`
- Modules uploaded: seven first-party ES modules from `cloudflare/telegram-edge/src/`.

The 13 expected binding names/types were verified. Both existing D1 bindings still point to their prior databases. Compatibility date, Observability settings and Cron schedules were preserved. Read-only D1 schema checks passed. No D1 writes/migrations, webhook changes, or secret changes were performed.

Post-deployment public HTTP checks:

- `/health`: `status=ok`
- `/ready`: `status=ready`
- `/app`: Persian RTL Main Mini App served successfully.

The live website Contact page was fetched after publication and showed the updated bot deep link and owner instructions.

## Remaining owner acceptance

This release is source-integrated, CI-verified, deployed and publicly smoke-tested. It is **not yet owner-device accepted**. The owner must:

1. Open the private EL_AI bot chat and send `/start` or `/menu`.
2. Confirm the **فضای شخصی** menu button appears.
3. Open it inside Telegram and confirm the signed owner session is accepted.
4. Verify a basic task, note and reminder create/read/update flow.

No successful owner-device test is claimed until that interaction is actually performed.
