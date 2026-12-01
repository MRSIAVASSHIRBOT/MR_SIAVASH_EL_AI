# Owner Response Persona Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a persistent, owner-only response style selector to the Cloudflare-native EL_AI conversation.
**Architecture:** Add one constrained D1 table, expose a strict Telegram command, and inject a server-side allowlisted style instruction only into the owner's model context. Public conversations retain the unchanged baseline prompt.
**Tech Stack:** Cloudflare Workers JavaScript, D1 SQL, Node built-in test runner, Python sqlite3 migration tests.
**Spec:** `docs/superpowers/specs/2026-12-01-owner-response-persona-design.md`

## Global Constraints

- Python support remains `>=3.11`.
- Worker tests use the Node built-in test runner; `npm test` requires no third-party Node dependencies.
- Keep the D1 table in the dedicated native database; never use the legacy bridge database.
- No production D1 migration, Worker deployment, webhook update, or secret change is part of this implementation.
- Owner/private state must never enter public model context or public Gateway requests.
- Only fixed style identifiers may be persisted; never store user-supplied system prompts.

## Review Focus

- Non-owner invocation of `/persona`: reject before reading or writing owner preferences.
- Unknown style, extra arguments, or malformed command: return usage without changing state.
- Missing preference row: use `balanced` without attempting a write.
- Corrupt or unsupported stored style: fail closed to `balanced`.
- Public conversation: do not query owner preferences and do not alter the baseline prompt.

---

### Task 1: Add constrained owner preference persistence

**Files:**
- Create: `cloudflare/telegram-edge/native-migrations/0004_native_owner_preferences.sql`
- Modify: `tests/test_native_runtime_migration.py`

**Interfaces:**
- D1 table: `native_owner_preferences(owner_scope, response_style, updated_at)`.
- Allowed `owner_scope`: exactly `owner`.
- Allowed `response_style`: `balanced`, `concise`, or `technical`.

- [ ] **Step 1: Add failing migration assertions**
  Extend the existing all-migrations SQLite test to expect `native_owner_preferences`, assert its exact column set, and exercise valid and invalid owner scope, style, and timestamp rows.

- [ ] **Step 2: Run the Python migration test**
  Run: `python -m pytest tests/test_native_runtime_migration.py -q`
  Expected: FAIL because the new migration table does not exist.

- [ ] **Step 3: Add the additive SQL migration**
  Create the table with a primary key on `owner_scope`, a check constraint for `owner`, a check constraint for the three allowed styles, and a non-negative integer timestamp.

- [ ] **Step 4: Run the migration test again**
  Run: `python -m pytest tests/test_native_runtime_migration.py -q`
  Expected: PASS.

### Task 2: Apply the allowlisted style to owner model context

**Files:**
- Modify: `cloudflare/telegram-edge/src/native.js`
- Test: `cloudflare/telegram-edge/test/native-runtime.test.mjs`

**Interfaces:**
- `buildAiMessages(history, currentText, responseStyle)` remains exported and keeps its first two parameters backward-compatible. When the third argument is omitted, the original baseline prompt is preserved for public conversations.
- Only the fixed style allowlist affects the system message. An unknown explicit value resolves to `balanced`.
- Add private helpers that read the style from `native_owner_preferences` and persist only the owner scope, fixed style key, and timestamp.

- [ ] **Step 1: Add failing prompt behavior tests**
  Assert that `concise` and `technical` produce their distinct system instructions, and an unknown style produces the balanced instruction.

- [ ] **Step 2: Run the focused Node test**
  Run: `node --test cloudflare/telegram-edge/test/native-runtime.test.mjs`
  Expected: FAIL on the new response-style behavior.

- [ ] **Step 3: Implement the fixed response-style allowlist**
  Preserve the existing baseline system prompt and append only a server-authored instruction for the selected style.

- [ ] **Step 4: Read and use the owner style**
  Read the D1 value only for the owner path before calling Workers AI. Missing or unsupported values resolve to `balanced`. Leave public users on the two-message baseline context.

- [ ] **Step 5: Re-run focused Node tests**
  Run: `node --test cloudflare/telegram-edge/test/native-runtime.test.mjs`
  Expected: PASS.

### Task 3: Add the owner-only Telegram command

**Files:**
- Modify: `cloudflare/telegram-edge/src/native.js`
- Test: `cloudflare/telegram-edge/test/native-runtime.test.mjs`

**Interfaces:**
- `/persona` reads and reports the current owner style.
- `/persona balanced|concise|technical` stores a fixed style.
- `/persona reset` stores `balanced`.
- Return statuses: `persona_shown`, `persona_updated`, `persona_invalid`, `persona_unavailable`; unauthorized users continue through the existing `owner_only` path.

- [ ] **Step 1: Add failing command tests**
  Cover show, set, reset, invalid argument, extra argument, no-AI command handling, owner isolation, and the next owner AI request using the persisted style.

- [ ] **Step 2: Run the focused Node test**
  Run: `node --test cloudflare/telegram-edge/test/native-runtime.test.mjs`
  Expected: FAIL on the missing command and persistence behavior.

- [ ] **Step 3: Implement the command handler**
  Accept exact allowlisted arguments only. Do not accept free-form text or additional prompt instructions.

- [ ] **Step 4: Verify privacy behavior**
  Assert that a public user's `/persona` command is rejected before preference reads or writes, and public model prompts remain unchanged.

- [ ] **Step 5: Re-run focused Node tests**
  Run: `node --test cloudflare/telegram-edge/test/native-runtime.test.mjs`
  Expected: PASS.

### Task 4: Update runtime and operator documentation

**Files:**
- Modify: `cloudflare/telegram-edge/NATIVE_RUNTIME.md`
- Modify: `README.md`

- [ ] **Step 1: Document the command and default**
  Document the four command forms, owner-only scope, style allowlist, and balanced default.

- [ ] **Step 2: Document migration ordering and release boundary**
  Add migration 0004 to the native D1 sequence and state clearly that no production migration or deployment is performed by this change.

- [ ] **Step 3: Run complete checks**
  Run: `npm test` from `cloudflare/telegram-edge/` and `python -m pytest -q` from the repository root.
  Expected: all tests pass, followed by successful exact-head GitHub Actions CI and Worker tests.

