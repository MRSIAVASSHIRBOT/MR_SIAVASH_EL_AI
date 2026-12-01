# E2 — Personal Profile & Preferences

**Status:** Implementation slice for E2.
**Owner:** MR_SIAVASH_EL_AI.
**Runtime:** Canonical local Python Telegram polling runtime.
**Authority boundary:** EL_AI owns Telegram-facing personal settings and the profile UX. HUB remains the authority for shared private memory, cross-product task state, policy and audit. No shared database is introduced.

## Goal

Provide an owner-controlled structured profile that can be inspected, edited, exported and deleted, with explicit opt-in before any profile fields are stored.

## User experience

Use `/preferences` rather than `/profile`; the existing `/profile` command belongs to gamification progress.

- `/preferences`: display the active profile and revision.
- `/preferences enable`: explicit consent and creation of a default profile.
- `/preferences set language fa|en`
- `/preferences set style balanced|concise|technical`
- `/preferences set level beginner|standard|advanced`
- `/preferences set learning step_by_step|examples|project_based|mixed`
- `/preferences timezone IANA`: reuse the existing HabitStore timezone source rather than creating a second competing timezone value.
- `/preferences goal add TEXT` and `/preferences goal remove INDEX`: manage up to five user-authored goals.
- `/preferences export`: return a portable JSON representation without Telegram credentials or internal IDs.
- `/preferences delete CONFIRM`: permanently remove the profile and withdraw consent.

No profile is created from inferred conversation or saved before explicit opt-in. The profile is private to the matching Telegram user ID and is available only through the configured owner command path.

## Structured fields

- Language: `fa` or `en`.
- Response style: `balanced`, `concise`, or `technical`.
- Explanation level: `beginner`, `standard`, or `advanced`.
- Learning mode: `step_by_step`, `examples`, `project_based`, or `mixed`.
- Goals: zero to five user-authored strings, each at most 160 characters.
- Timezone: read/update through the already-existing per-user HabitStore, and included in export; do not duplicate it in profile storage.

## Data lifecycle and storage

- A missing profile means consent has not been granted.
- `enable` is idempotent and initializes defaults only after explicit user action.
- Every successful profile update increments a monotonic revision and updates its UTC Unix timestamp.
- Profile schema is versioned independently from the per-profile revision.
- State remains local in `EL_AI_STATE_DIR/personal-profiles.json`; it is never sent to HUB or the public Gateway by this slice.
- The file must use bounded strict validation, no-follow reads, atomic replacement and owner-only file permissions (0600 on POSIX).
- `delete CONFIRM` removes the user's complete profile record. It does not touch HabitStore timezone, Hub memory, gamification progress or other unrelated state.

## Explicit non-goals

This slice does not yet inject profile data into an AI conversation, create a cross-product HUB profile API, infer goals/preferences, enable public-user profiles, or modify the gamification `/profile` command. Profile-to-conversation context binding is an E3 integration task and must preserve owner/public isolation.

## Acceptance criteria

1. No data is stored until `/preferences enable` is explicitly used.
2. All preference updates are allowlisted and validated.
3. Different Telegram users have isolated profiles.
4. Goals have strict count and length limits and duplicates are rejected.
5. The timezone setting is read and written through the existing HabitStore source.
6. Revision increases only on successful mutations.
7. Export is portable and excludes Telegram IDs and secrets.
8. Delete removes the user's record and makes the profile inactive.
9. Corrupt, oversized, symlinked or invalid state fails closed.
10. Router, owner menu and local runtime expose the command without changing public commands or gamification `/profile`.
11. Tests pass on supported Python versions and security workflow checks pass.
