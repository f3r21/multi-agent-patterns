# hooks/

The enforcement layer (ADR-0008). Plugin hooks load in every session, so **every gate is a no-op
unless this session has an active pattern run** in `<project>/.team/runs/<session_id>.json`.
Each run has its own `run_id` (`<session_id>-<n>`); when the session starts another run, the previous one moves to
`.team/runs/history/<run_id>@<session_id>.json`.
A run starts only when a `multi-agent-patterns:*` skill or workflow is invoked. A run older than
`ttl_hours` (`config.json`) is ignored, so a crashed run fails open for ordinary work.

| Event (matcher) | Script | Role |
|---|---|---|
| `UserPromptExpansion`, `PreToolUse` (`Skill\|Workflow`) | `on_run_entry.py` | Start the run, after checking that the sandbox protects it (`lib/sandbox_check.py`: warn by default, refuse with `"sandbox_check": "strict"` in `config.json`; the result is kept in the run state). For `verify` / `review`, store `pending_verify` / `pending_review` = `{tool_use_id, diff_sha}`, opening an ephemeral run outside a pattern run. For `lanes`, refuse overlapping scopes, a `base_sha` other than `HEAD` or a dirty tree, then create one worktree per lane (`.claude/worktrees/map-<base12>-<lane>`) and record `owners` and `pending_lanes`. For `best-of-n` (`lib/best_of_n.py`), validate the args (`hidden_tests`: untracked, gitignored, inside the repo after `realpath`, regular, size-capped; `extra_candidates`: commits that descend from base), create one worktree per live candidate and record `pending_best-of-n`. For `best-of-n-select`, refuse any args that differ from the hook's record. For `council` (`lib/council.py`), validate the args and record `pending_council` = `{tool_use_id, seed, seats, original_task, decisions, question}`. In a `super-team` run (`lib/super_team.py`, ADR-0007): the skill records `base_sha` (HEAD at run start); `lanes` needs a decided council and the loop below `max_rounds` (S1, S5); a second council after a decided one, or more than `max_rounds` launches, is refused (S3); `lanes`, `verify` and `review` must carry the decision verbatim in `args.decisions` (S2); `verify` and `review` must pass `args.diff_base` = `base_sha`, which is refused in any other run |
| `PostToolUse` (`Workflow`) | `on_workflow_launched.py` | Add `task_id` / `run_id` / `transcript_dir` to the matching `pending_*` |
| `UserPromptSubmit` | `on_verdict.py` | Persist the `/verify` verdict or the `/review` result from its `<task-notification>`, re-applying their verdict rules (the only writer of both). A truncated `<result>` is read from the workflow record. Review findings get `path_invalid` when their `file:line` is not in the repo. For `lanes` (`lib/lanes.py`), commit each lane worktree (minus generated artifacts), re-check the main tree, check each lane against its scope, apply the accepted lanes and remove the worktrees. For `best-of-n`, freeze each candidate as a commit, write the cases to `map-<base12>-cases/`, create one evaluation copy per candidate at its frozen sha and hand out the exact select args. For `best-of-n-select`, void the selection if any copy, the cases or the main tree changed, re-check the winner against the per-case results, apply its frozen commit, remove the copies and write `.team/runs/artifacts/<run_id>/best-of-n.<decided_by>.winner-<source>.json`. For `council`, re-derive the labels from the recorded seed, re-count the ballots (Borda, tie-break) and record `run.council` only if every recounted field matches, then return the exact `<decisions>` block; anything else is `rejected` or a failed status with no decision; the record goes to `.team/runs/artifacts/<run_id>/council.<status>[.tie-<tie_break>].json`. In a `super-team` run, each review `CHANGES_REQUESTED` adds 1 to `loop_iterations` (S5), and verdicts are bound to the hash from `base_sha`. An ephemeral run ends when no `pending_*` is left |
| `PreToolUse` (`Agent`), `TaskCreated` | `gate_handoff.py` | Pattern 6: `<original_task>` + `<decisions>` in every handoff. Pattern 2: a named spawn with `<lane_scope>` registers `owners[name]`; an overlapping scope is rejected. In a `super-team` run: the council's decision must appear verbatim, line by line, inside `<decisions>` (S2), and a lane spawn needs a decided council and the loop below `max_rounds` (S1, S5); a created `[IMPL]` task is registered in `lane_tasks` |
| `PreToolUse` (`TaskUpdate`) | `on_task_update.py` | In a `super-team` run, when a registered `[IMPL]` task is given to a lane (`owner` ∈ `owners`), record that lane in `lane_tasks`. Never blocks |
| `PreToolUse` (`Edit\|Write\|MultiEdit\|NotebookEdit\|Bash`) | `gate_control_files.py` | Edit/Write into `.team/` or onto `.claude/settings{,.local}.json` blocked for everyone; a lane teammate may Edit/Write only inside its scope; Edit/Write onto the root `COORDINATOR.md` is blocked too (it is outside the diff hash); only the lead may run `run_ctl.py` (`note` takes free text, with no shell operator). The Bash part is a **textual heuristic** (see below) |
| `TaskCompleted` | `gate_task_completed.py` | Pattern 2 backstop: with lanes in the run, every changed file (`git status`) must belong to some lane. Pattern 1: `[IMPL]` needs a PASS bound to the current diff hash and matching the latest verifier result in the workflow journal. In a `super-team` run it also needs a review APPROVE bound to the same hash (S4); once every gate passed, the task is marked done in `lane_tasks`, under the completer's lane (`teammate_name` ∈ `owners`) or else its recorded owner, so `COORDINATOR.md` shows a team lane `completed` when all its `[IMPL]` tasks are |
| `SessionStart` | `on_session_start.py` | On fork/resume, suggest `run_ctl adopt` for a parent's live run |
| `SessionEnd` | `on_session_end.py` | End the run and remove the worktrees of a launch that never reported; a Best of N without its select result is marked `incomplete`; a `super-team` run writes its `COORDINATOR.md` (does not fire on a crash; the TTL covers that) |

