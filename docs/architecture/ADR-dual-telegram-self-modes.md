# ADR: Dual Telegram Self Modes and Secure Provider Credentials

**Status:** Proposed architecture, not implemented  
**Date:** 2026-12-08  
**Scope:** MR_SIAVASH_EL_AI, with optional local MR_SIAVASH_EL_AGENT runtime

## Context

The product roadmap needs two ways to operate owner-authorized Telegram automation without coupling account control, Business permissions and AI provider credentials into one credential type.

1. Telegram Business uses the official Bot API Business connection. It is the current, limited, webhook-first implementation in the Cloudflare Native Worker.
2. A future owner-account adapter may use Telegram's client API (MTProto) from an explicitly paired, owner-controlled local device. This is a separate capability boundary; it is not a Bot API feature and does not inherit Business rights.

AI/provider API credentials (for example an owner-selected model provider) are a third concern. They must not be confused with Telegram's application API ID/hash or a personal-account login session.

## Decision

Use independent adapters behind one owner-facing command/control surface:

| Adapter | Execution boundary | Credential location | Default policy |
|---|---|---|---|
| Telegram Business | Cloudflare Native Worker and Telegram Bot API | Business connection ID and live permission checks; no user login secret | disabled until owner opt-in |
| Owner Account (future) | Local EL_AGENT runtime on the owner's device | OS credential vault; encrypted session file only as a documented fallback | no session until local owner pairing |
| AI/API Providers (future) | Explicit provider adapter selected by the owner | encrypted provider vault or host credential manager | no provider key configured by default |

Do not move a personal-account MTProto session into Cloudflare Worker variables, D1, logs, the Hub or the bot chat. The local adapter must remain bound to an owner-approved installation and Telegram user ID.

## Secure setup flow

1. The owner sends a setup command such as `/connect account` or `/providers` in the private bot chat. This command creates only a short-lived setup intent and displays an explanation of the requested permissions.
2. Secret entry happens in a trusted secure surface: preferably a Telegram Mini App/WebApp with authenticated `initData` and a one-time nonce, or a local CLI on the paired Windows device. Ordinary chat messages must never carry API keys, API hashes, login codes, passwords, recovery codes or session strings.
3. The secret is validated without echoing it, persisted only in the designated vault, and immediately discarded from request memory after use. Logs, audit records, task titles, conversation memory and telemetry store only provider/type, key fingerprint, owner scope, creation time, last-used time and status.
4. Every credential has an explicit scope, provider allowlist, optional spend cap, per-minute rate limit, expiry/rotation path and one-step revocation command.
5. `/providers`, `/connections` and `/security` expose masked metadata only. `/provider remove ID` and `/disconnect account` revoke access and delete the associated encrypted value/session through the owning vault.

## Owner-account adapter safety limits

- Owner must initiate pairing on the same local device that stores the session.
- Session encryption key is held by the OS credential manager; the session is not copied to the Cloudflare Worker or a shared database.
- Allowlisted actions only. No unrestricted shell, arbitrary code execution, stealth login, anti-detection, rate-limit evasion, mass messaging, unsolicited contact discovery or broad chat-history scraping.
- Message sending requires the owner's configured chat allowlist and explicit action policy. Bulk/automated outreach is off by default and is not included in the initial adapter.
- Every device action is owner-scoped, bounded, auditable and revocable. Local device disconnect stops new work and invalidates local tokens.

## Provider credential vault requirements

- Store ciphertext only (AES-256-GCM with authenticated metadata) or use the host OS credential manager.
- Use one independent key per environment and a documented rotation procedure. The encryption key itself must be supplied by Cloudflare/host secret storage and never stored beside ciphertext.
- Never print, echo, return or place the raw secret in callback data, logs, errors, prompts, memory or message history.
- Validate provider origin and capability before use. Reject arbitrary user-provided base URLs unless they are explicitly allowlisted and threat-reviewed.
- Track provider costs and quota when available; require owner-set spend limits before remote paid inference is enabled.
- Revoke and delete provider keys independently from Telegram Business and owner-account sessions.

## Rollout sequence

1. Complete and production-verify Telegram Business Companion, including the owner-approval flow and permission-denial matrix.
2. Add a provider registry and secret metadata model without accepting secrets yet.
3. Implement secure provider-key intake through a one-time WebApp/local setup surface and test encryption, masking, rotation, deletion and owner isolation.
4. Add one allowlisted provider adapter at a time with cost caps, failure handling and contract tests.
5. Only then prototype the local MTProto owner-account adapter in EL_AGENT, starting with read-only, owner-initiated actions and local session storage.

## Consequences

This design keeps the Cloudflare Business adapter lightweight and online while the future personal-account adapter stays local-first. Provider credentials can be added without granting the bot a personal Telegram session. The setup path requires more engineering than asking users to paste secrets into chat, but it avoids exposing long-lived account credentials in chat history, telemetry or shared cloud storage.

## Acceptance criteria

- No raw secret appears in bot message history, logs, database plaintext, task descriptions or API responses.
- Cross-owner access to credential metadata and ciphertext is denied.
- Revocation is confirmed by a read-back that shows the credential/session disabled and no new provider call is possible.
- Account adapter remains disabled when the local device is not paired or the owner has revoked access.
- The Business adapter continues to work independently when no owner-account session or provider API key exists.
