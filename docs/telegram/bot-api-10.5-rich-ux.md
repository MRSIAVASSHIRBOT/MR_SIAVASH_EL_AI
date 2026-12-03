# Telegram Rich UX and Bot API feature matrix

This branch extends the existing Cloudflare native Telegram Worker. It does not create a second bot or replace the existing D1 runtime.

## Telegram version support

The official Bot API changelog available on 2026-12-02 lists **Bot API 10.5, released 2026-11-22**, as the latest release. This branch integrates selected Bot API 10.3–10.5 capabilities and a separate Telegram Mini App workspace. It does not claim that every method or every Rich Block type in those releases is complete.

Official references:
- https://core.telegram.org/bots/api
- https://core.telegram.org/bots/widgets
- https://core.telegram.org/bots/webapps

## Implemented on this branch

### Widgets and Shared Widgets

- `/start` and `/menu` send the existing private interactive dashboard Widget.
- Private `widget_query` updates are bound to the authenticated Telegram sender and the sender's own private chat. The Worker answers requests with or without a data field; unknown or empty actions receive a bounded fallback response.
- Owner-only `/sharedwidget create`, `/sharedwidget send <widget_id>`, and `/sharedwidget data <widget_id> | <public text>` use `sendWidget(is_shared=true)`, `sendSharedWidget`, and `editSharedWidgetData`.
- `shared_widget_query` is handled separately from a normal private `widget_query`. The forwarded query has no private chat/message context, so the handler is stateless and never reads owner or public-user conversation archives.
- Only simple `data` query actions are interpreted. `sign_data` and `sent_transaction` queries receive an explicit unsupported response. This bot does not request wallet signatures, process wallet transaction notifications as permissions, or initiate transfers.
- `editNativeWidgetData` provides per-message `chat_data`/`public_data` updates for chat-message and inline-message targets. Shared public data uses the dedicated `editSharedWidgetData` method.

### Rich Messages and callback navigation

- Structured profile, statistics, search, group/channel and sticker-pack reports use the current Rich HTML presentation layer, with bounded output and a plain-text fallback.
- Rich navigation callbacks are authenticated against the user who pressed the button. Inline-message callbacks use `inline_message_id` rather than inventing a chat ID.
- Owner-only `/callbackmode status|default|auto|inline` reads the current Bot API 10.5 callback mode, changes only that setting when requested, and verifies the result with a fresh `getMe` read-back.
- Owner-only `/botsettings` is a read-only `BotFullInfo` report. It does not silently change callback mode, group permissions, privacy mode, topic mode or membership settings.
- Owner-only `/botinvite` reads the canonical bot username from `getMe` and displays Telegram's official `https://t.me/botinvite/<bot_username>` link. The owner must open the link and select invitees; the command does not invite anyone automatically. Telegram permits up to 10 invitees per use of this link.
- Owner-only `/inviteaudit` reports the latest accepted owner-invitation events. Native D1 migration `0008_bot_invite_audit.sql` stores only the Telegram update ID, invited user ID, private chat ID, matched inviter ID and timestamp; duplicate updates are ignored. Names, message bodies and Web App payloads are not stored, and the bot sends no automatic welcome message.

### Ephemeral messages

- `sendNativeEphemeralMedia` supports callback-query replies and receiver-targeted ephemeral messages for photo, video, animation, audio, document, sticker, voice, video note, Live Photo, location, venue and contact.
- Media parameters are validated per Bot API method. Unsupported caption, spoiler, dimension, duration, audio metadata, document and location fields are rejected instead of being sent to unrelated methods.
- Location messages enforce Telegram's ephemeral `live_period=0` requirement.
- Edit helpers cover text, Rich Message content, media, caption and reply markup; deletion and inline-message reply-markup editing are also exposed.
- These are typed source helpers, not a claim that the real Telegram ephemeral delivery lifecycle has passed test-bot acceptance. File inputs in these helpers currently use existing Telegram file IDs; this path does not upload arbitrary local files.

### Poll media and quizzes

- Existing `/poll` and `/quiz` commands remain supported.
- Owner-only `/pollmedia JSON` and `/quizmedia JSON` accept structured poll definitions, including media-bearing `InputPollOption` values, poll-level media, quiz explanation media, optional descriptions, supported formatting fields and `correct_option_ids`.
- Supported option media types are validated separately from poll-level media types. File IDs, URLs, coordinates, venue fields, entity counts, text lengths, answer indices and close times are bounded.
- The parser follows the official **1–12 option** range. Poll submission keeps an idempotency digest in native D1 migration `0003_native_poll_deliveries.sql`; ambiguous delivery is not automatically repeated.
- These source-level payload tests do not replace a real Telegram test-bot send/receive acceptance.

