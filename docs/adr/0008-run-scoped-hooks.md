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

Facts from the M1 spike (`docs/research/m1-spike-results.md`, same version):
- A model-invoked skill fires `PreToolUse` with `tool_name: "Skill"` and `tool_input.skill` = the **namespaced** name (`<plugin>:<skill>`). A typed slash command does **not** go through `Skill`. It fires `UserPromptExpansion` with `command_name` (namespaced), `command_source: "plugin"`, `expansion_type: "slash_command"` and `command_args`.
- After `kill -9` no `SessionEnd` fires. The session is resumed, automatically by the daemon in the spike, with `SessionStart` `source: "resume"` and the **same** `session_id`.
- Shortly after startup the daemon forked the shell-launched session. A `SessionStart` with `source: "fork"` and a **new** `session_id` arrived with no parent-session field, and all later work used the forked id.
  - The parent is still recoverable: the fork process ran with `--fork-session --resume <projects>/<cwd>/<parent-id>.jsonl`, and the parent's transcript is the most recent other transcript for the same `cwd`.
  - The parent's `SessionEnd` (`reason: "other"`) arrived only after the fork had been killed and resumed.
- Shell env vars reached the shell-launched parent's hooks but not the daemon-launched fork's. `CLAUDE_PROJECT_DIR` and `CLAUDE_PLUGIN_ROOT` reached both.

## Decision
1. **Run key = `session_id`.** Run state lives in `.team/runs/<session_id>.json`:
   `{run_id, pattern, status: active|ended, started_at, owners: {}, pending_verify, verdict, iterations}`. `.team/` is gitignored.
2. **Start is deterministic and written by a hook** (CLAUDE.md rule 2). Two entry points, both needed (M1 spike Q1):
   - `PreToolUse` with matcher `Skill|Workflow`, when `tool_input.skill` or `tool_input.name` starts with `multi-agent-patterns:`.
   - `UserPromptExpansion` when `command_source` is `plugin` and `command_name` starts with `multi-agent-patterns:` (typed slash command; it never reaches `Skill`).

   Both call `run_ctl start`. No agent writes the marker.
3. **End:** a closing step of the pattern skill/workflow sets `status: ended`. `SessionEnd` also does when it fires, but it does **not** fire on a crash or kill, so the TTL is the real backstop. A marker older than a TTL (default 12 h) is ignored, so a crashed run fails open for ordinary work.
   - **3b. Resume and fork.**
     - A crash followed by resume keeps `session_id` (`SessionStart` `source: "resume"`), so the run survives with no action.
     - A fork (`source: "fork"`) gets a new `session_id` and its payload carries no parent id. Without action, a fork mid-run orphans the run and **every gate silently fails open**.
     - Mitigation: a `SessionStart` hook with source `fork` (and, defensively, `resume`) resolves the parent `session_id`:
       1. Preferred: the `--resume <…>/<parent-id>.jsonl` argument of the forked `claude` process.
       2. Fallback: the most recent transcript in the `transcript_path` directory (same `cwd`) other than the fork's own.

       If `.team/runs/<parent-id>.json` is `active`, the hook warns (stderr / `additionalContext`) and offers `run_ctl adopt <run_id>`. Adoption re-keys the run to the fork's `session_id` and marks the parent's entry `adopted_by`. The hook never re-links on its own.
     - If neither source resolves a parent, it falls back to listing `active` markers with the same `cwd`.
     - Not yet observed: a fork after a run has started, and `--continue`.
4. **Common guard.** Every gate starts with `run = active_run(payload)`. No active run for this `session_id` → exit 0 immediately. Inside a run, an unparseable payload or state file → exit 2 (fail closed).
5. **Ownership without an agent-written `owners.json`** (answers SCOPE.md §9 Q1). `PreToolUse(Agent)` reads `name` and the `<lane_scope>` block of the spawn prompt and records `owners[name]`. If the new scope overlaps an existing lane, exit 2, so disjointness is validated before the lane starts. The Edit/Write gate then looks up `owners[agent_type]`.
6. **Control files are protected.** During a run, `PreToolUse` on Edit/Write blocks `.team/**` for every agent. `PreToolUse(Bash)` blocks commands that mention `.team/` for teammates (any payload with `agent_type`). This Bash check is a heuristic and a known gap; verdict integrity rests on the hook recomputing the diff hash (ADR-0001), not on the file being unreachable.
7. **No configuration through environment variables.**
   - Hooks get every path from the payload (`cwd`, `session_id`, `transcript_path`), `CLAUDE_PROJECT_DIR` or `CLAUDE_PLUGIN_ROOT`.
   - A variable exported in the user's shell does not reach hooks in daemon-launched sessions.
   - Any tunable value (TTL, `max_rounds`) lives in a plugin file or in the run state.
8. **Layout for M1:** `plugin/hooks/hooks.json`, `plugin/hooks/lib/run_state.py` (`active_run`, `start`, `end`, `adopt`, atomic writes), and the gates ported from `prototypes/teams-lab/hooks/` (`diff_hash.py`, `gate_task_created.py`, `gate_ownership.py`, `gate_task_completed.py`). Unit tests use synthetic payloads in the real format (ADR-0009, layer b).

## Enforcement
This ADR is the enforcement layer itself. What agents can write: their own files inside their lane. What they cannot: `.team/runs/*` (hook-only), their verdict (hook-persisted), their ownership (derived from the spawn).

## MAST failure modes addressed
- FM-1.2 Disobey role specification: role boundaries (lane scope, read-only verifier) are enforced at the tool call.
- FM-3.2 No or incomplete verification: completion gates cannot be skipped inside a run.
- Indirectly all modes covered by ADRs 0001, 0002 and 0006, which depend on these gates being active exactly when a run is.

## Evidence
- teams-lab payloads (above) show the shared `session_id` and the `agent_type` = teammate-name mapping.
- T1/T1b/T2/T4b/T4c show the gates work once active; the open question was only scoping.

## M1 spike (done, `docs/research/m1-spike-results.md`)
- Skill: yes, via `tool_input.skill` (namespaced); typed commands go through `UserPromptExpansion` instead → Decision §2.
- Killed session + resume: same `session_id`, no `SessionEnd`. Forks get a new id; the parent is not in the payload but is recoverable → Decision §3, §3b.
- Background workflow result: `UserPromptSubmit` with `<task-notification>` → ADR-0001.

## Consequences
- Ordinary sessions pay only a file-existence check per hook call.
- A run that starts without the plugin's skill/workflow (e.g. a hand-built team) has no gates. That is by design: patterns are opt-in.
- In fallback mode (no agent teams), `agent_type` is a subagent type, not a lane name, so ownership needs the workflow form decided in M2 (ADR-0002).
- Two runs in the same session are not supported; `run_ctl start` refuses while one is active.
