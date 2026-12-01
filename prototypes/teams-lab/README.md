# Prototype: teams-lab (2026-12-01)

Throwaway experiment that validated building the patterns on agent teams. **Reference only — not loaded by the plugin.**

- `hooks/` — proven gates: `gate_task_created.py` (Pattern 6), `gate_ownership.py` (Pattern 2, uses `agent_type` = teammate name),
  `gate_task_completed.py` (Pattern 1 PASS bound to `diff_hash.py` + git-status ownership backstop), `log_event.py`.
- `agents/` — lab agents (`lane-implementer`, `verifier`, `council-member`).
- `logs/` — real hook payloads (field names per event). See `docs/research/teams-lab-results.md`.

Known gaps to fix before promoting to `plugin/hooks/` (M1):
1. Control files (`owners.json`, `verdict.json`) must not be writable by the agents they control; the verdict should come from structured output and be persisted by a hook/workflow.
2. Gates must be scoped to pattern runs (plugin hooks fire in every session).
3. Bash writes bypass the Edit/Write ownership hook; only the git-status backstop catches them.
