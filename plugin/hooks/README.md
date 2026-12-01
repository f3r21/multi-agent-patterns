# hooks/

The enforcement layer (ADR-0008). Plugin hooks load in every session, so **every gate is a no-op
unless this session has an active pattern run** in `<project>/.team/runs/<session_id>.json`.
A run starts only when a `multi-agent-patterns:*` skill or workflow is invoked. A run older than
`ttl_hours` (`config.json`) is ignored, so a crashed run fails open for ordinary work.

| Event (matcher) | Script | Role |
|---|---|---|
| `UserPromptExpansion`, `PreToolUse` (`Skill\|Workflow`) | `on_run_entry.py` | Start the run. For `verify`, store `pending_verify = {tool_use_id, diff_sha}` |
| `PostToolUse` (`Workflow`) | `on_workflow_launched.py` | Add `task_id` / `run_id` / `transcript_dir` to `pending_verify` |
| `UserPromptSubmit` | `on_verdict.py` | Persist the `/verify` verdict from its `<task-notification>` (the only verdict writer) |
| `PreToolUse` (`Agent`), `TaskCreated` | `gate_handoff.py` | Pattern 6: `<original_task>` + `<decisions>` in every handoff |
| `PreToolUse` (`Edit\|Write\|MultiEdit\|NotebookEdit\|Bash`) | `gate_control_files.py` | Nobody touches `.team/`; only the lead may run `run_ctl.py` |
| `TaskCompleted` | `gate_task_completed.py` | Pattern 1: `[IMPL]` needs a PASS bound to the current diff hash |
| `SessionStart` | `on_session_start.py` | On fork/resume, suggest `run_ctl adopt` for a parent's live run |
| `SessionEnd` | `on_session_end.py` | End the run (does not fire on a crash; the TTL covers that) |

- `lib/run_state.py`: the run state API (`guarded_run`, `start`, `update`, `end`, `adopt`), with `flock` and atomic writes.
- `lib/diff_hash.py`: hash of tracked diff vs `HEAD` + untracked files, ignoring `.team/` and `.claude/`.
- `run_ctl.py`: the lead's CLI (`end`, `adopt`, `status`). It cannot write verdicts.
- One script per event, because hooks matching the same event run concurrently.
- No environment variables for configuration. Paths come from the payload or `CLAUDE_PROJECT_DIR`, and tunables come from `config.json`.

Pattern 2 ownership (lanes, `git status` backstop) arrives in M2 (ADR-0002).
