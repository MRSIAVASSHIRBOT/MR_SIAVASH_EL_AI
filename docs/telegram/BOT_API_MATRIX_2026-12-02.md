# Telegram Bot API and Mini Apps capability matrix — 2026-12-02

**Review date:** 2026-12-02  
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
| `callback_query_mode` | Not integrated | Main handles normal callback queries. The selectable `default`, `auto`, and `inline` modes need explicit settings UX and inline-message callback tests. |
| Callback queries with `inline_message_id` | Not integrated | Existing navigation assumes a private-chat message callback. Inline-message callbacks need their own authorization and routing contract. |
| `has_topic_sidebar` / private topic sidebar | Deferred | Requires message-thread-scoped conversations, memory, tasks, reminders, quota and export boundaries before activation. |
| `BotFullInfo` / expanded `getMe` information | Partial | Existing code uses bot identity and basic settings. Full read-back of active usernames, inline placeholder, location requirement and topic-sidebar state is not yet a complete settings screen. |
| `active_usernames` and inline placeholder | Not integrated as a UI | Can be surfaced through a read-only bot profile/settings report. |
| Owner invite link for up to 10 people and `WriteAccessAllowed.inviter` | Not integrated | Requires invite-flow state, consent-aware onboarding and owner-visible audit. Telegram's native invitation facility remains available independently. |
| Expandable quotation blocks containing arbitrary blocks | Partial | Existing rich HTML uses a limited supported subset; full arbitrary nested block rendering is not implemented. |

### Bot API 10.4 — 2026-11-09

| API change | EL_AI status | Notes / acceptance |
|---|---|---|
| `sendWidget` / HTML Widget | Implemented in main | The native Cloudflare runtime sends the private dashboard Widget. Production widgets are private-chat-only and protected from forwarding. |
| `WidgetQuery` / `answerWidgetQuery` | Implemented in main | Allowlisted actions are authenticated against the invoking viewer; public users do not read owner history. |
| Shared Widgets / `sendSharedWidget` | Not integrated | Requires shared-widget ownership, query authorization, data editing and visibility tests. |
| `SharedWidgetQuery` | Not integrated | Forwarded/shared-widget queries need a separate handler and must not reuse owner-private data scopes. |
| `editMessageWidgetData` / `editSharedWidgetData` | Not integrated | Requires versioned widget state and owner/viewer access rules. |
| Widget TON wallet card, signed data and transaction notifications | Not integrated | Read-only display of Telegram-provided fields may be evaluated separately. Wallet signing, transfer, or payment execution is outside this rollout. |
| Ephemeral replies to callbacks from any supported chat | Partial / implemented for Rich navigation | The new branch sends Rich-navigation responses with `ephemeral_message_parameters.callback_query_id`. Media-specific ephemeral responses are not yet wired. |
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
| `can_stop`, `keep_on_stop`, and `stopped_message_generation` | Not integrated | Current streaming drafts send partial/final responses, but stop-generation control and stop-event recovery are not wired. |
| Disabled inline buttons and `force_reply` additions | Not integrated | Add only where a specific workflow needs them; ordinary reply markup already exists. |
| `can_send_welcome_messages` | Not integrated | Group welcome feature must check the bot's actual admin right before sending. |
| Community-chat join event | Not integrated | Community lifecycle handlers and aggregate-only reporting remain pending. |

### Bot API 10.2 — 2026-07-14

