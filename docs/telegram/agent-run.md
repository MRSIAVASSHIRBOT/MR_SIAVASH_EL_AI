# Telegram specialist Agent discovery and local runs

## Scope boundaries

HUB remains the authority for paired-client identity and authorization. The owner must grant each capability to the exact EL_AI client; pairing still defaults to `status:read`.

| Command | Required scope | Effect |
|---|---|---|
| `/agents` | `agents:read` | Read the frozen specialist registry metadata only |
| `/agentrun GOAL` | `agents:run` | Run one bounded local-only specialist workflow |
| `/agentrun context GOAL` | `agents:run` and `context:assemble` | Same bounded run with explicitly requested private memory and knowledge evidence |

`agents:read` never authorizes a run. `agents:run` never implies `agents:read` or `context:assemble`. Private context is disabled unless the owner explicitly uses the `context` form, and HUB checks the separate context scope before loading any private data.

## Registry command

`/agents` returns the metadata-only `telegram_agent_registry.v1` contract. EL_AI validates the entire bounded response before displaying it. The command displays only specialist name, version, reviewed description, allowed tool names and turn limit. Profile instructions and private prompt contents are never returned.

Registry metadata is not proof of goal completion, available model health, or permission to invoke tools. Discovery does not alter policy.

## Run command

`/agentrun GOAL` submits a strict `telegram_agent_run.v1` request. The first paired-client implementation is constrained to:

- Local inference only; no automatic remote-provider fallback.
- At most 3 turns, 30 seconds, 384 output tokens per call and 1,024 total output tokens from EL_AI.
- The harmless `text.echo` helper only; no other tool is exposed.
- No task submission, device control, publishing, arbitrary network/file access or external side effects.
- No durable/resumable task record. The response is the bounded result of this synchronous run.

HUB enforces its own stricter upper bounds and server-side policy. EL_AI validates the response contract, tool list, source count and external-effects marker before displaying the result.

## Private context

The default command does not query memory or knowledge and reports that private context was not used. Only `/agentrun context GOAL` requests both private memory and knowledge. If the paired client lacks `context:assemble`, HUB denies the request before provider selection and before the private context store is read. No private passage bodies are echoed in the response; only bounded source metadata/counts are returned.

## Transport boundary

These commands are in the owner-only local Python polling menu. They are not added to the Cloudflare Telegram Bridge allowlist and do not route private credentials or context through the public MR_SIAVASH_AI Gateway.

To enable them for an existing paired client, an authenticated HUB owner must explicitly update that client's scope set. Existing clients do not inherit new scopes automatically.
