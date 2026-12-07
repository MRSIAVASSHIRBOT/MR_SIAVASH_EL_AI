# Telegram model catalogue

## Owner command

The local Python Telegram runtime exposes:

- `/models` — list model/provider descriptors configured in the paired Hub.
- The command is available only in the owner's private command menu.
- It requires the separately granted `models:read` scope on the exact EL_AI paired client.

The Hub pairing default remains `status:read`. Existing clients do not gain `models:read` automatically. The owner must update the intended paired client's scopes in the authenticated Hub UI. Do not copy access tokens or pairing codes into Telegram messages, logs or source files.

## Returned data

The versioned `telegram_model_catalog.v1` response includes provider and model identifiers, declared text/vision/audio/tool-calling capabilities, local/remote classification, provider priority and declared availability.

The response is private and non-cacheable. It does not include credentials, API keys, endpoint secrets, prompts or user data.

## Non-effects

`/models` is read-only. It does not:
- probe provider health or claim the provider is reachable;
- choose or persist a model preference;
- start inference or download model weights;
- invoke tools, create tasks or grant permissions.

A descriptor's `declared_available` field reflects Hub configuration/registration, not a live health check. `/models` is distinct from `/capabilities` (the requested EL_AI capability inventory) and `/tools` (the actual non-secret Hub tool registry, which requires `tools:read`).

The current `/intent [local|remote]` and `/agentplan [local|remote]` arguments remain explicit per-request provider-mode choices. Persistent model selection is a separate workflow requiring its own authorization, storage and tests. The `/models` command is local-runtime-only and is deliberately excluded from the Cloudflare Bridge allowlist.
