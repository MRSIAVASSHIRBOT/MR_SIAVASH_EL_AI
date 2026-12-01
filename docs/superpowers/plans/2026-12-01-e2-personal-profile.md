# E2 Personal Profile & Preferences Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement the plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a consent-based, versioned, owner-private personal profile to EL_AI's local Python Telegram runtime.
**Architecture:** Keep the profile in a dedicated local bounded JSON store owned by EL_AI. Reuse HabitStore for timezone. Add a strict Telegram command handler and explicit router/main/menu wiring; do not send profile data to HUB or public Gateway.
**Tech Stack:** Python 3.11+, dataclasses, JSON, pathlib/os atomic file operations, pytest.
**Spec:** `docs/superpowers/specs/2026-12-01-e2-personal-profile-design.md`

## Global Constraints

- Python support remains `>=3.11`.
- Public and owner actor contexts remain separate.
- HUB remains authoritative for shared private memory, tasks, policy and audit; no shared database is allowed.
- The existing gamification `/profile` command must remain unchanged.
- No preference is inferred from chat history; profile creation requires explicit opt-in.
- Profile state stays local in `EL_AI_STATE_DIR`; this phase does not transmit it to HUB or the public Gateway.

## Review Focus

- No profile and no consent: reads show disabled; edits cannot create a record.
- Unknown fields/enums, malformed goals, duplicate goals and excessive goals are rejected without revision changes.
- A different Telegram user cannot read, update, export or delete another user's profile.
- Symlink, non-regular, oversized or malformed state fails closed.
- Timezone changes use the existing HabitStore data rather than a second profile timezone field.
- Public users cannot discover or invoke owner-only preferences through help or routing.

---

### Task 1: Add failing profile-store and command tests

**Files:**
- Create: `tests/test_personal_profile.py`
- Modify: `tests/test_router.py`

**Interfaces:**
- `PersonalProfileStore(path)`
- `load() -> tuple[PersonalProfile, ...]`
- `get(telegram_user_id) -> PersonalProfile | None`
- `enable(telegram_user_id, now=None) -> PersonalProfile`
- `set_preference(telegram_user_id, field, value, now=None) -> PersonalProfile`
- `add_goal(telegram_user_id, text, now=None) -> tuple[PersonalProfile, bool]`
- `remove_goal(telegram_user_id, index, now=None) -> PersonalProfile`
- `delete(telegram_user_id) -> bool`
- `handle_preferences_command(profile_store, timezone_store, telegram_user_id, text, now=None) -> str`

- [ ] **Step 1: Write behavior tests**
  Cover explicit opt-in, defaults, reload, revision increments, field allowlists, goal bounds, per-user isolation, portable export, delete, strict corrupt-state failure, POSIX file permissions and command parsing.

- [ ] **Step 2: Run the tests and verify failure**
  Run: `python -m pytest tests/test_personal_profile.py tests/test_router.py -q`
  Expected: FAIL because the profile module and command do not yet exist.

### Task 2: Implement the bounded local profile store

**Files:**
- Create: `src/el_ai/telegram/personal_profile.py`
- Test: `tests/test_personal_profile.py`

**Interfaces:**
- `PersonalProfile` is an immutable dataclass with Telegram user ID, allowlisted preference fields, goals, consent timestamp, creation/update timestamps and monotonic revision.
- Missing profile returns `None`; only `enable` creates a record.
- Store schema version is exactly `1`; unknown keys, duplicate users, invalid types, unsupported values, invalid timestamps or excess goals raise `PersonalProfileError`.
- Use `O_NOFOLLOW` for reads, a 1 MiB maximum file size, an atomic temp-file replacement, and mode `0600` on POSIX.
- A failed save restores the previous in-memory state.

- [ ] **Step 1: Implement the immutable model and validators**
- [ ] **Step 2: Implement strict loading and schema validation**
- [ ] **Step 3: Implement idempotent opt-in and monotonic revisioned updates**
- [ ] **Step 4: Implement goal add/remove and complete record deletion**
- [ ] **Step 5: Run the focused profile-store tests**

### Task 3: Implement the Telegram preferences UX

**Files:**
- Modify: `src/el_ai/telegram/personal_profile.py`
- Test: `tests/test_personal_profile.py`

**Interfaces:**
- `/preferences`, `enable`, `set`, `timezone`, `goal add/remove`, `export`, and `delete CONFIRM`.
- Timezone reads/updates delegate to the injected existing HabitStore.
- Unknown grammar never writes state.
- Export excludes Telegram user IDs, secrets, and unrelated HabitStore/Hub data.

- [ ] **Step 1: Add failing tests for every supported command and denial path**
- [ ] **Step 2: Implement deterministic parsing and localized responses**
- [ ] **Step 3: Verify export and deletion semantics**
- [ ] **Step 4: Run focused tests**

### Task 4: Wire the owner-only runtime and documentation

**Files:**
- Modify: `src/el_ai/main.py`
- Modify: `src/el_ai/telegram/router.py`
- Modify: `tests/test_router.py`
- Modify: `README.md`
- Create: `docs/telegram/personal-preferences.md`

- [ ] **Step 1: Initialize and validate `personal-profiles.json` during local runtime startup**
- [ ] **Step 2: Route `/preferences` only for configured owners**
- [ ] **Step 3: Add the command only to the owner's Telegram command menu and help**
- [ ] **Step 4: Preserve `/profile` gamification behavior and all public help output**
- [ ] **Step 5: Document local storage, opt-in, export, delete, and the E3 context-injection boundary**
- [ ] **Step 6: Run `ruff check .` and `python -m pytest -q`**
- [ ] **Step 7: Confirm exact-head GitHub Actions CI and security audit pass**
