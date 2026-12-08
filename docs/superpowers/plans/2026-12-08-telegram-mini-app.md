# Telegram Mini App Implementation Plan

> **For agentic workers:** Execute this plan task-by-task and verify each task before continuing. Steps use checkbox syntax.

**Goal:** Add an owner-authenticated Telegram Main Mini App to the existing EL_AI Cloudflare Worker.

**Architecture:** Serve a Persian RTL app at `/app`; route its owner-only JSON API through the existing Worker; authenticate Telegram `initData` and use existing encrypted Native D1 records. No new infrastructure or schema.

**Tech Stack:** Cloudflare Workers, JavaScript ES modules, D1, Web Crypto, Telegram Web Apps API, Node built-in test runner.

**Spec:** `docs/superpowers/specs/2026-12-08-telegram-mini-app-design.md`

## Global Constraints

- Existing production Worker: `mr-siavash-el-ir-bot`.
- Existing Worker webhook remains `/telegram/webhook`.
- Existing configured owner is `ALLOWED_TELEGRAM_USER_ID`.
- Existing private state database is `NATIVE_DB`; encryption key is `QUEUE_ENCRYPTION_KEY`.
- No migration, new binding, new secret, bot token rotation, polling mode or webhook change.
- API request body maximum: 8 KiB.
- Telegram `initData` freshness: 15 minutes old; 60 seconds maximum future skew.

## Review Focus

- Invalid, duplicated, stale or non-owner Telegram initData must never reach D1.
- Browser-supplied user IDs and extra JSON properties must be rejected.
- Task, memory and reminder content must remain encrypted at rest.
- Reminder timestamps without a timezone or outside the allowed window must be rejected.
- Existing audio workbench, health, readiness and webhook routes must retain behavior.

---

### Task 1: Shared Telegram Web App Authentication

**Files:**
- Create: `cloudflare/telegram-edge/src/telegram_webapp_auth.js`
- Test: `cloudflare/telegram-edge/test/telegram-webapp-auth.test.mjs`
- Modify: `cloudflare/telegram-edge/src/index.js`

- [x] Move the existing Telegram HMAC verification into a shared helper.
- [x] Preserve freshness, duplicate-key, user JSON and owner checks.
- [x] Keep Audio Workbench on the shared helper.

### Task 2: Mini App Page and API

**Files:**
- Create: `cloudflare/telegram-edge/src/mini_app.js`
- Test: `cloudflare/telegram-edge/test/mini-app.test.mjs`
- Modify: `cloudflare/telegram-edge/src/index.js`

- [x] Serve the Persian RTL app at `/app`.
- [x] Implement owner-only task, memory and reminder endpoints.
- [x] Reuse D1 records and at-rest encryption without schema changes.
- [x] Add security headers and bounded request parsing.

### Task 3: Product Documentation and Verification

**Files:**
- Create: `docs/telegram/MINI_APP.md`
- Create: `docs/superpowers/specs/2026-12-08-telegram-mini-app-design.md`
- Create: `docs/superpowers/plans/2026-12-08-telegram-mini-app.md`
- Modify: `README.md`

- [x] Document launch URL, functionality, security and Native-D1/HUB boundary.
- [ ] Run Worker test suite and build validation.
- [ ] Merge only after all required checks are green.
- [ ] Verify active Cloudflare deployment and live endpoints.
- [ ] Confirm owner-device acceptance separately from server-side checks.
