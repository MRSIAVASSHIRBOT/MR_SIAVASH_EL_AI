# Telegram 3D/8D Audio Choice — Design

**Status:** phone-side Telegram Mini App processing is implemented on the feature branch and CI-verified. The Cloudflare Containers restriction is bypassed by running DSP in the owner's Telegram WebView; production deployment and a live Telegram round-trip are still pending.

## Intent

When the owner sends an audio or voice attachment to the Telegram bot, the bot should ask whether to render a 3D or 8D spatial-audio preset. After the owner selects one, EL_AI processes the same attachment and returns a WAV file in that conversation.

## Goals

- Replace automatic audio/voice processing with an explicit 3D/8D choice in the canonical Telegram Worker flow.
- Bind every selection to the owner, private chat, original attachment, expiry, and one-time state.
- Keep the existing encrypted D1 bridge, local processor, size/duration bounds, and at-most-once file delivery contract.
- Carry the selected profile as a typed field; do not infer it from captions or arbitrary command text.

## Non-goals

- No second Telegram polling/webhook consumer.
- No changes to production Worker, webhook, D1, secrets, or deployments in this PR.
- No claim that 3D/8D are standardized audio formats.
- No measured HRTF claim for the regular 3D/8D presets.

## Preset contract

| Profile | Rotation period | Wet reflection | Output |
|---|---:|---:|---|
| 3D | 12 seconds | 0.08 | stereo WAV |
| 8D | 6 seconds | 0.22 | stereo WAV |

These are explicit presets for the existing binaural-cue renderer. The 8D preset uses faster motion and stronger reflections; the 3D preset is subtler.

## Architecture

The Cloudflare Worker receives owner-private Telegram audio/voice and stores only encrypted metadata in a short-lived `telegram_audio_choices` D1 record. It presents two inline buttons. The callback data contains only a versioned action and opaque request UUID. The Worker validates the owner and private chat, atomically changes the choice from `pending` to `web_ready`, and sends a Telegram Mini App launch button containing the opaque request ID and selected profile.

The Mini App obtains Telegram's signed `initData`. The Worker verifies its HMAC using the bot token, validates the configured owner and the unexpired D1 choice, and fetches the original file from Telegram. The Mini App uses the device's Web Audio API to decode the source and apply the matching DSP preset, then posts a bounded PCM-16 stereo WAV to the Worker. The Worker validates the WAV and atomically claims `web_ready` → `processing` → `done` before sending it back to the same chat.

Pending selections expire after 10 minutes and may be claimed once. Invalid, foreign, expired, or replayed callbacks must not enqueue a processing job.

## Runtime limitation

The Cloudflare account does not expose Containers without Workers Paid, so the selected design avoids Container provisioning. Audio DSP runs in the authenticated Telegram WebView on the user's phone. The existing local Bridge remains relevant to non-audio document/photo processing and owner commands, but it is not part of this audio flow. Decoder compatibility and phone memory vary by device; the WebView reports unsupported media rather than claiming success. No paid plan upgrade or third-party audio service is required.

## Acceptance

- Owner sends audio/voice: sees exactly two buttons, 3D and 8D.
- Selecting either button creates one encrypted processing job with the corresponding profile.
- Duplicate clicks, expired choices, malformed callback data, and non-owner callbacks do not create extra jobs.
- A 3D or 8D job produces a valid WAV with the expected preset values and descriptive filename/caption.
- Existing manual /spatial and owner-only HRTF behavior remain intact.
- Existing Python and Worker CI checks pass.
