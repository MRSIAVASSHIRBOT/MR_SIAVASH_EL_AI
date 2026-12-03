# Telegram Bot API and Mini Apps capability matrix — 2026-12-02

**Review date:** 2026-12-03  
**Repository:** `MRSIAVASSHIRBOT/MR_SIAVASH_EL_AI`  
**Baseline main:** `55bbb6e138538b9544a8010b81757178e5e790a4` (2026-12-01)  
**Implementation branch:** `feat/telegram-rich-buttons-ephemeral-20261202`  
**Scope:** Official Telegram Bot API changes through the review date, plus separately identified Telegram Mini Apps capabilities.

## 1. Version verification

The official Bot API changelog lists **Bot API 10.5, dated 2026-11-22**, as the latest release available on 2026-12-02. No 10.6 or higher release is listed. Do not infer a future version or silently advertise an unsupported method.

Official references:
- https://core.telegram.org/bots/api-changelog
- https://core.telegram.org/bots/api
- https://core.telegram.org/bots/webapps

This document separates the public API surface from EL_AI implementation status. A Bot API method being available does not mean this bot has called it, has its required permissions, or has passed live acceptance.

## 2. Bot API release matrix

### Bot API 10.5 — 2026-11-22

| API change | EL_AI status | Notes / acceptance |
|---|---|---|
| `setMySettings` | Partial | Main currently configures inline support and its Persian placeholder. The new branch adds owner-controlled Guest Mode. Other settings remain explicit, individually gated operations. |
| Privacy mode and group-joining settings | Deferred / opt-in | No automatic change to `can_read_all_group_messages` or `can_join_groups`. Such changes widen bot visibility and require a separate owner decision and group-data review. |
| `callback_query_mode` | Implemented on branch; live setting not changed | Owner-only `/callbackmode status|default|auto|inline` reads the current value, updates only `callback_query_mode` through `setMySettings`, then verifies the `getMe` read-back. No live bot setting has been changed. |
| Callback queries with `inline_message_id` | Implemented on branch; test pending | Inline callback IDs are validated separately; the viewer is authorized from `from.id`, `answerCallbackQuery` is acknowledged, and ephemeral Rich replies omit `chat_id`. Inline keyboard edits use `editMessageReplyMarkup` with `inline_message_id`. |
| `has_topics_enabled`, `allows_users_to_create_topics`, `has_topic_sidebar` | Implemented on branch; opt-in and migration-gated | `/topics status|on|off|sidebar on|off` reads back BotFullInfo and explicitly changes only the requested topic flags. Migration 0005 provides thread-scoped data; migration 0006 adds one-time delete confirmation. Sidebar remains off until the owner explicitly enables it. |
| `BotFullInfo` / expanded `getMe` information | Implemented as owner read-only report | `/botsettings` reports identity, active usernames, inline settings, guest/join-request support, topic flags, and `callback_query_mode`; it does not mutate those settings. |
| `active_usernames` and inline placeholder | Implemented in `/botsettings` | Values are bounded and presented in the owner-only BotFullInfo report. |
| Owner invite link for up to 10 people and `WriteAccessAllowed.inviter` | Implemented on branch; migration-gated | `/botinvite` displays Telegram's official owner invite link. `WriteAccessAllowed.inviter` events that match the configured owner are deduplicated by Telegram `update_id` and stored through migration `0008_bot_invite_audit.sql`; owner-only `/inviteaudit` reports numeric invited-user IDs and event times. No welcome message is sent automatically, and no profile names or message content are stored. |
| Expandable quotation blocks containing arbitrary blocks | Partial | Existing rich HTML uses a limited supported subset; full arbitrary nested block rendering is not implemented. |

### Bot API 10.4 — 2026-11-09

