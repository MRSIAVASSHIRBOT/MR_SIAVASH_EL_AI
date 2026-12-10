# Telegram Mini App

## Purpose

The Main Mini App is the personal workspace opened from the bot profile's **Open App** button. It is the web interface for owner-scoped EL_AI productivity records; ordinary assistant conversation remains in Telegram chat.

## Production URL

`https://mr-siavash-el-ir-bot.mrsiavashirbot.workers.dev/app`

This route is served by the existing `mr-siavash-el-ir-bot` Worker. It does not create a second Telegram update consumer, change the webhook, add a Worker binding, or require a D1 migration.

## Production release status

Cloudflare's deployment API read-back on 2026-12-10 confirms Worker version `64` (`0a770531-42ce-46ff-9a2e-bf55904d68f8`) is serving 100% of traffic in deployment `539b74c9-9ca3-4c24-9c45-c6c8f8f0b7f6`, sourced from main commit `6bbe1a1d88daca2e48f0d42f4d967b7c4c27bcc7`. The release adds the owner-only private-chat menu button through Telegram's `setChatMenuButton` API on `/start` and `/menu`. Post-deploy public HTTP smoke checks returned `/health` = `status=ok`, `/ready` = `status=ready`, and `/app` served the Persian RTL Mini App. The menu-button API call is performed on the owner's next `/start` or `/menu`; actual owner-device menu visibility, signed Telegram `initData`, and task/note/reminder CRUD acceptance remain outstanding.

## Initial capabilities

- Read the owner's open Native EL_AI tasks; create and complete a task.
- Read, create, and delete encrypted Native EL_AI notes.
- Read, create, and cancel pending Native EL_AI reminders.
- Show a compact personal dashboard in Persian RTL, with mobile and Telegram theme support.

The app reads and writes the existing `NATIVE_DB` tables. Task titles, note contents, and reminder text are encrypted with the existing `QUEUE_ENCRYPTION_KEY` before insertion and decrypted only after server-side Telegram validation.

## Authentication and privacy

- The browser sends Telegram's raw `initData` in the `X-Telegram-Init-Data` request header.
- The Worker checks Telegram's HMAC signature, rejects duplicate keys, and enforces the existing 15-minute authentication window.
- The configured bot owner ID is checked server-side. The client cannot choose an owner ID or scope.
- API responses use `no-store`; no credential is placed in a URL or browser storage.
- The HTML has a restrictive Content Security Policy, Telegram-only frame ancestors, and no third-party API calls.
- User input is rendered as text, not HTML.

Native EL_AI task, note and reminder data is local to this Telegram runtime. It is not HUB's canonical cross-product task or private-memory state.

## API

- `GET /mini-app/api/dashboard`
- `POST /mini-app/api/tasks`, `PATCH /mini-app/api/tasks/:id`
- `POST /mini-app/api/memories`, `DELETE /mini-app/api/memories/:id`
- `POST /mini-app/api/reminders`, `PATCH /mini-app/api/reminders/:id`

All API routes require a fresh, valid owner `initData` header. JSON bodies are size-limited and use strict allowlisted properties.

## BotFather setup

The Worker also configures a **per-owner private-chat menu button** when the owner sends `/start` or `/menu`. It uses Telegram's `setChatMenuButton` API with the existing Worker token and points only the owner's chat to the URL below. Public chats do not receive this owner-only entry. This avoids requiring a global BotFather menu-button setting for the owner workflow.

For an optional profile-level Main Mini App deep link, BotFather can additionally be configured with this URL:

`https://mr-siavash-el-ir-bot.mrsiavashirbot.workers.dev/app`

The app route is independent from `/telegram/webhook`. The latter remains the Telegram update ingress and must not be used as the Mini App URL.
