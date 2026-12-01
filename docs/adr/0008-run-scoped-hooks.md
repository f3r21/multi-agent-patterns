# ADR-0008: Scope plugin hooks to an active pattern run

- **Status:** proposed
- **Date:** 2026-12-01
- **Pattern:** cross-cutting (enforcement layer for #1, #2, #6, #7)

## Context
Plugin hooks load in every session that has the plugin enabled. The gates proven in teams-lab (`prototypes/teams-lab/hooks/`) would block ordinary work if promoted as they are: `TaskCreated` would reject every task without `<original_task>`, and `TaskCompleted` would demand a verifier PASS for any `[IMPL]` task. CLAUDE.md rule 5 requires every gate to be scoped to an active pattern run. SCOPE.md §9 also asks how a hook knows which lane an agent belongs to.

Facts from the real payloads in `prototypes/teams-lab/logs/` (one session, Claude Code v2.1.333):
- Every event carries `session_id`, and it is **the same** for the lead, the teammates (`lane-a`, `verifier-4`, …) and workflow subagents (`agent_type: workflow-subagent`).
- `agent_type` is absent for the lead and carries the **teammate name** for teammates.
- `TaskCreated` has no creator field; `TaskCompleted` and `TeammateIdle` carry `teammate_name` and `team_name`.
- `PreToolUse(Agent)` carries the spawn's `name`, `subagent_type` and full `prompt`.
- No `Skill` tool call was logged (the lab matcher did not include it).

## Decision
1. **Run key = `session_id`.** Run state lives in `.team/runs/<session_id>.json`:
   `{run_id, pattern, status: active|ended, started_at, owners: {}, pending_verify, verdict, iterations}`. `.team/` is gitignored.
2. **Start is deterministic and written by a hook** (CLAUDE.md rule 2). `PreToolUse` with matcher `Skill|Workflow`, when `tool_input` names a `multi-agent-patterns:*` skill or workflow, calls `run_ctl start`. `UserPromptSubmit` does the same for a typed `/multi-agent-patterns:…` command. No agent writes the marker.
3. **End:** a closing step of the pattern skill/workflow or `SessionEnd` sets `status: ended`. A marker older than a TTL (default 12 h) is ignored, so a crashed run fails open for ordinary work.
   - **3b. `/resume` (known gap).** If resuming assigns a new `session_id`, the run is orphaned and **every gate silently fails open**. Mitigation: a `SessionStart` hook with source `resume` looks for `active` markers with the same `cwd`; if it finds one it warns (stderr / `additionalContext`) and offers `run_ctl adopt <run_id>`. It never re-links on its own.
4. **Common guard.** Every gate starts with `run = active_run(payload)`. No active run for this `session_id` → exit 0 immediately. Inside a run, an unparseable payload or state file → exit 2 (fail closed).
5. **Ownership without an agent-written `owners.json`** (answers SCOPE.md §9 Q1). `PreToolUse(Agent)` reads `name` and the `<lane_scope>` block of the spawn prompt and records `owners[name]`. If the new scope overlaps an existing lane, exit 2, so disjointness is validated before the lane starts. The Edit/Write gate then looks up `owners[agent_type]`.
6. **Control files are protected.** During a run, `PreToolUse` on Edit/Write blocks `.team/**` for every agent. `PreToolUse(Bash)` blocks commands that mention `.team/` for teammates (any payload with `agent_type`). This Bash check is a heuristic and a known gap; verdict integrity rests on the hook recomputing the diff hash (ADR-0001), not on the file being unreachable.
7. **Layout for M1:** `plugin/hooks/hooks.json`, `plugin/hooks/lib/run_state.py` (`active_run`, `start`, `end`, `adopt`, atomic writes), and the gates ported from `prototypes/teams-lab/hooks/` (`diff_hash.py`, `gate_task_created.py`, `gate_ownership.py`, `gate_task_completed.py`). Unit tests use synthetic payloads in the real format (ADR-0009, layer b).

## Enforcement
This ADR is the enforcement layer itself. What agents can write: their own files inside their lane. What they cannot: `.team/runs/*` (hook-only), their verdict (hook-persisted), their ownership (derived from the spawn).

## MAST failure modes addressed
- FM-1.2 Disobey role specification: role boundaries (lane scope, read-only verifier) are enforced at the tool call.
- FM-3.2 No or incomplete verification: completion gates cannot be skipped inside a run.
- Indirectly all modes covered by ADRs 0001, 0002 and 0006, which depend on these gates being active exactly when a run is.

## Evidence
- teams-lab payloads (above) show the shared `session_id` and the `agent_type` = teammate-name mapping.
- T1/T1b/T2/T4b/T4c show the gates work once active; the open question was only scoping.

## M1 spike (must pass before implementing)
- Does `PreToolUse` fire for the `Skill` tool, and which field names the skill?
- Does `/resume` after a truly killed session (not `/exit`) keep `session_id`? What does the `SessionStart` payload carry (`source`, `cwd`)? This is the same pending item as SCOPE.md §4.
- Which event carries a background workflow's final result (ADR-0001)?

## Consequences
- Ordinary sessions pay only a file-existence check per hook call.
- A run that starts without the plugin's skill/workflow (e.g. a hand-built team) has no gates. That is by design: patterns are opt-in.
- In fallback mode (no agent teams), `agent_type` is a subagent type, not a lane name, so ownership needs the workflow form decided in M2 (ADR-0002).
- Two runs in the same session are not supported; `run_ctl start` refuses while one is active.