| API change | EL_AI status | Notes / acceptance |
|---|---|---|
| `sendWidget` / HTML Widget | Implemented in main | The native Cloudflare runtime sends the private dashboard Widget. Production widgets are private-chat-only and protected from forwarding. |
| `WidgetQuery` / `answerWidgetQuery` | Implemented for private-message Widgets | Requires the official 1–64-byte `data` field and a fixed action allowlist; identity is bound to the invoking private-chat user and no owner history is exposed. Inline-message query contexts are not enabled in the production Widget path. |
| Shared Widgets / `sendSharedWidget` | Implemented on branch; forwarded-widget live test pending | Owner-only `/sharedwidget create|send|data` uses `sendWidget(is_shared)`, `sendSharedWidget` and `editSharedWidgetData`. The `shared_widget_query` handler is stateless and never reads private history. Production forwarded-widget acceptance still requires a separate test-bot check. |
| `SharedWidgetQuery` | Partial / data-only | Validates the required 1–64-byte `data` field and answers simple data actions. `sign_data` and `sent_transaction` receive safe unsupported responses; no wallet signature or transaction is processed. |
| `editMessageWidgetData` / `editSharedWidgetData` | Partial / helpers and owner command | `editNativeWidgetData` validates chat/message versus inline-message targets and bounds public/chat data. `/sharedwidget data` updates public data. A general versioned state and viewer-specific edit workflow is not present. |
| Widget TON wallet card, signed data and transaction notifications | Not integrated | Read-only display of Telegram-provided fields may be evaluated separately. Wallet signing, transfer, or payment execution is outside this rollout. |
| Ephemeral replies to callbacks | Partial / private and inline navigation | The low-level send helper supports `callback_query_id` and omits `chat_id` for callback replies. The navigation handler deliberately accepts only the user’s own private bot message or a valid `inline_message_id`; group/channel navigation workflows are not implemented. Every callback is acknowledged with `answerCallbackQuery`. Media-specific ephemeral responses are not yet wired into navigation. |
| Rich message quotes | Not integrated | Needs quote-preserving parse/render and reply-context tests. |
| TON wallet card / NFT and transfer message fields | Not integrated | No wallet or asset transaction action is exposed. Displaying data requires source attribution and privacy handling. |
| `getUniqueGift` | Implemented on branch | Owner-only `/giftinfo UNIQUE_GIFT_NAME` shows descriptive metadata only; no resale pricing, transfer, upgrade, delete or transaction action. |
| `deleteBusinessAccountGift` | Not integrated | Destructive managed-account operation; requires a separate preview, reauthorization and explicit confirmation. |
| Chat-share themes and backdrops | Not integrated | Cosmetic enhancement; no effect on core bot runtime. |
| Bank-card-number rich entity | Not integrated | Formatting support only; never request or persist full card numbers. |
| Paid-message waived service event | Not integrated | Could be added as an event/report only. |

### Bot API 10.3 — 2026-08-24

| API change | EL_AI status | Notes / acceptance |
|---|---|---|
| Native Rich Message Buttons (`RichMessageButton`, `RichBlockButtons`) | Implemented on branch | Dashboard fallback and profile, stats, search, group and sticker reports now include native `tg-button-row` / callback buttons. |
| Compact Rich tables | Partial | Current profile/stats render tables; compact layout selection is not exposed yet. |
| Expandable quotations | Partial | Existing expandable details are present; full quotation block and nested arbitrary blocks remain pending. |
| Rich document blocks and `tg://document?id=` links | Not integrated | Needs safe document lifecycle and bounded file-delivery integration. |
| Ephemeral message parameter migration | Partial | Rich callback text responses use the new parameter. The media/document methods have not all adopted it. |
| Ephemeral media editing and replacement of the original callback message | Not integrated | Needs callback/message lifecycle and expiry tests. |
| `can_stop`, `keep_on_stop`, and `stopped_message_generation` | Implemented on branch; migration-gated | Native rich drafts send the stop controls. The webhook subscribes to stop events; D1 tracks each active draft by owner/user scope, private chat and topic. The reader is cancelled for the matching draft; partial text is displayed as stopped but not persisted as a completed conversation turn. Migration 0007 is required. |
| Disabled inline buttons and `force_reply` additions | Not integrated | Add only where a specific workflow needs them; ordinary reply markup already exists. |
| `can_send_welcome_messages` | Not integrated | Group welcome feature must check the bot's actual admin right before sending. |
| Community-chat join event | Not integrated | Community lifecycle handlers and aggregate-only reporting remain pending. |

### Bot API 10.2 — 2026-07-14

