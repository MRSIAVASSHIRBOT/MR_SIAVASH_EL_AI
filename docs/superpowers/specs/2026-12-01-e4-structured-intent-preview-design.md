# E4 — Structured Intent Preview Design

## Goal

Expose HUB's existing structured GPI/AWI work-order contract through a narrow owner-only Telegram preview, rather than implementing a second, heuristic intent engine inside EL_AI.

## Decisions

1. Reuse `HubClient.preview_agent_plan` and the existing paired route; do not introduce a parallel parser or duplicate GPI.
2. Add an owner-only `/intent [local|remote] GOAL` command. The default provider is local. Remote selection is explicit.
3. Validate `telegram_agent_plan.v1` and its planning-only flags before rendering.
4. Keep this command ephemeral: no local TaskPlan storage, Hub WorkOrder persistence, Task creation, tool dispatch, or execution.
5. Render all meaningful current WorkOrder fields and explain that capability presence is not authorization.
6. Do not claim semantic acceptance or goal completion. `goal_satisfaction` remains `not_evaluated`.
7. Clearly expose current contract gaps: no standalone deliverables field and no deterministic GPI preflight route in the paired Telegram contract.
8. Keep the command out of public menus and Cloudflare bridge allowlists.

## Acceptance

- Invalid or oversized goal is rejected before network requests.
- Owner/local command paths expose `/intent`; public menu/help and bridge command allowlists do not.
- Valid typed contract renders goal, intent, scope, assumptions, constraints, requirements, uncertainty, criteria and plan steps.
- Invalid contract, provider mismatch, tasks_created > 0, or execution_started=true fails closed.
- The renderer caps its output at 3,800 characters.
- Tests confirm no TaskPlan is stored and no Task creation method is called.
