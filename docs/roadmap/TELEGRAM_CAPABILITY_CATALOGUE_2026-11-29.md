# Telegram capability catalogue and rollout plan

Status: owner-requested backlog, not a claim that all features are implemented.
Source: 58-item capability brief and Telegram screenshots, 2026-11-29.
Canonical runtime: MR_SIAVASH_EL_AI. Private control plane: MR_SIAVASH_HUB_AI. The active portfolio boundary is ADR-0051; MR_SIAVASH_EL_IR_BOT is excluded from active scope.

## Architecture

**Portfolio authority:** Accepted [ADR-0051](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_HUB_AI/blob/main/docs/architecture/decisions/ADR-0051-four-product-ecosystem-scope-and-telegram-ownership.md) assigns Telegram transport and user-facing delivery to EL_AI and excludes EL_IR_BOT from active execution. HUB PR [#670](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_HUB_AI/pull/670) is an unaccepted proposal and does not change this boundary.
- EL_AI owns Telegram update intake, identity, conversation, commands, Inline UX, media normalization and user-facing delivery.
- No separate EL_IR_BOT repository, Bridge service or supporting-repository dependency is part of the active portfolio. Historical references are retained only as history; a future scope change requires an explicitly accepted superseding ADR.
- HUB owns cross-product private memory, durable tasks, orchestration, policy, approvals, tool grants and audit.
- EL_AGENT owns device-local execution; bot requests go through versioned HUB contracts and explicit scopes.
- MR_SIAVASH_AI exposes public knowledge only. Private memory and owner context must never be sent to its public Gateway.

## Complete 58-item inventory

| # | Capability | Domain | Owner / acceptance focus |
|---:|---|---|---|
| 1 | Telegram Inline Mode | Telegram | EL_AI; bounded inline results, privacy and cache tests |
| 2 | AI image generation | Media | EL_AI provider adapter; quota, timeout and safe artifact delivery |
| 3 | Persian TTS | Media | EL_AI speech adapter; Persian audio fixtures |
| 4 | Persian OCR | Media | EL_AI OCR adapter; RTL fixtures, confidence and image limits |
| 5 | Image crop/rotate/watermark/filter | Media | Deterministic image pipeline and fixtures |
| 6 | Background removal | Media | Optional local/provider adapter; no hidden upload |
| 7 | Native Telegram Poll/Quiz | Telegram | Bot API poll creation and result handling |
| 8 | GIF to animated WebP sticker | Media | Telegram sticker constraints and format tests |
| 9 | RSS reader | Monitoring | Safe URL validation, ETag and duplicate suppression |
| 10 | URL monitor | Monitoring | SSRF-safe fetch, bounded interval and change digest |
| 11 | Crypto alerts | Monitoring | Typed market data, source timestamp and stale-data handling |
| 12 | Weather/prayer times | Monitoring | Explicit location consent, timezone and alert tests |
| 13 | Iran Post tracking | Iran services | Official/authorized provider contract; no fabricated results |
| 14 | Digikala/Torob price watch | Iran services | Terms-compliant provider, price history and freshness |
| 15 | X/Instagram monitor | Monitoring | Official API/webhook, user authorization and opt-out |
| 16 | PDF merge/split/compress | Files | File/page limits and integrity tests |
| 17 | DOCX/PDF, HEIC/JPG, MP4/MP3 conversion | Files | Isolated workers and resource limits |
| 18 | ZIP create/extract | Files | Zip-slip protection and entry/size limits |
| 19 | Persian text to PDF | Files | RTL shaping, embedded font and visual fixture |
| 20 | QR/Barcode reader | Files | Synthetic fixtures, payload bounds and no auto-open |
| 21 | Natural-language reminders | Productivity | Timezone/ambiguity confirmation and durable scheduling |
| 22 | Tagged searchable notes | Productivity | HUB private storage, owner isolation and retention |
| 23 | Todo + reminders | Productivity | HUB task authority, idempotency and due notifications |
| 24 | Pomodoro | Productivity | Local timer state and restart recovery |
| 25 | Habit tracker/streaks | Productivity | HUB durable state and timezone boundaries |
| 26 | Bookmark manager | Productivity | HUB private data, URL validation, tags and search |
| 27 | Personal wiki | Productivity | HUB private knowledge, ownership and search |
| 28 | Email send | Productivity | Scoped connector, draft preview and explicit send confirmation |
| 29 | Auto-detect translation | Language | Translation adapter, size limits and fixtures |
| 30 | Persian/English proofreading | Language | Preserve meaning; preview changes |
| 31 | Multilingual TTS/voice selection | Language | Voice catalog, locale and fallback tests |
| 32 | XP and levels | Gamification | Idempotent events and anti-farming limits |
| 33 | Achievements | Gamification | Deterministic criteria and unlock tests |
| 34 | Daily streak | Gamification | Timezone and missed-day boundaries |
| 35 | Leaderboard | Gamification | Opt-in and pseudonymous display |
| 36 | Daily trivia | Gamification | Answer validation and repeat prevention |
| 37 | Persian Wordle | Gamification | Persian normalization and deterministic tests |
| 38 | Welcome messages | Groups | New-member events and per-group settings |
| 39 | Anti-bot captcha | Groups | Join challenge, timeout and admin bypass |
| 40 | Anti-spam/flood | Groups | Per-chat limits and false-positive tests |
| 41 | Warn/mute/ban | Groups | Bot admin-right checks, audit and reversible actions |
| 42 | Rules + accept | Groups | Versioned rules and member acceptance state |
| 43 | Chained commands | Agent | EL_AI intent parser + HUB planner, preview and approval |
| 44 | Context-aware auto-reply | Agent | Scoped context and strict owner/public isolation |
| 45 | AI planner | Agent | HUB planner, bounded plans and no implicit execution |
| 46 | Iran Post tracking duplicate | Iran services | Alias to #13, one implementation |
| 47 | Card BIN checker | Iran services | BIN prefix only; never accept/store full card number |
| 48 | National ID validation | Iran services | Local checksum/format only; no identity lookup |
| 49 | Vehicle plate inquiry | Iran services | Official authorized API only; no private owner lookup |
| 50 | Digikala/Torob duplicate | Iran services | Alias to #14, one implementation |
| 51 | Analytics dashboard | Data | Aggregate-only metrics; no message/secret leakage |
| 52 | JSON export | Data | Owner authorization, schema version and redaction |
| 53 | File import/restore | Data | Dry-run, validation, backup and explicit apply |
| 54 | Encrypted notes | Data | Authenticated encryption, key lifecycle and recovery |
| 55 | Per-tier rate limits | Platform | HUB policy + EL_AI enforcement tests |
| 56 | Per-user daily quotas | Platform | Atomic usage accounting and timezone reset |
| 57 | Public API endpoint | Platform | Auth, scopes, rate limits, versioning and abuse controls |
| 58 | Web dashboard | Platform | Authenticated EL_AI/HUB API, CSRF, role isolation and audit |

## Screenshot-derived UX inventory
The screenshots also show account/profile summaries, active-user count, trial/subscription flow, phone verification, a Telegram login-code and 2FA sequence, and a Persian inline menu containing status, clock, chat monitoring, ping, logo, locks, actions, friends/enemies, filters, auto-reply, forced membership, downloader, stickers, silence, information, anonymous mode, blacklist, delete, auto-seen, AI, animation, text-to-voice, ready voice, music voice, emoji, spaces, first comment, tools and currency price.

Security boundary: the bot must never request or store Telegram login codes, passwords, 2FA codes or user session strings. User-account automation based on session scraping is not included. Group actions require bot admin rights and explicit group configuration.

## Delivery phases
### P0 — Foundation
Capability registry; versioned EL_AI/HUB contracts; authorization/tier/quota middleware; menu and read-only capability catalogue; SSRF-safe URL validation; file/archive limits; synthetic fixtures; negative authorization matrix. No EL_IR_BOT contract or dependency is assumed.

### P1 — Local utilities and productivity
Notes, todos, reminders, Pomodoro, habits, bookmarks/wiki; PDF/image/QR/ZIP/RTL-PDF utilities; translation/proofreading; trivia and Wordle.

### P2 — Media and communications
Inline Mode, polls/quizzes, OCR/TTS, image generation/editing/background removal, sticker conversion, email draft/send confirmation.

### P3 — Monitoring and Iranian integrations
RSS/URL/crypto/weather/prayer/postal/price/social monitors using authorized sources only. Every result includes source, timestamp and freshness.

### P4 — Agent, groups and platform
Chained commands and planning through HUB; group welcome/captcha/anti-spam/moderation; gamification; analytics; JSON export/import; encrypted notes; tiers/quotas; public API and web dashboard.

### P5 — Release
Isolated test bot, synthetic users, non-production HUB and test providers; security review, backup/restore, abuse/rate-limit tests and RTL/accessibility review. Live webhook, email, social publishing, paid providers and production deployment require separate explicit authorization.

## Definition of done
A capability is complete only when source, configuration/schema, authorization, unit/integration/negative tests, documentation, observability, retry/error handling, privacy/retention and user-facing UX are present. A README entry, mock response, provider placeholder, branch or green CI alone is not completion.


## First executable vertical slice — native Telegram polls and quizzes

Capability #7 is implemented on the EL_AI feature branch:
- `/poll Question? | Option A ; Option B` creates a native regular Telegram poll.
- `/quiz Question? | Correct answer ; Wrong answer` creates a native quiz; the first option is explicitly treated as the correct answer.
- Both commands accept 2–12 non-empty options, enforce Telegram UTF-16 length limits and use the Bot API `sendPoll` method.
- Delivery uses the durable Telegram outbox keyed by update ID. Confirmed sends are not repeated; changed payloads or ambiguous network outcomes are quarantined.
- The feature is available through EL_AI local polling and the Cloudflare Native Worker webhook in the owner's private chat. Group targeting is not included.
- The Cloudflare Native path stores only an update ID, payload digest, delivery status and Telegram message ID in its D1 outbox; it never stores the question or option text. Ambiguous delivery is quarantined and never automatically replayed.
- Tests cover parsing, option limits, Bot API payloads, successful idempotent delivery, changed-payload quarantine and ambiguous-send quarantine.


## Second executable slice — Iranian national ID checksum validation

Capability #48 is implemented as an offline format/checksum validator in EL_AI:
- `/irnid 10-digit-number` accepts ASCII, Persian and Arabic-Indic digits.
- It checks exactly ten digits, rejects repeated-digit placeholders and verifies the checksum digit.
- It does not query any identity registry, infer a person's identity, or store the submitted value.
- The response says only whether the format/checksum is valid; this does not establish that the identifier was issued or belongs to a person.
- Tests cover known checksum vectors, malformed values and Persian/Arabic digit normalization.


## Third media slice — Pollinations image generation

Capability #2 has an implementation path in EL_AI, but remains **configuration-gated**:
- Telegram command: `/draw describe the image`.
- The provider client calls the fixed `https://gen.pollinations.ai/image/{prompt}` endpoint with a configured model and server-side secret key.
- The runtime does not call the provider unless both `POLLINATIONS_API_KEY` and `POLLINATIONS_IMAGE_MODEL` are explicitly configured. No key or model is committed.
- The adapter accepts only bounded JPEG/PNG output and uploads it through Telegram's multipart `sendPhoto`.
- Outbox state is keyed by Telegram update ID; uncertain generation or delivery outcomes are quarantined rather than automatically repeated.
- Current provider documentation requires a secret key for generation and the model catalog publishes per-model pricing/capability information. This integration does not claim anonymous or free generation. Select/configure a model only after checking its current pricing and key budget.


## Fourth executable slice — private Notes and tagged memory

Capability #22 is implemented across EL_AI and HUB:
- Owner command: `/note tags | note content` creates a private owner-authored memory entry.
- Owner command: `/notes [1-50]` lists recent non-expired private notes.
- Notes use the canonical HUB MemoryRepository. EL_AI does not create a second local notes database.
- Creation requires the paired client's explicit `memory:write` scope; listing/search requires `memory:search`.
- Telegram update IDs are used as idempotency keys. Replaying an identical update returns the same memory record; reusing the key with different content is rejected.
- Notes are private, owner-scoped and audit-recorded. Content cannot be submitted as already approved.

## Fifth executable slice — personal Todo (initial version)
 
 Capability #23 is implemented as an **initial Todo version**, not a complete reminder system:
 - Owner command: `/todo add [low|normal|high|urgent] | TITLE | [DEADLINE_ISO]` creates a personal Todo.
 - `/todo list [all|queued|succeeded|cancelled]` lists the paired owner's Todo entries.
 - `/todo done TODO_ID` and `/todo cancel TODO_ID` complete or cancel one open item.
 - Todos use the canonical HUB task store and are scoped to the exact paired Telegram client.
 - Create uses the Telegram update ID as an idempotency key; replay returns the same Todo instead of duplicating it.
 - Hub stores optional timezone-aware ISO-8601 deadlines, but does not yet send scheduled notifications or parse natural-language due dates.
 - Personal Todo task type is explicitly excluded from Worker dispatch.
 - Scopes: `tasks:create` to add, `tasks:read` to list, and `tasks:manage` to complete/cancel.
 - The owner-only `/todo` command is available through EL_AI's canonical local Telegram polling runtime. The historical EL_IR_BOT Worker is not extended by this feature.


## Sixth executable slice — Owner-scoped Pomodoro timer

Capability #24 now has a local, owner-only implementation in EL_AI:
- \`/pomodoro start [MINUTES]\` starts a timer (default 25 minutes; allowed range 1–120).
- \`/pomodoro status\` shows the latest timer state and remaining time.
- \`/pomodoro stop\` stops an active timer.
- Timer state is stored in a bounded, versioned JSON file with restrictive permissions, symlink protection and atomic replacement. A restart recovers active timers.
- A background scheduler checks deadlines every five seconds and sends the completion notification only to the owning private Telegram chat.
- Completion delivery uses the existing durable Telegram outbox and a stable per-session idempotency key. Confirmed delivery is not repeated; ambiguous delivery is quarantined; explicit Telegram rate-limit rejection remains retryable.
- There is at most one active timer per owner. Timer durations and persisted state are validated.
- Automated tests cover start/status/stop, owner isolation, invalid durations, restart recovery, one-shot notification state and scheduler delivery.
- This slice runs only in EL_AI's canonical local polling runtime. It does not add a second Telegram consumer, a public timer endpoint or production deployment.


## Seventh executable slice — Private bookmark manager

Capability #26 now has a local, owner-only implementation in EL_AI:
- \`/bookmark add TAG1,TAG2 | URL | [TITLE]\` stores a link and tags.
- \`/bookmark list [TAG]\` lists the owner's saved links, optionally filtered by tag.
- \`/bookmark search TEXT\` searches only the owner's saved titles, URLs and tags.
- \`/bookmark delete BOOKMARK_ID\` removes only a bookmark owned by the requesting account.
- State is versioned, bounded, schema-validated and stored with restrictive file permissions, symlink-safe reads and atomic replacement.
- Only absolute HTTP(S) URLs are accepted; embedded URL credentials, malformed authorities and control characters are rejected.
- The bookmark module performs no HTTP request, crawl or preview lookup; it only returns the saved URL in a bot message. Telegram may apply its normal platform link-preview behavior. No URL-monitoring or network-fetch worker is introduced.
- Public users and group chats do not receive the private bookmark commands.
- Tests cover persistence, owner isolation, duplicate prevention, search, deletion, malformed URLs and command-menu privacy.
- This slice runs in EL_AI's canonical local polling runtime and does not modify production deployment or the Bridge.


## Eighth executable slice — Private daily habit tracker

Capability #25 now has a local, owner-only implementation in EL_AI:
- \`/habit add NAME\` creates a personal habit.
- \`/habit check NAME\` records one check-in for the current calendar day.
- \`/habit list\` shows the owner's habits, current streak and total check-ins.
- \`/habit stats NAME\` reports current and longest streak, total check-ins and last check-in date.
- \`/habit delete NAME\` removes only the named habit owned by the requesting account.
- \`/habit timezone IANA\` sets the owner's own IANA timezone; UTC is the default.
- The store is bounded, versioned, owner-scoped, schema-validated and persisted with restrictive permissions, symlink-safe reads and atomic replacement.
- Check-ins are idempotent for each habit and local calendar date. The current streak expires after a missed day; the longest streak remains in history.
- No health, calorie, weight, exercise-target or body metrics are collected. The tracker is for general personal routines only.
- Commands are available only to the owner in the canonical EL_AI local polling runtime; they are not bridged to a second Telegram consumer.
- Tests cover timezone boundaries, persistence/reload, streak calculations, duplicate check-ins, invalid timezones, malformed state and owner isolation.


## Ninth executable slice — Private reminders (partial natural-language grammar)

Capability #21 now has a local, owner-only reminder engine. Its natural-language parser is intentionally marked **partial**:
- \`/remind WHEN | MESSAGE\` creates a reminder.
- \`/reminders\` lists active reminders; \`/remind cancel ID\` cancels only the owner's reminder.
- Supported time expressions include \`in 15 minutes\`, \`in 2 hours\`, \`۱۵ دقیقه دیگه\`, \`فردا ساعت ۱۵:۳۰\`, \`tomorrow 15:30\`, and \`2026-12-01 15:30\`.
- Relative expressions are bounded to 365 days. Absolute local times use the timezone configured through \`/habit timezone IANA\`; ambiguous or nonexistent daylight-saving times are rejected rather than guessed.
- Due notifications are sent only to the owning private Telegram chat through the existing durable outbox and stable per-reminder update IDs. Delivered messages are not replayed; ambiguous outcomes are quarantined; explicit rate-limit rejections remain retryable.
- Reminder data is private, bounded, schema-validated and persisted with restrictive permissions, symlink-safe reads and atomic replacement.
- Tests cover English/Persian relative expressions, local dates, timezone boundaries, ambiguous/past dates, persistence, owner isolation, cancellation and one-shot delivery.
- This parser supports a bounded set of common expressions, not unrestricted natural language; broader language understanding remains planned.
- The scheduler runs only in EL_AI's canonical local polling runtime, not in a second bot or the Cloudflare Bridge.


## Secure ZIP core — partial file-processing foundation

Capability #18 has a secure ZIP creation/extraction core, but is **not yet a Telegram user-facing file feature**:
- `create_zip(mapping)` creates an archive from bounded in-memory files.
- `inspect_zip(bytes)` validates entry names, duplicate/colliding paths, compression methods, encrypted entries, symlinks, entry counts, uncompressed sizes and compression ratios.
- `extract_zip(bytes, destination)` uses bounded streaming reads, exclusive file creation, no-follow file opens, restrictive output permissions and refuses to overwrite existing paths.
- Cross-platform path checks reject traversal segments, absolute paths, Windows separators/device names and unsafe components.
- The core has no network access and reads no arbitrary source filesystem paths.
- Telegram document intake/download, user-facing ZIP commands, archive retention and production acceptance remain unimplemented; therefore capability #18 remains **partial**.


## PDF processing core — partial file-processing foundation

Capability #16 has a bounded, in-memory PDF processing core:
- Merge 2–10 PDF documents, split using zero-based half-open page ranges, and re-encode page content streams for compression.
- Enforce input/output byte limits and per-document/aggregate page limits.
- Reject encrypted documents, malformed PDF structures, root-level automatic actions, JavaScript name trees and embedded-file name trees.
- The module accepts bytes only and does not access local filesystem paths.
- Telegram document ingress, user-facing commands and real-device/production file acceptance remain pending; #16 therefore remains partial.


## Image, GIF, QR and OCR processing cores — partial

Capabilities #4, #5, #8 and #20 now have bounded local processing primitives:
- Image editing supports crop, 90/180/270-degree rotation, grayscale/blur/sharpen/autocontrast filters and a bounded watermark.
- GIF conversion emits animated WebP with frame-count, cumulative-pixel, duration and output-byte limits.
- QR and barcode decoding uses a local ZXing binding; decoded values are returned as text only and are not opened or fetched.
- OCR uses pytesseract with an explicit Persian/English language allow-list, a 12-second timeout and a bounded result length. It fails closed when Tesseract or the requested trained language data is absent.
- All inputs are bytes-only and bounded by input size and decoded pixel count; no network requests are made.
- Dependencies include Pillow, zxing-cpp and pytesseract; QR test fixtures use qrcode. Tesseract and Persian `fas` trained data remain host-level prerequisites.
- Telegram file ingress, user-facing routing, sticker registration, OCR confidence UI and production acceptance remain outstanding; these capabilities remain partial.


## Tenth executable slice — private JSON export and aggregate usage analytics

Capabilities #51 and #52 now have a bounded, privacy-minimized implementation in the canonical EL_AI local Python polling runtime. See the [implementation contract](../telegram/private-json-export-and-aggregate-analytics.md).

- /export sends a versioned JSON document only to the requesting user's private chat. It includes that user's local bookmarks, habits/check-ins, reminders, Pomodoro sessions, gamification profile and retained Wordle state. It does not export Hub memory/tasks, conversation archives, local preferences/consent settings, external accounts or credentials.
- All source stores are filtered by the caller's Telegram ID before serialization. The export payload itself omits the Telegram ID and is bounded to 256 KiB.
- The file uses Telegram sendDocument and the durable delivery outbox. Only a digest and delivery state are persisted; document contents are never written to the outbox. Explicit rate-limit rejection can be retried, while ambiguous outcomes are quarantined.
- /analytics is owner-only and reports 30-day UTC totals by broad category. The store persists only day/category/count tuples, retains at most 366 days and contains no user IDs, update IDs or message text. These are operational counters rather than billing or audit evidence.
- Tests cover owner isolation, data minimization, JSON serialization, upload MIME type, duplicate-send protection, ambiguous outcomes and retry after explicit 429 rejection.
- This slice is committed to a feature branch only. It is not merged, deployed or live-validated against Telegram. Separate test-bot acceptance remains a release gate.