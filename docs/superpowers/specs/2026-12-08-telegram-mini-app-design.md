# Telegram Mini App Design

**Status:** Implemented on the existing EL_AI Worker branch; production acceptance requires deployment and owner-device testing.

## Intent

Give the Telegram bot a useful web workspace launched from its profile's **Open App** button. The first release is intentionally owner-only and covers existing personal productivity records rather than pretending to be a full replacement for the conversational bot.

## Goals

- Provide a Persian, RTL, mobile-first Main Mini App.
- Reuse the production Worker, its existing Telegram bot token, Native D1 and encryption key.
- Authenticate each API call with Telegram-signed `initData`; authorize only the configured owner.
- Read/write existing task, memory and reminder records.
- Preserve the webhook, current bot update flow, database schema, secrets, and Worker bindings.

## Non-goals

- Public multi-user accounts or registration.
- HUB shared memory/task synchronization.
- Business account automation or device control.
- Moving, migrating, deleting, or re-encrypting existing records.
- A second Worker, Telegram poller, database, or external frontend service.

## Approaches considered

1. **Separate static Pages or another Worker:** clean deployment boundary, but would need secure server-to-server authentication and a new production service/binding. More moving parts for a first owner-only interface.
2. **Standalone second Worker on the existing workers.dev subdomain:** would need a distinct service name and bot-token/verification secret transfer, and still needs a data bridge to Native D1.
3. **Serve `/app` and `/mini-app/api/*` from the existing bot Worker:** reuses the already-configured domain, Telegram token, owner identity, D1 and encryption key; no new infrastructure or webhook changes. Selected.

## Architecture

- Existing `index.js` dispatches GET `/app` to static HTML and `/mini-app/api/*` to a new route module.
- A shared Telegram Web App authentication module retains the current HMAC algorithm and 15-minute freshness window used by the Audio Workbench.
- The Mini App API checks the configured owner on every request and uses only the existing `NATIVE_DB` tables.
- Existing native encryption helpers wrap task titles, note contents and reminder text at rest.
- No migrations, Worker bindings, secrets, custom domains or routes are added.

## Security constraints

- No trust in user IDs supplied by the browser.
- No storage of `initData` in URL, cookies or browser persistence.
- Bounded JSON request bodies, strict fields, bounded text, explicit timestamp validation.
- Strict CSP, no external scripts except Telegram's official WebApp client, no untrusted HTML rendering.
- Keep the existing Telegram webhook and audio workbench behavior unchanged.

## Success criteria

- Existing Worker tests and new auth/API tests pass.
- Existing production Worker deployment checks pass after merge.
- Live `/app` returns the Mini App HTML, `/health` and `/ready` stay healthy.
- On the owner's Telegram client, Open App loads the workspace and CRUD operations succeed.
