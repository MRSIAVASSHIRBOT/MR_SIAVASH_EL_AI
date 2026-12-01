# Telegram 3D/8D Audio — Phone-side Mini App Plan

**Status:** implementation and CI verification complete on the feature branch; production D1 migration and Worker deployment remain.

## Goal

The owner sends an audio/voice file to the Telegram bot, selects 3D or 8D, starts processing in a Telegram Mini App on the phone, and receives one WAV file in the same private chat. Processing must not require Windows, a local EL_AI consumer, Cloudflare Containers, or a Workers Paid upgrade.

## Architecture

1. Cloudflare Worker receives owner-private audio/voice and stores only encrypted Telegram file metadata in D1.
2. Telegram receives 3D and 8D inline buttons. The callback is owner-bound, short-lived, and single-use.
3. Selecting a profile transitions the record from pending to web_ready and sends a Telegram Mini App launch button.
4. Mini App sends Telegram's signed initData. The Worker validates its HMAC using the Bot API token, verifies owner identity, retrieves the Telegram source file, and returns it to that session.
5. The Mini App decodes on-device with Web Audio, applies the spatial preset, and encodes a bounded PCM-16 stereo WAV.
6. The Mini App submits the WAV. The Worker validates the file, atomically claims web_ready → processing, sends exactly one Telegram document, and marks done.

## Presets

| Preset | Rotation | Wet reflections | Output |
|---|---:|---:|---|
| 3D | 12 seconds | 0.08 | Stereo PCM-16 WAV |
| 8D | 6 seconds | 0.22 | Stereo PCM-16 WAV |

These are product presets for the cue-based renderer, not standardized 3D/8D formats or measured HRTF output.

## Resource and security limits

- Audio source and output: 20,000,000 bytes maximum.
- Decoded duration: 90 seconds maximum.
- Decoded sample rate: 8–48 kHz; mono or stereo input only.
- Output: stereo PCM-16 WAV, 8–48 kHz.
- D1 stores encrypted source metadata only, never audio bytes.
- Mini App initData must be HMAC-verified server-side, must be fresh, and must identify the configured owner.
- Request ID is opaque and UUID-shaped; profile is read from D1, not trusted from browser query parameters.
- Source fetch and output upload require an unexpired, owner-bound state.
- Output claim is atomic and at-most-once. Ambiguous Telegram delivery failure is not automatically replayed.
- Browser codec support and available phone memory vary by device; unsupported files must fail with a visible message instead of claiming success.

## Implementation record

### Task 1 — Explicit profile selection
- [x] Add owner-private 3D/8D inline buttons for audio and voice.
- [x] Encrypt source metadata in a short-lived D1 choice record.
- [x] Enforce expiry, ownership, private chat, and one-time selection.

### Task 2 — Phone-side Mini App
- [x] Serve a Persian RTL Mini App from the same Worker origin.
- [x] Add Telegram WebApp SDK initialization and initData HMAC verification.
- [x] Fetch the original Telegram source only after owner/session validation.
- [x] Port the current cue-based stereo DSP to bounded browser-side Web Audio processing.
- [x] Encode stereo PCM-16 WAV and enforce output size, sample-rate, channel, and duration checks.
- [x] Deliver the WAV to the same Telegram private chat with an at-most-once D1 state transition.

### Task 3 — Test and documentation
- [x] E2E tests cover 3D/8D intake, Mini App URL, forged initData, wrong owner, expired request, WAV validation, one-time delivery, and same-chat output.
- [x] Worker tests pass.
- [x] Python CI passes on Python 3.11 and 3.12 (1,001 passed, 1 skipped per version).
- [x] Workflow Security Audit passes.
- [x] README, Worker README, and audio-engine documentation updated.

### Task 4 — Production release (remaining)
- [ ] Verify latest PR head and all latest CI checks.
- [ ] Apply migration 0004_telegram_audio_choices.sql to the production Telegram Bridge D1 database only, after confirming it has not already been applied.
- [ ] Verify the new table, state constraint, index, and migration record.
- [ ] Re-read live Worker metadata and bindings. Preserve every existing secret binding and both D1 bindings.
- [ ] Publish the updated Worker without changing bot secrets, webhook URL, routes, schedules, or native assistant behavior.
- [ ] Verify Worker health/readiness and Telegram webhook read-back.
- [ ] Perform a live Telegram acceptance test: send audio → pick 3D → launch Mini App → process → receive WAV. Repeat with 8D.
- [ ] Verify a replay/expired attempt does not send a second document.

## Release boundary

No Container application, paid plan, Queue, or third-party audio processing provider is needed for this design. Production Worker deployment and a real Telegram phone round-trip are the final acceptance gates; green CI alone is not proof of those steps.
