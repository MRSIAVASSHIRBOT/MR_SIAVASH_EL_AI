# EL_AI personal preferences

## Scope and ownership

The `/preferences` command manages a local, user-consented profile in the canonical EL_AI Python polling runtime. It is not the gamification `/profile` command. EL_AI owns the Telegram-facing profile UX and personal interaction preferences. HUB remains authoritative for shared private memory, cross-product tasks, policy and audit.

The profile is stored in `EL_AI_STATE_DIR/personal-profiles.json` with bounded schema validation, no-follow reads, atomic replacement and owner-only POSIX permissions. It is not written to the HUB database and is not forwarded to the public Website Gateway.

## Consent and commands

Nothing is stored until the configured owner explicitly sends `/preferences enable`.

- `/preferences`: inspect the active preferences and current revision.
- `/preferences enable`: create a profile with defaults after explicit consent.
- `/preferences set language fa|en`
- `/preferences set style balanced|concise|technical`
- `/preferences set level beginner|standard|advanced`
- `/preferences set learning step_by_step|examples|project_based|mixed`
- `/preferences timezone IANA`: reuse the existing HabitStore timezone record; timezone remains separate from the versioned profile file.
- `/preferences goal add TEXT` and `/preferences goal remove INDEX`: manage up to five goals (160 characters each).
- `/preferences export`: return portable JSON without Telegram IDs or authentication values.
- `/preferences delete CONFIRM`: permanently remove the local profile and withdraw consent.

Every stored profile edit increments its monotonic revision. Timezone changes are maintained by the existing HabitStore and therefore have their own storage lifecycle. Deleting the profile intentionally does not delete habit history or change the separate HabitStore timezone.

## Runtime boundaries

The command is owner-only and is registered only in the owner's Telegram command menu. The public menu/help does not expose it. The command is implemented in the local Python polling runtime; it is not included in the Cloudflare bridge allowlist.

The current phase provides a safe structured context contract through `PersonalProfile.context_fields()`, but does not yet inject the profile into model prompts. That is reserved for E3 and must be owner-only, opt-in and excluded from public Gateway requests.
