# Telegram privacy-aware tools

This capability slice extends the existing Cloudflare-native EL_AI runtime. It does not create a second bot, database or transport.

## Owner commands

- /menu: show the persistent command keyboard in the owner's private chat.
- /me or /user: show the current sender's own Telegram profile fields and statistics from the private conversation archive stored by EL_AI.
- /stats: show counts and first/last timestamps for the same EL_AI archive.
- /search QUERY: search at most 500 recent encrypted records from the owner's private conversation with this bot and return at most six excerpts.
- /gpinfo @GROUP or /gpinfo -100...: report a group's or channel's title, type, member count and administrator count only after both the bot account and owner account are confirmed as administrators.
- /uchk @PUBLIC_GROUP_OR_CHANNEL: resolve current public group/channel metadata with getChat; user accounts and historical usernames are not queried.
- /number +E164: validate only the phone-number string's E.164 shape. No subscriber lookup, ownership inference, geolocation or active-number check occurs.
- /sticker: send a sticker directly to the bot, or run /sticker PACK_NAME to look up a public sticker set. The Worker shows bounded sticker dimensions, emoji, format and current public set title/count; it does not claim to know the pack creator.

The command menu is owner-only. Public users cannot call owner commands. The native Worker handles private-chat conversations and a separate narrow group-only /intel workflow. Ordinary group messages are never sent to the AI or private archive; interaction metrics require administrator activation and explicit consent from both people in each reply.

## Data boundaries

/me does not claim to know the account creation date, global message count, contacts or memberships. Its counts are derived from encrypted messages EL_AI itself stored for the owner. /search queries only those same records, subject to the existing 30-day retention policy and a 500-record search cap. It cannot search past Telegram group messages because the Bot API does not provide an unrestricted historical message archive.

 /gpinfo reads only aggregate chat metadata. It calls getMe, then getChatMember for both the bot and owner, and refuses the member/admin counters unless both are administrators. It never sends member or administrator identity lists to the user.

 /uchk is intentionally limited to current public groups and channels. It does not reveal prior names, identify private accounts or perform reverse lookups. /number is formatting-only. /sticker omits Telegram file identifiers and does not infer a creator.

All Telegram API calls use a fixed method allowlist, bounded timeout, POST requests and redirect rejection. API errors are reduced to generic messages rather than exposing response bodies or tokens.

## Verification

The native Worker unit tests exercise owner/public routing, profile aggregation, bounded archive search, admin-gated group counts, syntax-only phone validation, sticker metadata redaction and owner-only menu delivery.


## Consent-based group interaction metrics

- /intel enable and /intel disable: group administrators only; both the invoking account and bot must be administrators.
- /intel consent on|off|status: each person manages only their own consent. Opt-out deletes all counters that involve that person's group-scoped pseudonym.
- /intel graph: an administrator-only, private-DM report; at least five consenting members are required. The SVG or text fallback goes only to the requesting administrator's private bot chat. The group receives a generic notice without counts or edges; if the private chat is not available, no report data is posted in the group. The report uses random aliases and directed reply counters only.
- The Worker never fetches historical group messages or enumerates participants. It stores per-group HMAC pseudonyms, interaction counts and timestamps, for a 14-day edge-retention window. The HMAC key is derived per group from the existing encryption master secret with HKDF-SHA-256 and a distinct group-specific context; the master key is not used directly for HMAC. No message bodies, names, usernames, phone numbers or raw participant IDs are persisted.
- The feature observes only messages Telegram actually delivers to the admin bot; coverage can be incomplete. It is not a people-search, phone lookup or cross-group profiling tool.
