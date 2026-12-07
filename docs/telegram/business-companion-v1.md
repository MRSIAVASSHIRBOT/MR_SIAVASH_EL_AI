# Telegram Business Companion v1

**Runtime:** Cloudflare-native EL_AI Worker  
**Scope:** owner-authorized Telegram Business connections only

## Included capabilities

- /bizstatus reports the latest registered Business connection state and the permission flags relevant to the companion.
- /bizafk set TEXT stores an encrypted owner-written away response. /bizafk on enables it and /bizafk off disables it. It is off by default.
- Automatic replies apply only to incoming private Business messages on a currently enabled connection with both can_read_messages and can_reply. The Worker re-fetches the exact connection through getBusinessConnection before considering a reply.
- A per-connection, per-customer cooldown is enforced (four hours by default). Only a keyed HMAC-SHA-256 customer-chat digest, update ID, timestamp and delivery outcome are stored. Customer message text, captions, media and raw updates are not stored or passed to the owner assistant.
- /bizbio TEXT and /bizbio reset update the connected Business profile bio only with can_edit_bio.
- /bizname FIRST | LAST updates the connected Business profile name only with can_edit_name. The command requires exactly one active connection carrying that permission.

## Trust boundaries

Business customers remain separate from the bot owner. Their messages are never parsed as EL_AI commands, never gain Hub scopes, owner memory, device operations, or access to owner conversations. Only private incoming Business customer updates are considered. Group chats, bots, the owner, and messages flagged as sent from the Business account are rejected.

The automatic responder uses only the explicit static text supplied by the owner. It does not invoke an AI model, browse customer history, download attachments, or send bulk messages. A network result that is ambiguous is marked delivery_unknown; the same update is not retried, to avoid duplicate replies.

## Activation and migration

The native Worker webhook subscribes to the four Telegram Business update types after this code is deployed. The away reply remains off until the owner runs /bizafk on. Apply native-migrations/0010_telegram_business.sql to the native D1 database before deploying this revision. Do not apply it to the legacy file-bridge D1 database.

This implementation branch does not modify a production webhook, D1 database, Worker variable, secret, or deployment. Production activation requires the normal reviewed merge/deployment path and a successful native D1 migration first. Existing Business connections may need a new inbound message after webhook subscription so the Worker can refresh the latest connection snapshot.

## Owner commands

- /bizstatus
- /bizafk
- /bizafk set TEXT
- /bizafk on
- /bizafk off
- /bizbio TEXT
- /bizbio reset
- /bizname FIRST | LAST

Telegram Bot API authority: getBusinessConnection, sendMessage with business_connection_id, setBusinessAccountBio, and setBusinessAccountName. Every profile edit and automatic reply checks the corresponding current Business right before calling Telegram.
