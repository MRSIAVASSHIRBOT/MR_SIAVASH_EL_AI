# EL_AI HUB ToolRegistry integration boundary — E8 / E16

## Evidence snapshot

HUB main inspected: `4d6b46c1a712ae89ddfc276de4128eb2d83110e7` on 2026-12-09.

Relevant source contracts:
- `backend/mrhub/api/telegram_auth.py`: paired Telegram Bearer + `X-Telegram-User-Id` validation and per-client scope enforcement via `require_telegram_scope`.
- `backend/mrhub/api/routes/telegram_integration.py`: `GET /integrations/telegram/tools` protected by `tools:read`; returns `telegram_tool_catalog.v1`, no input/output schemas, `execution_authorized=false`.
- `backend/mrhub/api/dependencies.py`: `require_user` authenticates a HUB owner web session through AuthService.
- `backend/mrhub/api/routes/tools.py`: generic tool catalog, grants, revocation, action approvals and `/{tool_name}/invoke` all use `CurrentUser = Depends(require_user)`.

## Why EL_AI cannot invoke the generic API today

EL_AI's HubClient holds a paired Telegram client credential and Telegram numeric ID, not the owner's HUB browser session. The paired credential is accepted by routes using `require_telegram_scope`; it is not the same authentication principal accepted by generic `/tools/*` routes using `require_user`. The catalog endpoint intentionally grants no invocation authority. Sending a paired token to the generic route is therefore not a valid or authorized path. Storing or copying the owner's web-session credential into the bot would widen the trust boundary and is not an acceptable workaround.

## Required HUB contract before E8 can be completed

HUB needs to publish a versioned Telegram-scoped operation contract (endpoint names are a HUB architecture decision) that:

1. Authenticates the paired Telegram client and checks a dedicated Telegram scope separately from the owner permission grant.
2. Returns only allowlisted tools and bounded schemas safe for the Telegram interface; no arbitrary ToolRegistry exposure.
3. Requires the owner permission grant to be active for the exact tool/action and rechecks it immediately before execution.
4. Creates action-bound, short-lived, single-use approvals tied to the exact normalized payload and current tool-definition fingerprint.
5. Makes the owner decision explicit and attributable; a chat callback must be bound to the paired owner/client and must not silently approve consequential actions.
6. Revalidates grants, pairing, tool definition and device scope at consume/invoke time; honors revocation and expiry.
7. Defines idempotency/replay behavior, safe retries for retry-safe tools, reconciliation for ambiguous external side effects, bounded outputs and sanitized audit events.
8. Keeps credentials and private Hub context out of the Worker, Telegram callback payloads, D1 queue and logs.

EL_AI can then implement only the versioned adapter, with exact contract fixtures, negative scope/grant tests, approval replay tests and live owner acceptance. Until then E8 remains partial.

## E16 device-interface constraint

The current HUB main exposes `device.registry.list` and `device.app_launch.submit` through its ToolRegistry. Device registry listing requires owner grant `device.registry.read`. App launch requires owner grant `device.app_launch`, the paired device's `app.launch` scope, and an action-bound one-use approval. The existing HUB tests exercise grant denial, grant revocation before atomic enqueue, paired-device scope denial, approval, and idempotent replay.

EL_AI PR #262 currently calls direct `/integrations/telegram/devices...` endpoints not present in the HUB route contract. Mock/FakeHub tests do not make those routes real. Do not merge that PR or add an unrestricted device endpoint. Once HUB supplies the scoped Telegram ToolRegistry contract above, EL_AI can adapt only the two registered tools and preserve the separate EL_AGENT device boundary.

## Current EL_AI status

- E8: partial. Read-only catalog exists; general ToolRegistry invocation through paired Telegram authentication is not yet a published HUB capability.
- E16: not implemented in EL_AI main. PR #262 remains Draft and must be redesigned against the real contract.
- No HUB code, owner sessions, grants, device scopes or production resources were changed by this assessment.
