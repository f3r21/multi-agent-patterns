# ADR-0002: Parallel Lanes with hook-enforced file ownership

- **Status:** proposed
- **Date:** 2026-12-01
- **Pattern:** #2 Parallel Lanes

## Context
Splitting a task across agents pays off only when the task is parallelizable: Kim et al. (SCOPE.md §3.1) measure −39% to −70% on sequential tasks and up to +81% on parallelizable ones, and adding agents hurts once a single agent already exceeds ~45%. Shared files are the main hazard: in CooperBench two agents sharing a task reach about half the success of one agent, and a study of agent PRs on GitHub measures ~20% textual conflicts between PRs of the same agent and ~42% between different agents (SCOPE.md §3.2). The structure that mitigates this is disjoint file ownership.

## Decision
An **agent team** where each lane is a teammate that owns a disjoint set of paths. The lead decomposes by context (SCOPE.md §3.4), declares each lane's files in a `<lane_scope>` block of the spawn prompt, and does not implement. A docs lane, if any, runs after the code lanes. The decision skill offers "single agent" first and only recommends lanes when the work is parallelizable.

## Enforcement
- **Ownership registered by a hook, not written by agents** (CLAUDE.md rule 2). `PreToolUse(Agent)` reads the spawn's `name` and `<lane_scope>` and records `owners[name]` in the run state (ADR-0008 §5). A scope that overlaps an existing lane is rejected with exit 2 before the teammate starts.
- **Edit/Write gate.** `PreToolUse` on `Edit|Write|MultiEdit|NotebookEdit` compares the target path with `owners[agent_type]`; in agent teams `agent_type` carries the teammate name. Outside the scope → exit 2 with a message telling the lane to ask the lead.
- **Bash backstop.** Bash writes bypass the Edit/Write gate. `TaskCompleted` runs `git status --porcelain --untracked-files=all` and blocks if any changed file belongs to no lane, regardless of the tool that changed it.
- All gates are no-ops outside an active run (ADR-0008).

## MAST failure modes addressed
- FM-1.2 Disobey role specification: a lane cannot edit outside its role's files.
- FM-2.3 Task derailment: off-scope work is blocked at the tool call and again at completion.
- FM-2.4 Information withholding: the block message routes the need to the lead instead of a silent edit.

## Evidence
teams-lab (`docs/research/teams-lab-results.md`):
- T1: each lane edited only its file; the lead implemented nothing.
- T1b: `PreToolUse` carries `agent_type` = teammate name; the off-scope Edit was blocked. With Bash, the lane refrained on its own judgment, not because of the hook, which is why the `git status` backstop exists.
- T4b: ownership blocked `tests/test_counts.py` twice. In total 3 real blocks and 0 attempts to evade them.

## Validation
- In `-p` mode (and the Agent SDK) teammates are not spawned; a named subagent runs as a plain subagent. `claude plugin eval` therefore covers only the fallback, never the team mode.
- Team mode is covered by hook unit tests with synthetic payloads in the real format (`prototypes/teams-lab/logs/`) and by an interactive tmux harness or dogfooding in M4 (ADR-0009).
- **Fallback ownership is unresolved.** Without teams, `agent_type` is the subagent type (e.g. `general-purpose`, `workflow-subagent`), not a lane name, so the gate cannot tell lanes apart. Candidate: lanes as a workflow with one owner per subagent and ownership checked in code before and after each lane. Decided in M2.

## Consequences
- Cost: one teammate per lane plus the lead; only worth it for parallelizable work (SCOPE.md §3.1).
- Known gap: between a Bash write and `TaskCompleted`, an off-scope change exists in the tree; the backstop catches it late, not early.
- Without `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS`: degrade to the workflow form above (M2).
- Pending from SCOPE.md §4: idle cost of live teammates and `/resume` (ADR-0008 §3b).