- `lib/run_state.py`: the run state API (`guarded_run`, `start`, `update`, `end`, `adopt`), with `flock` and atomic writes. `start` and `adopt` archive a session's past run to `history/`.
- `lib/diff_hash.py`: hash of tracked diff vs `HEAD` (in a `super-team` run, vs its `base_sha`, commits between rounds included) + untracked files. It ignores `.team/`, `.claude/`, the root `COORDINATOR.md` and the generated artifacts in `config.json` `hash_exclude`, so running tests does not invalidate a verdict. New source files still count.
- `lib/journal.py`: finds the latest verifier result in the session's workflow journals.
- `lib/ownership.py`: lane scope patterns (parse `<lane_scope>`, match, overlap).
- `lib/worktrees.py`: plumbing for worktree workflows: the hook creates, commits and removes the worktrees (clean-tree check, commit validation, apply, saved patches). `run_ctl end` and `SessionEnd` remove the worktrees of a launch that never reported.
- `lib/lanes.py`: validation of a `/lanes` launch and processing of its result (ADR-0002). A lane that wrote `.team/` or `.claude/` paths, or a root `COORDINATOR.md`, inside its worktree is rejected, and the paths are named.
- `lib/council.py`: the council's launch record, its label derivation and Borda recount (ported from `plugin/workflows/council.js`, cross-checked in `test_council.py`) and the decision record (ADR-0004).
- `lib/super_team.py`: the Pattern 7 state machine S1–S5 and the diff base, called by the hooks above only when the run's pattern is `super-team` (ADR-0007).
- `lib/coordinator.py`: `COORDINATOR.md`, rendered from the run state with a computed status (`NEEDS HUMAN REVIEW`, `SHIP`, `IN PROGRESS`), written at `run_ctl end` and `SessionEnd` under `.team/runs/artifacts/<run_id>/` and copied to the root (ADR-0007).
- `lib/best_of_n.py`: the two Best of N launches and their results (ADR-0003). What is applied is the winner's commit frozen at the generate notification, never a working tree.
- `lib/sandbox_check.py`: the run-start check of the effective sandbox settings (ADR-0008, M2 sandbox spike).
- `project_root()` never resolves to a linked git worktree, so a `.team/` planted in one is never read as run state.
- `run_ctl.py`: the lead's CLI (`end`, `adopt`, `status`, and `note` for a super-team run's answers and open questions). In a super-team run, `status` prints first the status `COORDINATOR.md` would have now, with its reasons. It cannot write verdicts.
- One script per event, because hooks matching the same event run concurrently.
- No environment variables for configuration. Paths come from the payload or `CLAUDE_PROJECT_DIR`, and tunables come from `config.json`.

**Limits of the Bash check.** `gate_control_files.py` blocks Bash commands that contain the literal
string `.team`. That stops shortcuts, not an adversarial agent: a command that builds the path
(`'.'+'team'`, `${D}am`, globs, `base64 -d`) passes, and the known bypasses are kept as tests
that expect exit 0. The verdict does not depend on this check: the diff-hash recheck and the
journal cross-check at `TaskCompleted` do (`lib/journal.py`). The real protection is the sandbox's `sandbox.filesystem.denyWrite`, which a plugin cannot ship. The M2 spike showed it blocks every Bash route for every agent type (`docs/research/m2-sandbox-spike.md`), so it is the primary defence and this check is secondary. `on_run_entry.py` checks the settings at run start. Recommended project `.claude/settings.json`:

```json
{ "sandbox": { "enabled": true, "allowUnsandboxedCommands": false,
    "filesystem": { "denyWrite": [".team", ".claude/settings.json", ".claude/settings.local.json"] } } }
```

Only the forms the spike tested count as coverage: `".team"` or `".team/**"`, and the two exact settings paths, in the project or local settings. `"./.team"`, absolute paths and other globs are reported as not covering. No `excludedCommands`: any entry reopens every path.

