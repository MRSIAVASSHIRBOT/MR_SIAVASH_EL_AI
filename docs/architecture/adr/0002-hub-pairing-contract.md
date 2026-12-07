# ADR-0002: Owner-initiated Hub pairing

- **Status:** Accepted; Hub API and owner controls are on main; EL_AI client and native Worker bridge are on main; live pairing remains unverified
- **Date:** 2026-11-09

## Decision

EL_AI must not store the Hub owner password or reuse an unrestricted owner session. The Hub issues a short-lived, revocable credential bound to this bot instance, Telegram numeric ID and explicit capabilities.

Required properties:
- owner-initiated pairing with a clear consent summary;
- one-time challenge with five-minute expiry and replay prevention;
- credential scope limited to named read/task/video capabilities, with pending-only video cancellation separately scoped;
- Hub-side ownership and authorization on every request;
- 15-minute access token and 30-day revocable refresh token;
- owner-controlled client listing and revocation;
- idempotency keys for side-effecting task requests;
- bounded request/response sizes, rate, execution time and provider budget;
- audit events that exclude tokens, passwords, private prompts and unnecessary content;
- human approval for external publishing, destructive, financial or consequential actions.

## Implementation status

The Hub pairing API, database migration, owner-facing challenge/list/revoke controls, scoped authentication, task and memory routes, idempotent task submission, revocation, token-hash storage and regression tests are merged on Hub `main`. Hub PR [#336](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_HUB_AI/pull/336) was merged on 2026-11-09. The later Hub refresh-token hardening is also on `main`: rotated refresh tokens are single-use and reuse is rejected.

EL_AI's scoped Hub client, stable installation identity, OS-backed Keyring credential store, explicit integration opt-in and owner pairing commands are merged on EL_AI `main`. EL_AI PR [#3](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/pull/3) introduced the client; PR [#14](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI/pull/14) added safe persistence of rotated refresh credentials.

Pairing remains opt-in. The Telegram Cloudflare Worker is deployed in native mode; selected owner Hub commands are delegated through its encrypted queue and signed local bridge. The native Worker does not hold Hub credentials. The local EL_AI companion uses the scoped HubClient and trusted OS credential store. Hub-backed commands are exposed explicitly as `/hubtask`, `/hubtasks`, `/hubmemory`, `/hubcontext`, and `/hubtodo`; the unprefixed `/task`, `/tasks`, and `/memory` commands remain native-local features. Live end-to-end Hub pairing is still unverified. Live use requires a running local Hub, the local EL_AI bridge consumer, explicit integration opt-in, and owner-initiated pairing. No paid remote Hub service or public tunnel is authorized or required.

Video-generation provider metadata, owner-scoped history and status use `video:read`; `video:cancel` is separate and cannot cancel active or ambiguous provider work. No provider submission or remote generation command is exposed by this bot integration.

## Rejected shortcuts

- storing the Hub owner password in EL_AI;
- putting a general Hub owner session token in Telegram bot configuration;
- exposing the local Hub port through a public tunnel;
- trusting Telegram username or a client-supplied role as owner proof;
- bypassing Hub policy or approval checks.