| API change | EL_AI status | Notes / acceptance |
|---|---|---|
| Rich message media and full block formatting | Partial | Existing presentation uses Rich HTML with headings, tables, details, footer and blockquote. It does not yet support the complete InputRichBlock vocabulary. |
| Paragraph, section heading, preformatted, footer, divider, math, anchor, list, quotation, pull-quotation, collage, slideshow, table, details, map, animation, audio, photo, video, voice-note and thinking blocks | Partial / not integrated | Each block needs safe typed builders, size limits, content escaping and golden rendering tests. |
| Explicit rich-message media and voice-note input | Not integrated | Existing media path is separate from the Rich Message block renderer. |
| Ephemeral replies to a specific receiver | Implemented foundation on branch; live delivery pending | `sendNativeEphemeralMedia` supports callback-query replies and receiver-targeted media, including photo, video, animation, audio, document, sticker, voice, video note, Live Photo, location, venue and contact. Actual Telegram test-bot delivery is not yet verified. |
| Ephemeral message edits and deletion | Implemented helpers on branch; live acceptance pending | Text/Rich Message, media, caption, reply-markup editing and deletion use the exact target tuple (`chat_id`, `receiver_user_id`, `ephemeral_message_id`). Telegram clients manage disappearance; events are not guaranteed for offline users and an ephemeral ID may be reused after deletion/expiry. EL_AI does not persist these IDs or invent a TTL. Tests cover payload validation; live client behaviour remains unverified. |
| Community model and membership events | Not integrated | Community discovery, add/remove events and cross-chat data isolation remain pending. |
| Subscription updates | Not integrated | Payment/subscription events must be treated as event notifications, not as permission to charge or renew anything. |

### Bot API 10.1 — 2026-06-11

| API change | EL_AI status | Notes / acceptance |
|---|---|---|
| Rich Messages and formatting entities | Partial / implemented foundation | Native Worker sends structured Rich HTML and fallback plain text; the full rich-text entity and block model is not implemented. |
| `sendRichMessage` | Implemented in main | Used for assistant and structured report delivery, with bounded output. |
| `sendRichMessageDraft` | Implemented in main | Workers AI output is streamed into temporary drafts; the final response is separately sent. |
| Rich-message edits and full entity model | Partial | The current Worker does not expose a general edit-history workflow. |
| Rich content inside inline, Guest and Web App query results | Partial | Inline mode is available; Guest Mode is newly implemented on the branch; rich result payloads are not yet generalized. |
| Chat join-request queries | Not integrated | Requires a dedicated opt-in onboarding and approval flow. |

### Bot API 10.0 — 2026-05-08

| API change | EL_AI status | Notes / acceptance |
|---|---|---|
| Guest Mode: `guest_message`, `guest_query_id`, `answerGuestQuery` | Implemented on branch; CI verification in progress | Owner-only `/guest on|off|status`; guest answers are stateless, quota-limited and do not read/write owner conversation history. |
| Reaction management methods | Not integrated | Bot moderation actions require group-specific administrator rights and audit. |
| Bot visibility into certain other-bot messages | Not integrated | Must preserve sender attribution and never use this to bypass group privacy or permissions. |
| Poll media, poll-option media and quiz explanation media | Implemented on branch; Bot API send test pending | `/pollmedia JSON` and `/quizmedia JSON` normalize media-bearing InputPollOption values, poll-level media, explanation media, descriptions, formatting and quiz answer IDs. Delivery uses the existing idempotent `sendPoll` path. Per-media-type allowlists now reject unsupported or unknown fields instead of silently dropping them. |
| Location, venue and sticker media inside polls | Partial | Media-type allowlists and field bounds are present in the parser; actual Telegram acceptance and type-specific test-bot behaviour remain to be verified. |
| Live Photos and paid Live Photo media | Partial | Ephemeral Live Photo send/edit payloads require Telegram file identifiers for both media components. Paid-media delivery is not included. |
| Business bots managing user accounts | Partial / limited | A guarded Business reply adapter exists; broad account-management features are not part of the current EL_AI contract. |
| Bot-to-bot communication | Not integrated | Requires explicit bot allowlists, bounded message contracts and loop prevention. |
| Managed-bot access settings | Not integrated | Must remain a separately authorized owner operation, not a general-purpose control surface. |

