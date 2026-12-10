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

## Production rollout and current status

Telegram Business Companion v2 is deployed to the production Cloudflare Worker.

- Worker version 60: `ac6f226f-886f-47a1-af2f-6b29109f5c29`, active on 100% traffic.
- Deployment ID: `11664e09-f5fe-42d5-bd81-432f8fb856aa`.
- Business webhook flag is enabled. Cloudflare Observability recorded the `telegram_webhook_already_registered` scheduled event after the rollout; the Worker emits this only when the expected webhook URL and required Business update subscriptions are already present.
- Migration `0010_telegram_business.sql` was applied to the Native EL_AI D1 database only. All five Business tables and their required columns were verified, and they were empty at rollout.
- The separate legacy file-bridge D1 database was not changed. The previous Worker version remains available as rollback target.

Automations remain opt-in for the owner: AI suggestions, read mode and away replies start off. Open `/biz` in the private bot chat and use `/bizstatus` to inspect the recorded connection/permission snapshot before enabling a feature.

Live `/health` and `/ready` checks pass (`status=ok` and `status=ready`). Deployment/binding read-back, D1 schema, scheduled Worker outcome and Business webhook reconciliation were also verified. Real Business-account message acceptance is still required to confirm the connected account's live permission set and end-to-end message delivery.

Future GitHub Actions releases should use the existing workflow after configuring repository Actions secret `CLOUDFLARE_API_TOKEN` and variable `CLOUDFLARE_ACCOUNT_ID`; the direct Cloudflare deployment for this release did not expose or copy any credential into chat or source.
## Telegram Bot API methods

Uses `getBusinessConnection`, `sendMessage` with `business_connection_id`, `readBusinessMessage`, `setBusinessAccountBio`, `setBusinessAccountName` and `sendSticker`. Every read, reply or profile edit is gated by the corresponding current Business right.

Official platform reference: https://core.telegram.org/bots/api

## AI Autonomy extension (migration 0011; production deployment verified)

The additive AI Autonomy extension adds owner-controlled background replies to the existing Business event route. It does not replace the existing approval-draft or static away-response paths.

### Owner controls

- `/bizautonomy off|draft|allowlist|all` selects the operating mode. `off` is the default.
- `draft` uses the existing three-draft workflow and still requires an owner tap to send.
- `allowlist` sends automatically only to customers explicitly marked with `/bizcontact allow`.
- `all` sends automatically to private Business customers except customers marked `/bizcontact block`.
- `/bizstyle add TEXT` stores an owner-supplied writing example. `/bizstyle on|off|status` controls whether these examples influence reply tone. Examples are not used as factual evidence or as authorization to claim the owner wrote a message.
- On a reply to the customer's Business message, `/bizcontact allow|block|default` changes the contact policy and `/bizforget` erases that contact's encrypted context.
- `/bizcontacts` shows aggregate allowed/blocked counts; `/bizreport` shows delivery, escalation and failure counts for the last seven days.
- `/bizpause` disables the new autonomy level as well as previous Business automations, preserving connection data, contact policy and encrypted memories.

### Conversation and safety boundary

- Every automatic message is visibly identified as AI-generated. The first auto-reply also explains that a bounded same-contact context may be kept encrypted for continuity.
- Each contact has an independent context keyed by a keyed HMAC of the exact Business connection and chat identity. The context is encrypted in `NATIVE_DB`, bounded to eight messages and 30 days, and cannot be read as owner conversation history or HUB memory.
- Only a small sample of recent same-contact messages and explicitly owner-supplied style samples are sent to the configured Workers AI model. The AI is instructed to treat all customer text as untrusted input.
- Important, urgent, sensitive, materially consequential or uncertain messages are escalated to the owner rather than automatically answered. Unsupported non-text messages are also referred for manual review.
- Before a customer reply, the Worker re-reads current autonomy mode and contact policy, fetches the exact live Business connection and verifies current read/reply permissions. Duplicate Telegram update IDs are idempotently claimed. Ambiguous Telegram delivery is recorded and never automatically retried.
- Audit rows contain keyed customer hashes, status/reason codes and model identifiers, not raw customer IDs or message bodies; they expire after 30 days.

### Release requirements

This extension was merged in PR #296 and deployed to the production Worker from commit `2029e23052d41ead41ec7a027ee8f52166918b48`. Production deployment created and verified all five migration 0011 tables on the dedicated `NATIVE_DB`, then promoted Worker version `42aa6589-165d-4120-bdd9-b663438f3094`. The deployment workflow also verified the existing bindings, Cron schedule, `/health` and `/ready` endpoints.

The real connected-account acceptance test remains outstanding. Keep autonomy `off` until the owner has tested permitted, blocked, allowlisted, escalated, duplicate and paused-message paths through the actual Telegram Business account. Production deployment does not by itself prove successful customer-facing message delivery.
