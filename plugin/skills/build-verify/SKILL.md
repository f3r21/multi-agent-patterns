---
name: build-verify
description: Pattern 1 (Builder + Verifier) with Pattern 6 handoffs. Use when a change must be checked by a fresh, independent verifier before it counts as done, alone or with an agent team. Starts a gated pattern run.
---

# Builder + Verifier

Invoking this skill starts a **pattern run** for this session (a plugin hook does it, and tells you the
session's `run_ctl` command). While the run is active, plugin hooks enforce the rules below. A blocked
tool call is the rule working: fix the cause, do not work around it.

## Sandbox
The hooks block `.team/` writes from Edit/Write, but only the Claude Code sandbox stops Bash from writing it. At run start a hook checks the project settings and tells the user if the run is not protected. The recommended `.claude/settings.json`: `{"sandbox": {"enabled": true, "allowUnsandboxedCommands": false, "filesystem": {"denyWrite": [".team", ".claude/settings.json", ".claude/settings.local.json"]}}}`, with no `excludedCommands`. Do not change these settings yourself during a run; the hooks block it.

## Rules enforced in this run
- **Handoffs carry the task verbatim.** Every task you create, and every teammate or plugin agent you
  spawn, must include both blocks:
  ```
  <original_task>
  {the user's request, copied verbatim}
  </original_task>
  <decisions>
  {contracts, conventions and choices already made, and rejected alternatives}
  </decisions>
  ```
- **Implementation tasks are gated.** A task whose subject contains `[IMPL]` can complete only after a
  verifier PASS for the **current** diff. Any edit after the PASS makes it stale.
- **Control files are off limits.** Nobody reads or writes `.team/` (the lead included). Verdicts are
  written by a hook, never by an agent.

## Loop
1. Build the change: yourself, or with teammates (each one's task subject starts with `[IMPL]`).
2. Launch the verifier with the **Workflow tool** (not as a typed slash command, so the hook can bind the
   verdict to the diff): workflow `multi-agent-patterns:verify` with args
   `{"original_task": "<verbatim request>", "decisions": "<decisions>", "test_command": "<optional>"}`.
   Do not edit anything until its result arrives. A change while it runs discards the verdict.
3. A hook records the verdict and reports it to you.
   - **PASS:** complete the `[IMPL]` tasks and go to step 5.
   - **FAIL:** fix the findings and go back to step 2. Each round uses a fresh verifier.
4. Stop after `max_rounds` FAIL verdicts (3, set in the plugin's `hooks/config.json`). The hook will say
   so, and it refuses any new verification in this session until the user answers. Report the last
   findings to the user and ask how to proceed, instead of looping further.
5. Shut down any teammates you spawned (one final message each), then end the run with the `run_ctl …
   end` command the hook gave you when the run started.
