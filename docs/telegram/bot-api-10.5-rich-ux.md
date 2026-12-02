# Telegram Rich UX and Bot API feature matrix

This release upgrades the existing Telegram native Worker presentation layer; it does not create a second bot or replace the Cloudflare D1 runtime.

## Implemented in this release

- Telegram Widgets (Bot API 10.4): private-chat-only interactive dashboard sent by /start and /menu. Buttons send short allowlisted widget queries to the bot; the server answers with viewer-scoped profile, statistics, privacy status, tool index and help.
- Rich Messages (Bot API 10.1/10.2): structured profile cards, activity tables, expandable search results, group/channel reports and sticker-pack reports. Rich HTML escapes user-supplied values and falls back to plain text when unavailable.
- Rich navigation: inline keyboard buttons on Rich reports return to the dashboard, profile, statistics or tools. Callback queries are accepted only from the user's own private chat.
- AI streaming drafts: Workers AI is called with stream:true; partial text can be sent with sendRichMessageDraft. The final answer is separately persisted with sendRichMessage.
- Bot API 10.5 inline settings: on first dashboard launch, the Worker requests supports_inline_queries and a Persian placeholder through setMySettings. Existing callback mode, privacy mode and group permissions are left untouched.
- Existing inline mode remains available. Widget queries are received by the same webhook and are authorized against the authenticated private-chat sender.
- Private archive: history remains opt-in for public users; per-user encrypted scopes are never merged. Owner Hub/EL_AGENT functions remain owner-only.
- Group reporting: aggregate member/admin counts are only returned after Telegram confirms both the bot and the requesting user are administrators.

## Telegram version support and release constraints

The current official Bot API changelog lists 10.5 (22 November 2026). This release uses the 10.1, 10.2, 10.3, 10.4 and limited 10.5 settings capabilities. Rich HTML uses supported tags for headings, paragraphs, tables, details, footer and blockquote.

Telegram Widgets are currently available in production only in private chats with the bot. Group, inline-widget and shared-widget variants are test-server-only according to Telegram's Widget documentation. This Worker therefore sends widgets only to private chats and does not add shared widget state or group widgets.

## 10.5 settings and private topics

Bot API 10.5 adds setMySettings for bot settings such as inline mode, privacy mode, joining groups, private-chat topic mode and callback-query mode. This release enables only inline queries and a Persian placeholder. It does not silently disable privacy mode or change group membership settings.

Private-chat topic isolation is implemented on the current feature branch and is gated by native D1 migrations 0005 and 0006. Migration 0005 adds message_thread_id to private/public conversation history, tasks, encrypted memory and reminders; legacy rows remain in the default topic 0. Migration 0006 adds short-lived, one-time deletion proofs bound to the user/owner scope, chat and exact topic. AI context, Rich replies, streaming drafts, Widgets, tasks, memory, history search/clear and reminders preserve the originating topic. Scheduled reminders return to that same topic.

The owner controls Topic Mode with /topics status|on|off|sidebar on|off. The lifecycle adapter supports /topic create, rename, link, and delete preview/confirm. Deletion requires a five-minute single-use token whose SHA-256 hash is stored in D1; a direct confirm command without a valid preview token is rejected. Topic lifecycle commands must be issued from the root private bot chat, not from the topic being deleted.

This is still a branch implementation, not a production activation. Both native migrations must be applied and verified on a dedicated test D1 database before /topics on can pass its schema gate. Topic Sidebar remains off until the owner explicitly runs /topics sidebar on after the test-bot acceptance. No production D1 migration or Telegram setting change has been performed.

Guest mode and group privacy-mode changes are opt-in configuration changes; they are not automatically enabled. This avoids silently broadening what messages the bot can receive.

## Limits

- Widget HTML is a self-contained document with no external network requests. Telegram requires at most 32 KB source HTML and 4 KB compressed HTML.
- Widget requests contain only an allowlisted action string and the server derives viewer identity from Telegram's authenticated update.
- Widget query answers are limited to 1024 bytes and returned within Telegram's 15-second deadline.
- sendRichMessageDraft is temporary; a final sendRichMessage is sent if generation completes normally.
- Stoppable drafts set `can_stop: true` and `keep_on_stop: true`. The webhook subscribes to `stopped_message_generation`; the native Worker matches the stop event to the active chat, topic, user/owner scope and draft ID, cancels the stream reader, and displays any partial result as explicitly stopped without persisting it as a completed conversation turn.
- Native D1 migration `0007_generation_stop_controls.sql` stores active generation controls with a 5-minute expiry; it must be applied before deploying this source version. Tests cover matching, topic isolation, stopping, and stale-control cleanup.
- The Bot API does not expose account creation dates, a complete historical archive of group messages, reverse phone identity lookup or personal historical usernames.