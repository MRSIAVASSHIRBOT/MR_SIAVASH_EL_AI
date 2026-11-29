# H18 — Task-plan evidence review

Status: H18 is partial. Read-only task-result and criterion-to-step execution-coverage evidence are implemented; semantic goal evaluation and automatic correction are not implemented. This document is classified as H18 Evaluation & Verification in the ecosystem v6 roadmap; E8 is Tool & Skill Interface.

## Command

`/taskplanevaluate PLAN_ID` is an owner-only command available through both the local polling runtime and the Cloudflare Bridge allowlist. The plan lookup is scoped to the exact paired Telegram user before any Hub read occurs.

## Evidence contract

For each submitted plan step, EL_AI reads the owner-scoped Hub task status. It requests a worker result only when the task status is `succeeded`. A result is counted as available only when the Hub envelope contains a non-empty object result, no error code, a bounded positive attempt count, and an ISO-8601 finish time with an explicit timezone.

Task outcomes are classified as:

- `available`: successful task with a structurally valid terminal result envelope.
- `missing`: task succeeded, but its result is unavailable or structurally invalid.
- `failed`: task reached failed, cancelled, or rejected status.
- `pending`: task is queued, running, or waiting for approval.
- `blocked`: the local plan has a durable blocked checkpoint.
- `not_submitted`: the owner has not submitted this plan step.
- `unknown`: task/result retrieval failed or returned an unsupported status.

Plan summaries are `evidence_complete`, `needs_attention`, `insufficient_evidence`, `unknown`, or `in_progress`. Every report identifies its scope as `tool_execution_only` and returns `goal_satisfaction: not_evaluated`. Legacy plans without versioned acceptance criteria report `acceptance_criteria_evaluation: not_implemented`; `telegram_agent_plan.v1` plans report `execution_coverage_only` and a criterion-to-step execution-coverage status. Neither value is a semantic judgement that the goal or criterion was satisfied. A successful task status alone is never treated as result evidence.

## Safety and limits

- Reads use the existing paired-client `tasks:read` and `tasks:result` scopes.
- The evaluator does not return result payloads, task descriptions, private context, or credentials.
- It never creates, retries, cancels, resumes, or modifies a task or plan.
- Each evaluation is a point-in-time snapshot; it is not persisted as an authoritative verdict.
- A structurally valid result envelope proves that a result is available, not that its semantic content satisfies a goal. The report must never be presented as goal completion or acceptance-criteria success. Semantic evaluation against explicit, versioned acceptance criteria and independently verifiable evidence remains a future H18 capability.
- Unknown or missing evidence must be reviewed; it must not trigger automatic retries or self-modification.

## Verification

Regression tests cover valid results, missing results, malformed envelopes, failed/blocked steps, pending steps, unavailable Hub status, owner isolation, Bridge command parity, and the guarantee that the evaluation path performs no external mutations.

Live Telegram/Hub runtime acceptance remains a separate release gate.


## Versioned planning criteria — `telegram_agent_plan.v1`

The owner-scoped `/agentplan` preview can now consume the Hub's typed `telegram_agent_plan.v1` response. EL_AI validates the contract version, planning-only flags, bounded acceptance-criterion IDs/statements, step IDs, earlier-step dependency references, criterion coverage, and the legacy description projection before persisting it.

Local task-plan storage schema v4 added:
- the source contract version and planning status;
- bounded acceptance criteria and verification steps;
- each step's stable step ID, criterion references and verification text;
- explicit defaults `goal_satisfaction: not_evaluated`, `capability_availability: not_assessed`, and `authorization_checked: false`.

Schema v5 adds bounded per-step dispatch retry checkpoints: `dispatch_attempts` and timezone-aware `next_dispatch_at`. The owner-authored goal and full Hub contract are not copied into the local plan file; only the fields needed to review the plan's criteria/step mapping and dispatch checkpoint are persisted. Existing v1–v4 stores migrate to v5 with task IDs, dependencies, blocked checkpoints, pause state and existing criteria mappings preserved; legacy fields gain safe dispatch defaults. Legacy Hub responses without a versioned contract remain accepted as description-only drafts and do not gain invented criteria.

Schema v6 adds the optional canonical `hub_plan_id` reference for an encrypted HUB WorkOrder plan. Existing v1–v5 local stores migrate to v6 without losing task IDs, dispatch retry checkpoints, dependencies, blocked state, pause state, or criteria mappings. The local file stores only the Hub UUID reference; the owner goal and full WorkOrder payload remain encrypted and HUB-owned.

When the Hub supports `telegram_persisted_agent_plan.v1`, `/agentplan` creates the encrypted Hub record first, validates the returned contract, and stores its UUID with the local plan. A 404 from an older Hub deployment falls back to the preview-only route and clearly marks the lack of a durable Hub binding; other errors do not silently fall back. Creating this record still creates no task and authorizes no tool.

For a persisted plan, `/taskplanrun` first reads the exact paired client's binding list (`tasks:result`), reconciles existing local task IDs, and records new root-task bindings (`tasks:create`). The dependency scheduler repeats reconciliation before reading task statuses or advancing further steps. An unavailable binding endpoint, missing scope, or conflicting step/task mapping stops new dependent dispatch. The Hub derives each bound step's description, capabilities and criterion references from the decrypted WorkOrder; EL_AI does not send those semantic fields as trusted data. This is metadata traceability only, not task-result verification or a judgement that a goal was satisfied.

This is still planning evidence only. The presence of criteria and verification descriptions does not mean they passed. For a v1 contract plan, `/taskplanevaluate` reports `acceptance_criteria_evaluation: execution_coverage_only`: it shows whether every mapped step has a valid terminal result envelope, not whether that result semantically satisfies the criterion. For legacy plans without criteria it reports `not_implemented`. Both paths keep `goal_satisfaction: not_evaluated`. Capability availability and owner/tool authorization remain explicitly unchecked, and no task/tool is executed by `/agentplan`.


### Dispatch readiness gate

A versioned preview with `planning_status=needs_clarification` or `needs_research` is stored for owner review but is **not dispatchable**. The owner-facing preview shows the missing information or research questions and does not offer the run command. The explicit `/taskplanrun` handler rejects unresolved contract states; `TaskPlanStore.mark_submitted` independently rejects new task checkpoints for those states; and the background dependency scheduler re-checks readiness before querying task status or dispatching another step. Pausing/resuming cannot override this gate.

Only a versioned plan marked `ready_for_review` may be started through the owner's separate explicit `/taskplanrun PLAN_ID` command. This label means ready for owner review/start, not that any acceptance criterion has passed. Every result remains `goal_satisfaction=not_evaluated` until a separately designed, evidence-backed evaluator exists. Legacy description-only plans retain their historical manual-start behavior for backward compatibility.