| API change | EL_AI status | Notes / acceptance |
|---|---|---|
| Rich message media and full block formatting | Partial | Existing presentation uses Rich HTML with headings, tables, details, footer and blockquote. It does not yet support the complete InputRichBlock vocabulary. |
| Paragraph, section heading, preformatted, footer, divider, math, anchor, list, quotation, pull-quotation, collage, slideshow, table, details, map, animation, audio, photo, video, voice-note and thinking blocks | Partial / not integrated | Each block needs safe typed builders, size limits, content escaping and golden rendering tests. |
| Explicit rich-message media and voice-note input | Not integrated | Existing media path is separate from the Rich Message block renderer. |
| Ephemeral replies to a specific receiver | Partial | Callback-only ephemeral text response is on branch; other media and direct receiver workflows remain pending. |
| Ephemeral message edits and deletion | Not integrated | Requires per-message expiry and owner/viewer binding tests. |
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
| Poll media, poll-option media and quiz explanation media | Partial | Native polls/quizzes already exist; media inputs and results are not connected to the poll pipeline. |
| Location, venue and sticker media inside polls | Not integrated | Requires media validation and size/type limits. |
| Live Photos and paid Live Photo media | Not integrated | Existing image/video utilities are not equivalent to Telegram Live Photo support. |
| Business bots managing user accounts | Partial / limited | A guarded Business reply adapter exists; broad account-management features are not part of the current EL_AI contract. |
| Bot-to-bot communication | Not integrated | Requires explicit bot allowlists, bounded message contracts and loop prevention. |
| Managed-bot access settings | Not integrated | Must remain a separately authorized owner operation, not a general-purpose control surface. |

## 3. Telegram Mini Apps — separate from Bot API methods

Mini App capabilities are a second integration layer. They must not be described as Bot API methods.

| Mini App capability | EL_AI status | Notes |
|---|---|---|
| Full-screen mode | Not generally integrated | The spatial-audio workbench is a focused Mini App, not a full platform dashboard. |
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
1. Native Rich Message buttons on dashboard fallback and structured profile, statistics, search, group and sticker reports.
2. Ephemeral callback replies for those navigation actions, with text fallback.
3. Guest update validation and a stateless Guest Mode answer path via `answerGuestQuery`.
4. Owner-only `/guest on|off|status`, with webhook URL read-back and additive `guest_message` subscription. Existing updates are preserved with `drop_pending_updates: false`.
5. Per-user and global rate limits for Guest Mode. Guest prompts are not persisted; the private owner archive is not read.
6. Owner-only `/botsettings` reads Bot API 10.5 `BotFullInfo` through `getMe` and reports the bot's active settings without mutating them.
7. Owner-only `/giftinfo UNIQUE_GIFT_NAME` calls `getUniqueGift` and displays bounded public metadata, excluding resale-price and transfer actions.

The Guest implementation deliberately does not inherit owner commands, owner memory, tasks, local-agent controls, HUB access or private sessions. It does not change group privacy mode or membership settings.

## 5. Private topics and Topic Sidebar dependency

Topic Sidebar is not safe to activate merely by setting `has_topic_sidebar`. The current private archive and several task/reminder flows are scoped at user/owner level. Before enabling topics, the data model must include a stable scope for:

- Telegram user ID;
- `message_thread_id`;
- conversation/session identifier;
- private archive and retention preference;
- tasks, reminders, notes and export/restore scope.

Required rollout:
1. Add additive D1 migrations and thread-scoped repository methods.
2. Ensure old non-topic conversations map to a single default thread without merging with other users.
3. Add positive and negative cross-topic isolation tests.
4. Add per-topic retention, clear/delete and export semantics.
5. Only then expose `has_topics_enabled`, `allows_users_to_create_topics` and `has_topic_sidebar` as owner-controlled settings.

Until those gates pass, Topic Sidebar stays off.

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
- **P2 — Topics isolation:** schema and data migration, session/thread scope and negative tests; only then enable Topic Sidebar.
- **P3 — Rich block completion:** typed RichBlock builders, document/media blocks, stop-generation controls and rendering fixtures.
- **P4 — Extended Telegram interactions:** shared widgets, widget editing, Live Photo, media polls, reaction/Community events, Business lifecycle and gift metadata.
- **P5 — Mini Apps and release:** complete product dashboard, accessible permissions, test-bot acceptance and separately approved production deployment.

The existing 60-item EL_AI capability catalogue remains the canonical product backlog. This API matrix is a versioned upstream-compatibility register and does not inflate the product feature count.