## 3. Telegram Mini Apps — separate from Bot API methods

Mini App capabilities are a second integration layer. They must not be described as Bot API methods.

| Mini App capability | EL_AI status | Notes |
|---|---|---|
| Personal Mini App workspace | Implemented skeleton on branch; test-bot/domain acceptance pending | `/app` launches a keyboard-button Mini App; `/miniapp` serves a Persian workspace, and `/miniapp/session` validates signed `initData` server-side before returning the viewer identity. The interface currently routes supported actions back through Telegram `sendData`; it is not yet a complete replacement for every bot workflow. |
| DeviceStorage / SecureStorage | Not integrated as a general store | Private bot state remains in EL_AI/HUB storage. |
| Media sharing and file downloads | Partial | The spatial-audio flow transfers bounded audio through an authenticated Mini App path. General media sharing remains pending. |
| Geolocation and device sensors | Not integrated | Only add behind an explicit in-app permission request and a clear purpose. |
| Home-screen shortcuts and emoji status | Not integrated | Optional UI enhancements. |
| Gift and Stars subscriptions | Not integrated | A future implementation needs clear pricing, consent, entitlement handling and a test environment. |
| Mini App share-to-story | Not integrated | Requires explicit user action and suitable media rights. |
| TON wallet connection/signature/transfer | Not integrated | This project branch does not sign, transfer, custody, or initiate financial transactions. |

Official Mini App reference: https://core.telegram.org/bots/webapps

## 4. What is actually implemented in the current branch

The branch contains these source changes:
1. Native Rich Message buttons and structured profile, statistics, search, group and sticker reports, with a plain-text fallback.
2. Callback routing for private-message callbacks and `inline_message_id`; the handler validates required `chat_instance`, bounded callback data, numeric `update_id`, and exactly one valid origin context. Owner-only `/callbackmode` includes Bot API read-back.
3. Ephemeral media send/edit/delete primitives and inline ephemeral markup editing. Test coverage validates payload shape; test-bot delivery is still outstanding.
4. Shared Widget creation, resend and public-data editing commands, plus stateless `shared_widget_query` handling. Forwarded-widget acceptance is test-server-only.
5. Media-aware `/pollmedia JSON` and `/quizmedia JSON` parsing and idempotent sendPoll payload generation.
6. A Telegram Mini App dashboard at `/miniapp`, a server-side HMAC `initData` session endpoint, and `/app` launch command.
7. Guest update validation and stateless Guest Mode via `answerGuestQuery`, with owner-only configuration, additive webhook subscription and per-user/global rate limits.
8. Owner-only `/botsettings` reads Bot API 10.5 `BotFullInfo`; `/giftinfo UNIQUE_GIFT_NAME` returns bounded public gift metadata without transfer or resale actions.

The Guest implementation deliberately does not inherit owner commands, owner memory, tasks, local-agent controls, HUB access or private sessions. It does not change group privacy mode or membership settings.

The Mini App session route validates Telegram's signed `initData` on the Worker and rejects stale/tampered payloads. It does not treat `initDataUnsafe` or browser-supplied user IDs as authorization. The current dashboard is a functional launch-and-navigation shell; it still needs real domain, test-bot and UI acceptance before release.

Private Topic support remains behind migrations 0005/0006 and explicit owner settings. Stoppable Rich Message generation remains behind migration 0007. The source branch includes schema and SQLite tests, but these tests do not prove that the migrations were applied to any live D1 database. The production database, production Worker and live Telegram bot settings remain unchanged. The `/ready` route also verifies migration 0008, and an owner-invitation event is not acknowledged as complete if the audit table is unavailable.

## 5. Private Topics and Topic Sidebar

Private Topic isolation and the lifecycle command adapter are implemented on this branch, but remain **migration-gated** and are not enabled in the production bot.

### Data isolation