### Personal Telegram Mini App workspace

- `/app` sends a Telegram keyboard button that opens the Worker page at `/miniapp`.
- The page is a Persian workspace shell with profile display and shortcuts for `/me`, `/stats`, `/tasks`, `/memory`, `/history` and `/help`.
- The browser submits Telegram's signed `initData` to `POST /miniapp/session`. The Worker verifies the HMAC using the bot token, validates `auth_date`, rejects duplicate fields and malformed users, and returns only the validated viewer identity and role.
- The UI does not use `initDataUnsafe`, browser-supplied user IDs as authorization, or local/session storage. It uses `Telegram.WebApp.sendData` to send selected command shortcuts back through Telegram; the Worker then applies the normal private-chat and command authorization path.
- `TELEGRAM_MINI_APP_URL` is an optional non-secret HTTPS URL override. When absent, the launch URL is derived from the configured `TELEGRAM_WEBHOOK_URL` origin and `/miniapp`.
- This is a working launch/authentication/navigation foundation, not yet a full visual replacement for every bot workflow. It still needs domain configuration, real test-bot acceptance and UI review.

### Guest Mode, inline mode and streaming

- Guest Mode is separately opt-in through owner-only `/guest on|off|status`. Guest requests are stateless, bounded by per-user and global limits, and do not inherit owner memory, tasks, Hub or local-agent access.
- Inline queries remain available. Inline query results are personal and uncached.
- Rich streaming drafts can be stopped through `stopped_message_generation`; the active control is scoped by user/owner, chat, topic and draft ID. Partial output is not saved as a completed conversation turn.

## Production and test-server boundaries

Telegram's current documentation states:
- Production HTML Widgets can be sent only in private chats with the bot; they are protected from forwarding.
- Group widgets, inline-query widgets and forwarded Shared Widget queries are currently test-server-only.
- Shared Widget queries can represent plain data, signed wallet data or a transaction notification. EL_AI only processes the plain data type.
- Widget source HTML must remain within Telegram's source and compressed-size limits. Query responses must be bounded and returned within Telegram's response deadline.

Accordingly, `/sharedwidget create` is intended to create a shareable Widget in the private bot chat, and `/sharedwidget send` resends a stored shared Widget in a private chat. Forwarded-query behaviour must be exercised on Telegram's test server; it must not be advertised as a production capability.

## Private Topics, migrations and opt-in settings

Private-topic data isolation is implemented behind native D1 migrations 0005 and 0006, stoppable generation requires migration 0007, and the owner-invite audit requires migration 0008. AI context, Rich replies, Widgets, tasks, encrypted memory, history and reminders retain the originating `message_thread_id`. Scheduled reminders return to the originating topic.

The owner controls Topic Mode with `/topics status|on|off|sidebar on|off`. Topic lifecycle commands support create, rename, link, and delete preview/confirm. Deletion requires a five-minute, single-use token bound to the user/owner scope, private chat and exact topic.

The production database, production Worker and live Telegram bot settings remain unchanged. Apply and verify migrations 0001–0008 on a dedicated test D1 database before deploying this source version. Topic Mode, Sidebar, Guest Mode and other visibility-widening settings are not automatically enabled.

## Test coverage and remaining release gates

Run the local Worker suites from `cloudflare/telegram-edge`:

```bash
npm test
```

The suites cover payload normalization, private/shared query authorization, empty-widget query responses, media poll idempotency, ephemeral parameter validation, Mini App HMAC and Worker HTTP routes. They mock the Telegram HTTP boundary. They do **not** prove successful message delivery by a real Telegram bot, production D1 migration state, production Cloudflare deployment, or a full user-interface acceptance pass.

The branch is not production-active. Do not mark the release complete until the current branch's Worker tests and general CI both pass, dedicated test-bot checks pass, the correct D1 migrations are applied to a dedicated test database, and a separately reviewed deployment is completed.

## Known API and product limits

- The Bot API does not expose account creation dates, a complete historical archive of group messages, reverse phone identity lookup or personal historical usernames.
- The current Rich HTML renderer is a safe supported subset, not a complete implementation of every nested Rich Block type in the Bot API.
- Shared Widget `sign_data` and `sent_transaction` are acknowledged with an explicit unsupported response; no wallet interaction is enabled.
- Mini App shortcuts currently route to bot commands; workflows requiring a rich native interface still need dedicated Mini App screens and end-to-end testing.
