# Telegram 3D/8D Audio Choice Implementation Plan

> **For agentic workers:** Implement task by task in this branch. Use test-first changes and preserve existing owner-only and at-most-once boundaries.

**Goal:** Add a Telegram inline choice between bounded 3D and 8D spatial audio presets, then carry that choice to the existing EL_AI processor.

**Architecture:** Cloudflare Worker stores encrypted, expiring audio-choice state in D1 and presents two inline callback buttons. The selected profile is copied into the existing encrypted Bridge job; Python EL_AI validates and applies a fixed preset before using the existing signed WAV delivery flow.

**Tech Stack:** Cloudflare Workers JavaScript, D1 SQL migrations, Python 3.11+, pytest, Node.js built-in test runner.

**Spec:** docs/superpowers/specs/2026-12-01-telegram-audio-3d-8d-design.md

## Global Constraints

- Telegram audio input: at most 20,000,000 bytes and 90 seconds of decoded audio.
- Profile names: exactly 3d or 8d.
- 3D preset: rotation_seconds=12.0, wet=0.08.
- 8D preset: rotation_seconds=6.0, wet=0.22.
- Pending audio choice lifetime: 600 seconds.
- Only the configured owner in a private chat can create or select a choice.
- Audio choice is single-use; bridge file output remains at-most-once.
- Keep Telegram file bytes out of D1, logs, callback data, and plaintext storage.
- Do not alter production Cloudflare resources or upgrade billing.

## Review Focus

- Callback replay or rapid double click: only one bridge job may be created.
- Expired pending choice: callback is rejected and no file is processed.
- Callback from another account/chat: no access to the pending media.
- User-supplied malformed/unknown profile: rejected before audio processing.
- Legacy jobs without effect_profile: retain the old default spatial behavior.

---

### Task 1: Python preset contract

**Files:**
- Modify: src/el_ai/telegram/file_processing.py
- Test: tests/test_telegram_file_bridge_processing.py

**Interfaces:**
- Add optional effect_profile: str | None = None to process_attachment_bytes.
- Accept only 3d and 8d; keep the current /spatial default when omitted.
- Produce spatial-3d-<id>.wav or spatial-8d-<id>.wav with matching Persian captions.

- [x] Step 1: Add failing parametrized tests asserting the selected config, filename, and caption.
- [x] Step 2: Observe RED. CI showed the three new tests failing with TypeError because process_attachment_bytes did not accept effect_profile on Python 3.11 and 3.12.
- [x] Step 3: Implement fixed profile mapping with existing SpatialAudioConfig, exact profile validation, 90-second bound, and profile-specific output names/captions.
- [x] Step 4: Verify Python CI. Full suites passed on Python 3.11 and 3.12 (1,000 passed, 1 skipped on each).

### Task 2: D1 pending-choice state and Worker callbacks

**Files:**
- Create: cloudflare/telegram-edge/migrations/0004_telegram_audio_choices.sql
- Modify: cloudflare/telegram-edge/src/index.js
- Test: cloudflare/telegram-edge/test/worker-bridge.e2e.test.mjs
- Test: tests/test_telegram_edge_migration.py

**Interfaces:**
- New table stores only encrypted payload metadata, owner/chat IDs, state, selected profile, queued update ID, and expiry.
- Add sendMessage(..., reply_markup) support for the inline keyboard.
- Register callback_query updates.
- Audio/voice intake creates a pending selection instead of immediately enqueuing a file job.
- Valid callback transitions the selection once and queues the file job with effect_profile.

- [x] Step 1: Add Worker E2E tests for the two-button intake, 3D/8D selection, wrong owner, expiry, replay, and audio documents.
- [x] Step 2: Observe RED. The earlier Worker test correctly failed because audio/voice was still queued immediately rather than awaiting a selection.
- [x] Step 3: Add migration 0004 and implement encrypted, owner-bound, expiring, atomic single-use callback handling.
- [x] Step 4: Update migration tests and verify the Worker suite: 61 passed, 0 failed.

### Task 3: Bridge profile transport

**Files:**
- Modify: src/el_ai/main.py
- Test: tests/test_telegram_file_bridge_processing.py or a focused bridge-handler test.

**Interfaces:**
- Accept legacy file-job keys unchanged.
- Accept effect_profile only when present and only as 3d or 8d.
- Pass the selected profile into process_attachment_bytes.
- Reject unknown profile values before decoding the file.

- [x] Step 1: Add bridge-handler tests for valid profile pass-through and malformed profile rejection. Note: these integration tests were added after the initial bridge implementation; a separate RED run was not captured for these two tests.
- [x] Step 2: Verify the new tests through the full Python CI run (the prior RED evidence applies to the processor preset contract in Task 1).
- [x] Step 3: Implement exact file-job schema validation and pass the selected effect_profile to the processor.
- [x] Step 4: Verify full CI on Python 3.11 and 3.12: 1,000 passed, 1 skipped on both versions.

### Task 4: Documentation and full verification

**Files:**
- Modify: docs/media/spatial-audio-engine.md
- Modify: cloudflare/telegram-edge/README.md
- Modify: README.md

- [x] Document the inline interaction, preset values, 10-minute expiry, and current local consumer requirement.
- [x] Run full Python CI on 3.11 and 3.12 (1,000 passed, 1 skipped each; Ruff passed) and Worker suite (61 passed, 0 failed).
- [x] Inspect the 14-file PR diff and confirm CI and Workflow Security Audit are green. PR #212 remains draft and unmerged.

## Release boundary

This branch is not production-deployed. The Cloudflare account does not currently have Container API access; cloud-independent audio processing remains an explicit open requirement. No live webhook, production D1 migration, Worker deployment, or paid resource is changed by this plan.
