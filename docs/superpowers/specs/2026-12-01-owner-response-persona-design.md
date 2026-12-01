# Owner Response Persona — Design

**Status:** Implementation slice for phase E1 (Identity & Personality).
**Scope:** Cloudflare-native Telegram runtime only. This design does not change the Python polling runtime or the public AI experience.

## Goal

Let the configured owner choose a small, explicit response style for the private assistant conversation. The selected style must persist across Worker restarts and must never affect public users.

## User experience

- `/persona` displays the current owner style and the available choices.
- `/persona balanced` selects the default balanced style.
- `/persona concise` prefers short, direct answers while retaining important context.
- `/persona technical` requests precise technical explanations with brief definitions and actionable structure.
- `/persona reset` restores `balanced`.

Unknown values, extra arguments, and malformed commands return usage guidance without writing state.

## Architecture

- Keep the existing owner identity check as the authorization boundary. `/persona` is processed only after non-owner commands have been rejected.
- Store only the fixed style key and update timestamp in the dedicated native D1 database. Do not store free-form personality prompts or duplicate user conversation content.
- Add an additive `0004_native_owner_preferences.sql` migration. Its table accepts only the `owner` scope and the three fixed style values.
- Load the saved style only for owner messages that are sent to Workers AI. Public users continue to receive the baseline system prompt and must not read or write owner preference state.
- A missing preference defaults to `balanced`; an invalid stored value also fails closed to `balanced`.
- Keep response-style text in a server-side allowlist. User messages remain user-role content and cannot replace system instructions.

## Explicit non-goals

This slice does not implement a general editable user profile, personality prompt editor, long-term memory changes, multi-tenant profiles, new model providers, tools, autonomous execution, or a production deployment. Those belong to later E2–E21 slices and their existing project boundaries.

## Acceptance criteria

1. The owner can read, set, and reset one of the three allowed styles through Telegram.
2. The selection survives a Worker restart because it is persisted in D1.
3. Only the owner can invoke the command or read/write the setting.
4. Only the owner's model context receives the selected style.
5. Public users neither query nor mutate the preference table and keep the baseline prompt.
6. Missing and malformed persisted style values safely fall back to `balanced`.
7. Migration tests prove the table's owner scope, style allowlist, and timestamp constraints.
8. The Node Worker tests and Python migration tests pass.
9. Documentation accurately states that the migration is additive and has not been applied to production by this change.
