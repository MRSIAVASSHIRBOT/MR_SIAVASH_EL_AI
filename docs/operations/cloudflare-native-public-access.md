# Cloudflare Native Telegram Runtime: Public Access

## Access policy

The deployed native webhook accepts Telegram private-chat messages from any real Telegram user. Group, supergroup and channel messages are ignored. The configured `ALLOWED_TELEGRAM_USER_ID` remains the owner identity; it no longer acts as a global public-user allowlist.

Public users can use `/start`, `/help`, `/status` and ordinary text messages for AI chat. All other commands are owner-only. Owner-only tasks, reminders, memory, conversation history and scheduled notifications remain scoped to the owner.

Public messages are sent to the configured Workers AI model for response generation but are not read from or written to the native conversation-history table. Public requests use a separate per-user rate-limit key. The service also has a global AI request ceiling of 60 requests per minute; each user is limited to 8 AI requests per minute.

## Database migration

`native-migrations/0002z_public_user_rate_limits.sql` expands only the `native_rate_limits.owner_scope` constraint to accept `global` and validated `user:<Telegram ID>` keys. It preserves the existing owner counter. Conversation, task, memory and reminder tables are unchanged.

Migration `0002z_public_user_rate_limits.sql` is part of the complete native chain. It has been applied to the isolated `mr-siavash-el-ai-dev` D1 database only. Do not apply it independently or target the legacy bridge or production database.

## Privacy and trust boundaries

- Public users never receive owner commands or access to owner-scoped records.
- Public chat messages are not retained in the bot's D1 conversation history.
- The model receives only the current public message, not owner history or private Hub context.
- Public group chats are not enabled.
- The webhook secret, bot token and encryption key remain unchanged.