# E4 — Structured Intent Preview Implementation Plan

- [x] Reuse the existing paired HUB GPI/AWI preview route.
- [x] Add an owner-only, local-default `/intent` command; remote mode remains explicit.
- [x] Validate the exact existing plan contract without persisting an EL_AI TaskPlan.
- [x] Render bounded Persian explanations for goal, intent, scope, assumptions, constraints, complexity, ambiguity, research, criteria and steps.
- [x] Keep the command out of public help/menu and Cloudflare bridge commands.
- [x] Add tests for authorization surface, input bounds, invalid contracts, provider mismatch and non-execution flags.
- [ ] Verify full Python 3.11/3.12 CI, Ruff and security workflows.
- [ ] Verify post-merge CI before declaring E4 integrated.

## Limitations

This slice remains partial: no deterministic paired preflight route, no standalone deliverables field in `telegram_agent_plan.v1`, no automatic private multi-turn model context, and no semantic goal-satisfaction evaluator.
