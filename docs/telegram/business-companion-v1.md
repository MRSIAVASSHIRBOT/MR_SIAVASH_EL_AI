# Telegram Business Companion v2

**Runtime:** Cloudflare-native EL_AI Worker  
**Scope:** owner-authorized Telegram Business connections only

## Delivered capabilities

- `/biz` opens the owner-only inline control panel and shows the current states of AI suggestions, automatic read mode and the away responder.
- `/bizpause` disables AI suggestions, the away responder and automatic read mode in one owner-authorized emergency stop. It preserves Business connections and saved quick replies; each feature must be re-enabled separately.
- `/bizstatus` reports the latest registered connection and the rights relevant to EL_AI.
- `/bizassist on|off` enables three Persian reply drafts (friendly, professional and short) for new customer text/caption updates. Drafts are sent only to the owner's private bot chat. The owner must select one of the inline approval buttons before a Business reply is sent.
- AI suggestion drafts expire after ten minutes, are stored encrypted and are single-use. The Worker re-fetches the exact Business connection and re-checks `can_reply` at approval time. Failed/ambiguous delivery is quarantined as `delivery_unknown` and is never automatically retried.
- `/bizquick add KEY | TEXT`, `/bizquick` and `/bizquick del KEY` manage up to 20 encrypted owner quick replies. On a customer message, the owner can Reply with `/bizquick KEY` to send that text as a reply to the selected message.
- `/bizreadmode on|off` enables or disables automatic marking of newly received Business messages as read, after the owner opts in and the active connection has `can_read_messages`. `/bizread` marks the specific replied-to message as read.
- `/bizafk set TEXT`, `/bizafk on` and `/bizafk off` configure an encrypted, static away response. The responder is off by default and enforces a four-hour per-customer cooldown. AI suggestion mode takes precedence over away replies so a customer never receives both for the same update.
- `/bizbio TEXT`, `/bizbio reset` and `/bizname FIRST | LAST` update the connected Business profile only after checking the matching live profile-edit permission.
- `/bizsticker` on a replied-to existing sticker re-sends that sticker through the same Business connection. It does not convert arbitrary text or images into a new sticker file in this release.
- `/bizsummarize` and `/biztranslate LANGUAGE` operate on a message the owner replied to from the connected Business account. They use Workers AI and send the summary/translation only to the owner's private bot chat; they do not send a customer reply and do not persist the customer message body.

## Owner command workflow

1. Open `/biz` in the private bot chat and inspect the feature states.
2. Confirm Telegram Business is connected and that `/bizstatus` shows the required permissions.
3. Enable `/bizassist on` to receive AI drafts. The model receives only the new customer's text/caption as untrusted input; attachments and older chat history are not loaded.
4. Open an incoming customer chat in Telegram Business. New customer messages should produce an owner-only suggestion message with three choices.
5. Select exactly one button. The Worker checks owner identity, draft expiry/status, the encrypted target identifiers and current Business rights before sending the selected reply.
6. Use `/bizquick` to maintain snippets. Reply to a customer message with `/bizquick KEY` for a deterministic saved reply.
7. Turn on `/bizreadmode on` only if you want new incoming messages marked read automatically.

## Trust boundaries and privacy

Business customers remain separate from the bot owner. Customer updates are handled in a dedicated event route; they are never parsed as EL_AI owner commands and never gain owner memory, tasks, Hub scopes, device operations, tools or access to owner conversations.

Only new private inbound messages from non-bot customers are eligible. Group messages, the owner, bots, outgoing messages and messages flagged as sent from the connected Business account are rejected. Edited and deleted message events are ignored by this feature set.

The AI prompt treats the customer message as untrusted data and requests exactly three bounded Persian suggestions. The model is not allowed to perform an external action. Raw customer text/captions are not persisted in Native D1 conversation history. The encrypted short-lived draft stores the target connection/chat/message identifiers and the generated suggestions. The owner-facing preview is delivered in Telegram as part of the approval workflow.

Connection metadata is owner-bound and contains only a whitelist of Business permission booleans. Away-reply rate limiting stores a keyed HMAC-SHA-256 digest of connection/customer identifiers plus update/timestamp/delivery metadata, not the customer chat ID or message body.

## Production rollout

The deployment workflow verifies `DB` and `NATIVE_DB` as distinct D1 bindings and applies `native-migrations/0010_telegram_business.sql` only to `NATIVE_DB`. It verifies the five Business tables before uploading the Worker. A pre-migration D1 Time Travel bookmark is recorded. The Worker version includes the explicit `TELEGRAM_BUSINESS_UPDATES_ENABLED=true` binding so the scheduled webhook reconciliation subscribes to the Business update types.

Never apply the Native Business migration to the legacy file-bridge `DB` binding. The migration is additive and idempotent. Future schema changes after 0010 require a new numbered migration.

Production webhook, D1, secret and Worker changes happen only through the reviewed main-branch deployment workflow. The away reply, AI suggestions and read mode remain off until the owner explicitly enables each feature.

## Telegram Bot API methods

Uses `getBusinessConnection`, `sendMessage` with `business_connection_id`, `readBusinessMessage`, `setBusinessAccountBio`, `setBusinessAccountName` and `sendSticker`. Every read, reply or profile edit is gated by the corresponding current Business right.

Official platform reference: https://core.telegram.org/bots/api
