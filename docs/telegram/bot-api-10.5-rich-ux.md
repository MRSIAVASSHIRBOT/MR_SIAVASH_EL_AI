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

## Role-aware command menu and guided dashboard

- On `/start` and `/menu`, the Worker refreshes the Telegram command menu using `setMyCommands`.
- `BotCommandScopeAllPrivateChats` exposes the public command catalogue to private-chat users.
- A narrower `BotCommandScopeChat` for the configured owner replaces that list in the owner's private chat with the combined public and owner-only catalogue.
- Command-menu names are API-safe (lowercase ASCII letters, digits and underscores). The Worker keeps `/tools-local` as a text alias and exposes `/tools_local` in the native command menu.
- The in-message Widget uses role-aware cards, a private owner panel, and short allowlisted `TelegramWidget.request()` actions. The non-Widget fallback uses Rich Message inline navigation.
- `/guide` and `/help` display the Persian usage guide, including a public guide and owner-only pages for AI, tasks/memory/reminders and tools.

The command menu is presentation, not authorization. The Worker repeats all owner/private-chat checks before dispatching each owner command. A public user can request an owner guide page but receives only the public guide.
## Telegram version support and release constraints

The current official Bot API changelog lists 10.5 (22 November 2026). This release uses the 10.1, 10.2, 10.3, 10.4 and limited 10.5 settings capabilities. Rich HTML uses supported tags for headings, paragraphs, tables, details, footer and blockquote.

Telegram Widgets are currently available in production only in private chats with the bot. Group, inline-widget and shared-widget variants are test-server-only according to Telegram's Widget documentation. This Worker therefore sends widgets only to private chats and does not add shared widget state or group widgets.

## 10.5 settings and private topics

Bot API 10.5 adds setMySettings for bot settings such as inline mode, privacy mode, joining groups, private-chat topic mode and callback-query mode. This release enables only inline queries and a Persian placeholder. It does not silently disable privacy mode, change group membership settings, enable the private-topic sidebar or alter callback-query mode.

Private-chat topics require a separate data model keyed by both Telegram user ID and message_thread_id. The current archive is per user, so enabling topics before that migration would mix unrelated conversations. A future topics release must create thread-scoped conversation, history, tasks, memories, reminders, generation controls and deletion-confirmation scopes before enabling the feature.

Guest mode and group privacy-mode changes are opt-in configuration changes; they are not automatically enabled. This avoids silently broadening what messages the bot can receive.

## Limits

- Widget HTML is a self-contained document with no external network requests. Telegram requires at most 32 KB source HTML and 4 KB compressed HTML.
- Widget requests contain only an allowlisted action string and the server derives viewer identity from Telegram's authenticated update.
- Widget query answers are limited to 1024 bytes and returned within Telegram's 15-second deadline.
- sendRichMessageDraft is temporary; the final sendRichMessage is still required.
- The Bot API does not expose account creation dates, a complete historical archive of group messages, reverse phone identity lookup or personal historical usernames.