# E4 — Structured intent preview

## Telegram entry point

Use the owner-only command:

```text
/intent [local|remote] GOAL
```

The default provider mode is `local`. `remote` must be requested explicitly and may incur provider charges. The command uses HUB's existing paired Telegram GPI/AWI plan-preview contract. The paired client currently needs the `tasks:create` scope because the HUB preview route is declared under that scope, although this command itself creates no Task.

## Data flow

1. The local Python Telegram runtime verifies the sender through its owner-command routing boundary.
2. EL_AI checks the bounded goal input (1–1,000 characters).
3. `HubClient.preview_agent_plan()` sends only that current goal and explicit provider mode to `POST /integrations/telegram/agent/plan-preview`.
4. HUB performs its own prohibited-intent screening, GPI WorkOrder generation and AWI planning. Local is default; remote Kimi is only selected by an explicit `remote` argument.
5. EL_AI validates the exact `telegram_agent_plan.v1` contract using the same schema invariants as TaskPlan storage, but without creating a TaskPlan or saving the result.
6. EL_AI renders a bounded Persian explanation of the typed fields.

## Exposed fields

The preview renders the original goal, interpreted intent, scope, assumptions, constraints, dependencies, required capabilities, complexity estimate, advisory risk estimate, planning status, missing information, clarification questions, research flag/questions, acceptance criteria, proposed step graph, verification steps, and the explicit non-execution boundary.

The current contract does not define a standalone `deliverables` field. EL_AI says so explicitly and does not relabel steps as deliverables. The deterministic analyzer endpoint `POST /agent/work-orders/analyze` is not currently exposed through the paired Telegram integration contract, and this E4 slice does not invent a local NLP substitute for it.

## Non-goals and guarantees

- This command does not persist a TaskPlan, create tasks, dispatch work, invoke tools, change permissions, or approve anything.
- `authorization_checked` remains false; capability catalogue presence is not authorization.
- `goal_satisfaction` remains `not_evaluated`.
- No profile, prior conversation history, session context, or HUB memory is included in the planning request. Only the current goal and provider mode are sent.
- `/intent` is added to the local owner command list, not the public command menu or Cloudflare bridge allowlist.
- The response is bounded to 3,800 characters to keep Telegram delivery predictable.

## Remaining E4 work

E4 remains partial. The current GPI/AWI preview relies on HUB's configured model provider and has no separate deterministic preflight route in the paired Telegram contract. The versioned WorkOrder contract also lacks an explicit deliverables field. A future versioned contract should add explicit expected deliverables and a paired read-only deterministic intent-analysis endpoint before this phase is marked complete.
