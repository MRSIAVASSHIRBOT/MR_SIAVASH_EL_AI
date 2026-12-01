# Telegram Inline Mode v1

Status: implemented in the EL_AI runtime; BotFather activation is still required.

## What it does

Typing `@<bot_username> some text` in a Telegram chat asks the bot for inline results. The bot returns two article results:

- **Send text:** inserts the trimmed query text.
- **Send as quote:** inserts the same text surrounded by Persian quotation marks.

An empty query returns a short Persian usage hint. Results are personal (`is_personal=true`) and use `cache_time=0`; the bot does not read private conversation history, profile fields, location, or other chat messages to produce them.

## Enable the Telegram setting

In Telegram, open the official `@BotFather` conversation for the bot and run:

1. `/setinline`
2. Select the intended bot.
3. Set a short placeholder, for example: `متن موردنظر را برای ارسال در گفتگو وارد کنید…`

The username is determined by Telegram and is not hard-coded in this repository. After BotFather confirms the setting, use `@<bot_username> سلام دنیا` in a test chat and select either result.

## Runtime paths

- **Local polling:** EL_AI subscribes to `inline_query` updates with `getUpdates` and answers them through `answerInlineQuery`.
- **Cloudflare Webhook:** the EL_AI Worker dispatches inline updates to the same bounded result builder and returns the answer through the Telegram Bot API.
- **Supporting repository:** EL_IR_BOT contains only the versioned normalizer/schema for compatibility and parity tests. It does not create a second polling or webhook consumer.

## Verification

Python unit tests cover update parsing, API payload validation, access policy, result construction, and catalogue status. Cloudflare Node tests cover the webhook-native inline flow and verify that no conversation history is read or written.

This feature is code-complete only after its CI checks pass. Live behavior additionally requires the BotFather setting and a controlled smoke test with the actual bot.
