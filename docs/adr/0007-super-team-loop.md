# ADR-0007: Super Team Loop composes the other patterns

- **Status:** proposed
- **Date:** 2026-12-01
- **Pattern:** #7 Super Team Loop

## Context
Large changes need a decision, parallel implementation, verification and review, in that order. Composition multiplies the coordination tax (SCOPE.md §3.1: −39% to −70% on sequential work) and the token cost (SCOPE.md §3.5), so the loop must be justified by parallelizable scope and must stop on its own.

## Decision
The **team lead** orchestrates, reusing the other patterns unchanged:
1. **Council** (workflow, ADR-0004) decides the design; its output becomes the `<decisions>` block (ADR-0006).
2. **Lanes** (team, ADR-0002) implement, gated by a **Verifier** (ADR-0001).
3. **Review** (workflow, ADR-0005) checks the integrated diff.
4. If review requests changes, loop back to step 2, up to `max_iterations` (default 2). Then stop and escalate to the human.
5. Write `COORDINATOR.md` with decisions, lanes, verdicts, review findings and open items.

## Enforcement
- One run marker covers the whole composition (ADR-0008), so the gates of patterns 1, 2 and 6 are active for every step.
- `max_iterations` is counted in the run state by hooks, not by the lead's memory.
- Teammate hygiene: verifiers and reviewers are shut down after their task; one final message per teammate (CLAUDE.md rule 6).

## MAST failure modes addressed
- FM-1.5 Unaware of stopping conditions: iteration cap + human escalation.
- FM-1.3 Step repetition: the run state records completed steps.
- FM-2.3 Task derailment: every step receives `<original_task>` + `<decisions>`.
- Inherits the modes addressed by ADRs 0001, 0002, 0004, 0005, 0006.

## Evidence
teams-lab T6 (`docs/research/teams-lab-results.md`): the lead launched a workflow with the team alive (6 agents, ~40 s) without conflicts. After `/exit`, 13 teammates were still alive, which motivates the hygiene rule. Idle cost and `/resume` were not measured cleanly.

## Consequences
- Most expensive pattern: council + N lanes + verifier rounds + review. The decision skill recommends it only for large, parallelizable changes.
- Without `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS`: lanes and verifier degrade to subagents + workflows (ADRs 0001, 0002); council and review are unchanged.
- `claude plugin eval` covers only the degraded composition; the team composition is validated by dogfooding in M4 (ADR-0009).
- Pending from SCOPE.md §4: idle cost and `/resume` (ADR-0008 §3b).
