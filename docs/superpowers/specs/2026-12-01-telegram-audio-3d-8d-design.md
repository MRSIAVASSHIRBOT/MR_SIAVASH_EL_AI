# Telegram 3D/8D Audio Choice — Design

**Status:** the Telegram 3D/8D selection and profile transport are implemented in draft PR #212 and CI-verified. Cloud-independent processing remains blocked by current Cloudflare account capability; no production deployment has occurred.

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

The Cloudflare Worker receives owner-private Telegram audio/voice. It encrypts the original file metadata into a short-lived telegram_audio_choices D1 record and responds with two inline buttons. The callback data contains only a versioned action and opaque request UUID. The Worker validates the callback owner and private chat, atomically claims the pending choice, decrypts the saved metadata, and creates the existing encrypted bridge file job with effect_profile set to 3d or 8d.

The local EL_AI bridge consumer validates the exact payload schema and passes the selected profile into the bounded audio processor. The processor applies the matching preset and returns a WAV using the existing signed, digest-checked bridge delivery path.

Pending selections expire after 10 minutes and may be claimed once. Invalid, foreign, expired, or replayed callbacks must not enqueue a processing job.

## Runtime limitation

The current audio processor runs in the local EL_AI bridge consumer. The connected Cloudflare account's Containers API returns 401 and says Containers require Workers Paid. The account currently exposes no usable Container application or Queue. This PR therefore implements the interaction and selected-profile transport only; processing still requires the local consumer to be running. A separate cloud-runtime deployment is required before this capability is independent of the laptop. No paid upgrade or external service is enabled here.

## Acceptance

- Owner sends audio/voice: sees exactly two buttons, 3D and 8D.
- Selecting either button creates one encrypted processing job with the corresponding profile.
- Duplicate clicks, expired choices, malformed callback data, and non-owner callbacks do not create extra jobs.
- A 3D or 8D job produces a valid WAV with the expected preset values and descriptive filename/caption.
- Existing manual /spatial and owner-only HRTF behavior remain intact.
- Existing Python and Worker CI checks pass.