- Migration `native-migrations/0005_private_topic_isolation.sql` adds `message_thread_id` to owner/public conversation history, tasks, encrypted memories and reminders. Legacy records retain `message_thread_id = 0`, which is the default conversation.
- AI context reads/writes, duplicate-response replay, Rich Messages, streaming drafts, Widgets, polls, profile/statistics, archive search, history clear, tasks, memories and reminders preserve the current private topic.
- Scheduled reminders are delivered back to their originating topic.
- Owner data remains scoped under `owner_scope`; public users remain scoped under their own `user:<telegram_user_id>` scope. A thread ID never replaces user/owner authorization.
- Migration `native-migrations/0006_topic_delete_confirmation.sql` adds a short-lived, one-time confirmation table. Only a SHA-256 token hash is stored; the proof is bound to the user/owner scope, chat ID and topic ID, expires after five minutes, and is atomically consumed.

### Owner controls and Topic lifecycle

- `/topics status` reads the real `BotFullInfo` state and verifies the native D1 schema.
- `/topics on` enables Topic Mode and user-created topics only after both migrations are present; it reads back Telegram settings.
- `/topics sidebar on` requires Topic Mode and the full schema; Sidebar is not enabled automatically.
- `/topics off` disables Topic Mode, user-created topics and Sidebar without deleting the local data.
- `/topic create TITLE`, `/topic rename ID | TITLE` and `/topic link ID` use Telegram's native Topic methods.
- `/topic delete preview ID` creates a five-minute, single-use confirmation proof. `/topic delete confirm ID TOKEN` consumes it before calling `deleteForumTopic`; cleanup is scoped to the same topic and user/owner. Topic lifecycle commands must be issued from the root private bot chat, not from the topic being deleted.

### Release gates

1. Apply native D1 migrations 0001–0008 to a dedicated development database using the native Worker config whose D1 binding uses `migrations_dir: "native-migrations"`.
2. Verify the migration list and run the test-bot round trip for separate topics, replies, tasks, memories, reminders, create/rename/link and delete preview/confirm. Verify stopped draft events cancel only the matching chat/topic/draft and never persist partial text.
3. Confirm `/topics status` reports schema ready and Telegram's Topic Mode state accurately.
4. Enable Topic Mode on the isolated test bot with `/topics on`; only then opt into Sidebar with `/topics sidebar on`.
5. Only after the isolated test passes may a separately approved production D1 migration, Worker deployment and Telegram setting change be considered.

Current branch status: migration files 0005–0008 are committed and tested in SQLite, but have **not** been applied to any live D1 database. No Telegram Topic Mode or Sidebar setting was changed. Sidebar remains off.

## 6. Capability lifecycle and release gates

A Telegram feature is **not complete** because a method name appears in a menu or catalogue. It must pass all of these gates:

1. Typed API adapter and request/response validation.
2. Update subscription or Bot Settings configuration, where applicable.
3. Authentication, authorization and chat/user/thread scope checks.
4. Size, timeout, rate-limit and retry boundaries.
5. Unit tests, Worker integration tests and negative authorization tests.
6. Documentation, operator diagnostics and observable failure state.
7. Test-bot acceptance on an isolated bot and isolated database.
8. Production migration, deployment and Telegram round-trip, each recorded separately.

No production Worker deployment, D1 migration, live webhook change, secret update or Telegram user-facing acceptance is claimed by this branch.

## 7. Recommended sequence

- **P0 — Current branch:** Rich Buttons, callback Ephemeral replies, Guest Mode and CI.
- **P1 — Bot settings read-back:** expose BotFullInfo and owner-only status for inline mode, Guest Mode, callback mode and sidebar settings without changing unrelated permissions.
- **P2 — Topics isolation:** implemented and tested on this branch with native migrations 0005/0006, thread-scoped persistence, productivity delivery, lifecycle commands and one-time deletion proofs. Still requires isolated D1/test-bot acceptance before settings activation or any production rollout.
- **P3 — Rich block completion:** typed RichBlock builders, document/media blocks, stop-generation controls and rendering fixtures.
- **P4 — Extended Telegram interactions:** shared widgets, widget editing, Live Photo, media polls, reaction/Community events, Business lifecycle and gift metadata.
- **P5 — Mini Apps and release:** complete product dashboard, accessible permissions, test-bot acceptance and separately approved production deployment.

The existing 60-item EL_AI capability catalogue remains the canonical product backlog. This API matrix is a versioned upstream-compatibility register and does not inflate the product feature count.
