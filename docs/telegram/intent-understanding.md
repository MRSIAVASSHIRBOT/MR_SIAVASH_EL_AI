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
3. `HubClient.analyze_goal()` sends only the current goal to `POST /integrations/telegram/agent/work-orders/analyze`. HUB runs the deterministic `analyze_goal()` heuristic and returns bounded advisory signals without model inference.
4. `HubClient.preview_agent_plan()` sends the same current goal and explicit provider mode to `POST /integrations/telegram/agent/plan-preview`.
5. HUB performs its own prohibited-intent screening, GPI WorkOrder generation and AWI planning. Local is default; remote Kimi is only selected by an explicit `remote` argument.
6. EL_AI validates both the exact deterministic preflight contract and the `telegram_agent_plan.v1` contract using bounded schemas; it does not create or save a TaskPlan for this command.
7. EL_AI renders both stages in one Persian response capped at 3,800 characters.

## Exposed fields

The preview renders the original goal, interpreted intent, scope, assumptions, constraints, dependencies, required capabilities, complexity estimate, advisory risk estimate, planning status, missing information, clarification questions, research flag/questions, acceptance criteria, proposed step graph, verification steps, and the explicit non-execution boundary.

The current contract does not define a standalone `deliverables` field. EL_AI says so explicitly and does not relabel steps as deliverables. The deterministic preflight is advisory, uses a bounded structural heuristic, and may produce false positives or miss intent. It is not a semantic understanding guarantee.

## Non-goals and guarantees

- This command does not persist a TaskPlan, create tasks, dispatch work, invoke tools, change permissions, or approve anything.
- `authorization_checked` remains false; capability catalogue presence is not authorization.
- `goal_satisfaction` remains `not_evaluated`.
- Deterministic complexity, modality and action signals are not ground truth, authorization decisions, capability checks or evidence of goal completion.
- No profile, prior conversation history, session context, or HUB memory is included in the planning request. Only the current goal and provider mode are sent.
- `/intent` is added to the local owner command list, not the public command menu or Cloudflare bridge allowlist.
- The response is bounded to 3,800 characters to keep Telegram delivery predictable.

## Remaining E4 work

E4 remains partial. The versioned WorkOrder contract still has no explicit `deliverables` field, and the current planning preview does not refine the goal through follow-up clarification turns. The deterministic preflight is a signal generator, not full semantic intent resolution. A future versioned contract should add expected deliverables and a bounded clarification/refinement lifecycle before this phase is marked complete.
