# ADR-0006: Verbatim task + decisions in every handoff

- **Status:** proposed
- **Date:** 2026-12-01
- **Pattern:** #6 Verbatim + Decisions

## Context
Every delegation loses information. Cognition's *Don't Build Multi-Agents* (SCOPE.md §3.6) argues that actions carry implicit decisions, so passing the prompt verbatim is not enough: sub-agents also need the contracts, conventions and choices already made. A paraphrased task drifts from what the user asked.

## Decision
Every task handed to another agent carries two blocks:
- `<original_task>`: the user's request, verbatim.
- `<decisions>`: contracts, conventions and choices already made (APIs, file layout, rejected alternatives).

Mechanism per carrier:
- **Agent teams:** the task description must contain both blocks.
- **Workflows:** the blocks are interpolated from `args` (`args.original_task`, `args.decisions`) into every agent prompt by code.

## Enforcement
- **Teams:** `TaskCreated` exits 2 if the task description lacks `<original_task>` or `<decisions>` (both required from M1). The gate is active only inside a pattern run (ADR-0008); `TaskCreated` does not carry the creator, so the gate cannot exempt anyone and applies to every task in the run.
- **Workflows:** interpolation is code; a workflow refuses to start without `args.original_task`.
- **Ad hoc Agent calls (M1):** inside a run, `PreToolUse(Agent)` exits 2 when the `prompt` lacks `<original_task>` or `<decisions>`. The check applies only to handoffs: a spawn whose `subagent_type` starts with `multi-agent-patterns:`, or one with a `name` (a teammate). Utility subagents such as `Explore` are exempt, because they do not carry the task.

## MAST failure modes addressed
- FM-1.1 Disobey task specification: the original wording reaches every agent.
- FM-1.4 Loss of conversation history: decisions travel with the task instead of living only in the lead's context.
- FM-2.4 Information withholding: the lead must write down the decisions it took.

## Evidence
teams-lab T1 (`docs/research/teams-lab-results.md`): `TaskCreated` rejected the task created without `<original_task>`; the retry with the block succeeded.

## Validation
- In `-p` mode (and the Agent SDK) teammates are not spawned; a named subagent runs as a plain subagent. `claude plugin eval` therefore covers the workflow interpolation and the fallback, not the `TaskCreated` gate.
- The `TaskCreated` gate is covered by hook unit tests with synthetic payloads in the real format (no LLM), and by an interactive tmux harness or dogfooding in M4 (ADR-0009).

## Consequences
- Cost: small; longer prompts per handoff.
- Known gap: the gate checks presence, not fidelity. A paraphrase inside `<original_task>` passes. Workflows avoid this because the text comes from `args`.
- Without `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS`: only the workflow form exists, which is enforced by code.
