# Cloudflare-native EL_AI Runtime Implementation Plan

Date: 2026-11-30
Branch: feat/cloudflare-native-runtime-20261130
Base: 3fcc93cc893168636769e6890c3813df0fabf7d8

## Task 1 — Define and test native message boundaries

- Add Node tests for private-chat owner authorization, bounded text parsing, command parsing, and non-owner/group rejection.
- Verify tests fail because the native runtime module does not yet exist.
- Implement the pure parsing and authorization helpers in a separate native runtime module.

## Task 2 — Add encrypted conversation persistence

- Add additive D1 migration 0003 for native conversation records and rate-limit counters.
- Add AES-GCM encrypt/decrypt helpers using the existing queue key binding.
- Add tests for round-trip encryption, tampered ciphertext rejection, message bounds, and scoped clear/retention.

## Task 3 — Add AI conversation handler

- Add a bounded Workers AI chat call using env.AI.run().
- Load only a small recent message window, enforce prompt/output limits, and persist user/assistant turns encrypted.
- Add tests for missing AI binding, provider failures, empty/malformed responses, and successful bounded response delivery.

## Task 4 — Wire native mode without removing bridge compatibility

- Add TELEGRAM_RUNTIME_MODE selection to webhook processing.
- Preserve legacy bridge dispatch as the default until explicit release configuration.
- Require AI and encryption bindings when native mode is selected.
- Keep bridge endpoints and scheduled cleanup available for rollback.

## Task 5 — Add development configuration and operations documentation

- Add an isolated local Wrangler configuration example with AI and D1 bindings.
- Document migration order, required existing secret bindings, runtime mode switch, test commands, rollback, and the fact that native mode is not accepted until Telegram end-to-end testing succeeds.

## Task 6 — Verify

- Run node --test in cloudflare/telegram-edge.
- Run the repository CI and Workflow Security Audit on the exact branch head.
- Review changed files for accidental secret exposure, raw prompt logging, unbounded payloads, and unauthorized access.
- Do not deploy or register a webhook until all checks pass and the production D1 schema has been re-read.

## Review focus

- Duplicate Telegram updates must not create duplicate conversation turns.
- Non-owner and group updates must not invoke Workers AI or write D1 records.
- Encryption must fail closed if the key is absent or malformed.
- AI failures must return a safe message and must not persist a fabricated assistant response.
- Existing bridge paths and the default runtime mode must remain unchanged.
