# Operational Capability Framework — Conversational/Telegram Integration

**Status:** Design and integration targets; not a claim of runtime completion.

EL_AI is the conversation and Telegram transport layer. It should apply the user's framework to request handling while delegating private authority to the Hub.

## Capabilities to apply
- **GPI:** Convert natural-language requests into structured task intent, constraints, required outputs, and clarification only for consequential unknowns.
- **AWI:** For permitted tasks, coordinate understanding, plan preview/dispatch, execution, result retrieval, evaluation, safe correction and completion reporting. Do not silently duplicate Hub orchestration.
- **CGI:** Detect unavailable Telegram features, Hub API scopes, tool permissions, missing credentials/configuration, unsupported task types, or incomplete evidence; diagnose and offer safe alternatives.
- **PAIOS:** Keep conversation, project/task references, state, memory scope, tool calls, policy and result delivery coordinated. Hub is authoritative for private state/policy; EL_AI owns Telegram UX and transport.
- **Memory/context:** Use explicitly scoped public and owner-private context, avoid unnecessary retention, and do not put tokens, pairing secrets, private message bodies or raw provider payloads in logs.
- **Research/uncertainty:** Use appropriate research capability for fresh facts, distinguish verified results from assumptions, and cite where user-facing claims need evidence.
- **Quality and recovery:** Idempotent delivery keys, bounded retries, task-state reconciliation, cancellation where supported, graceful shutdown and user-visible partial/failure states.
- **E8 evidence review:** The /taskplanevaluate PLAN_ID command reports owner-scoped task statuses and structurally valid result envelopes without exposing result content or mutating work. For versioned plans, it also reports per-criterion **execution-evidence coverage** only when every mapped step has a valid result envelope. This is not semantic validation of result content or proof that a criterion/goal was satisfied; goal_satisfaction remains not_evaluated. Missing/unknown evidence remains visible, with no automatic retry or correction.

## Boundaries and acceptance targets
- Owner-private access is identity-bound, paired and scope-limited; revocation and expiry are respected.
- Public Gateway queries transmit only the current disclosed request and public context; no private memory leakage.
- Telegram transport never bypasses Hub policy for private execution.
- Completion messages reflect the actual Hub task outcome and evidence.
- Handle duplicate updates, timeout, lost connection, unavailable Gateway/Hub, revoked grant, malformed result and retry races.


## Capability discovery

The owner-only local command `/capabilities [DOMAIN|all|domains]` displays the EL_AI capability registry without contacting HUB. It lists canonical catalogue entries and their declared state (`implemented`, `configured`, `partial`, or `planned`), supports domain filtering, and is bounded to 3,800 characters. Alias entries are omitted from this user-facing view to avoid duplicate capabilities.

This command is informational only. A catalogue status is not a runtime health check, permission grant or executable tool. The separate `/tools` command reads the actual non-secret HUB tool registry through `tools:read`; tool execution remains subject to HUB-side grants, policy, budget, approval and audit. `/capabilities` is local-runtime-only and is deliberately excluded from the Cloudflare Bridge allowlist.


## Model/provider discovery

The owner-only local `/models` command reads the configured Hub model/provider catalogue through the paired client's independent `models:read` scope. It displays non-secret provider/model identifiers, declared capabilities, local/remote classification, priority and configuration availability. It does not probe health, select or persist a model, start inference, invoke tools or create tasks. The default pairing remains `status:read`; existing paired clients must receive `models:read` through an explicit owner scope update. This command is excluded from the Cloudflare Bridge allowlist. See [the Telegram model catalogue contract](../telegram/model-catalog.md).


## Specialist Agent discovery and bounded local execution

The owner-only local `/agents` command reads only the server-reviewed specialist catalogue through the independent `agents:read` scope. It exposes metadata, not internal instructions or execution authority.

The local `/agentrun GOAL` command requires `agents:run` and invokes HUB's bounded local-only orchestrator. It is capped at three turns, 30 seconds, 1,536 aggregate output tokens and the pure `text.echo` tool. No arbitrary tool, task submission, device action, publishing, remote fallback or external side effect is available through this command.

Private memory/knowledge retrieval is disabled by default. The explicit `/agentrun context GOAL` form requires a second, independent `context:assemble` grant. A token with `agents:run` alone cannot read private memory or knowledge. These commands remain local polling only and are excluded from the Cloudflare Bridge allowlist.
