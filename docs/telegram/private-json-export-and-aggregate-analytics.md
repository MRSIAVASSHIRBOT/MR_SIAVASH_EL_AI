# Private JSON export and aggregate analytics

This slice implements Telegram capability #51 (aggregate usage analytics) and #52 (personal JSON export) in the canonical EL_AI local Python polling runtime. It does not activate a new runtime or alter the deployed Cloudflare Worker.

## Personal export: /export

- Available only in the invoking user's private chat. A group or channel request is rejected.
- The export is a versioned UTF-8 JSON document with a 256 KiB upper bound.
- Included local data: the user's own bookmarks, habits and check-ins, reminders, Pomodoro sessions, gamification profile/achievements and retained Persian Wordle state.
- Excluded by design: Hub private memory and Hub tasks, conversation archives, local preference/consent profile, external accounts and credentials.
- The JSON payload does not include the Telegram user ID. All store reads are filtered by the caller's Telegram user ID before serialization.
- The file is sent through sendDocument using the durable delivery outbox. The outbox persists a content digest and delivery state, never the JSON bytes. Explicit Telegram rate-limit rejections can be retried; ambiguous remote outcomes are quarantined to avoid duplicate private exports.
- Export schema: mr-siavash-el-ai.personal-export.v1. Future schema changes must use a new version or a backwards-compatible additive change.

## Aggregate analytics: /analytics

- Owner-only command. It displays the latest 30 UTC days.
- The store contains only canonical day, a bounded category label and an integer count. It does not store user IDs, update IDs, command text, message text, chat IDs or message contents.
- Categories are stable broad labels: productivity, games, media, files, monitoring, language, groups, agent, Iran services, platform and general.
- Retention is bounded to 366 UTC days. The file is bounded to 256 KiB and saved using restrictive permissions, safe file opening, validation and atomic replacement.
- Counts represent processed update events and are operational indicators, not billing or security audit evidence. A crash at a specific point in update handling can cause a retried event to be counted again; the design intentionally avoids persistent per-update identifiers to preserve data minimization.

## Verification

The CI suite covers:
- User isolation for every exported section and exclusion of another user's records.
- Versioned JSON encoding, documented export scope and invalid caller rejection.
- JSON multipart upload and its application/json content type.
- Idempotent file delivery, digest-only outbox persistence, explicit 429 retry and quarantine after an ambiguous send.
- Command-menu visibility and owner-only analytics routing.

## Runtime and release boundary

This code is committed on a feature branch. It has not been merged into main, deployed, or verified against a live Telegram bot. A successful repository CI run is not an end-to-end Telegram acceptance test. Live validation still requires a separate test bot and non-production credentials, a confirmed runtime mode, and a real private-chat upload/analytics round-trip before a release can be considered ready.