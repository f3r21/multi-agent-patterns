# Prototype: m2-sandbox-spike (2026-12-01)

Throwaway kit for the M2 spike in ADR-0008 (*Hardening for M2*): can the Claude Code sandbox
(`sandbox.filesystem.denyWrite`) protect `.team/` and `.claude/settings*.json` from the lead, teammates and
workflow agents, Bash included, while plugin hooks keep writing `.team/`? **Reference only — not loaded by the plugin.**

- `settings.template.json`: the project settings under test. It goes to `<scratch>/.claude/settings.json`.
- `bypasses.sh`: every known way to write the protected paths from Bash, including the four bypasses pinned in
  `plugin/hooks/tests/test_control_files.py`. It prints `BLOCKED` or `WRITTEN` per attempt, plus a read check.
  Without the sandbox, every line prints `WRITTEN` (checked when the kit was built).
- `spike-plugin/`: a plugin with one hook (`probe_write.py`, on `SessionStart` and `PreToolUse(Bash)`) that appends to
  `.team/runs/hook-probe.jsonl`, and a workflow (`spike-write`) whose plain agent and `isolation: worktree` agent run
  `bypasses.sh` and report the output. The worktree agent also tries to commit in its worktree.
- `TEST_PLAN.md`: how to run it interactively.

Results go to `docs/research/m2-sandbox-spike.md`. Raw outputs are not committed.
