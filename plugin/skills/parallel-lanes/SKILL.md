---
name: parallel-lanes
description: Pattern 2 (Parallel Lanes) with hook-enforced file ownership. Use when a change splits into independent parts that touch disjoint files and can be built in parallel, with an agent team or, without one, the lanes workflow. Starts a gated pattern run.
---

# Parallel Lanes

Invoking this skill starts a **pattern run** for this session (a plugin hook does it, and tells you the
session's `run_ctl` command). While the run is active, plugin hooks enforce the rules below. A blocked
tool call is the rule working: fix the cause, do not work around it.

## First: is this parallel work?
Default to a **single agent**. Multi-agent variants lose 39–70% on sequential tasks and gain only on
parallelizable ones, and once one agent already does well, adding agents makes it worse (Kim et al., 2025).
Two agents sharing one task reach about half the success of one agent when they share files (CooperBench).
Use lanes only when the parts are independent **and** each part's files are disjoint from the others'.
Otherwise, do the work yourself.

## Sandbox
The hooks block `.team/` writes from Edit/Write, but only the Claude Code sandbox stops Bash from writing it. At run start a hook checks the project settings and tells the user if the run is not protected. The recommended `.claude/settings.json`: `{"sandbox": {"enabled": true, "allowUnsandboxedCommands": false, "filesystem": {"denyWrite": [".team", ".claude/settings.json", ".claude/settings.local.json"]}}}`, with no `excludedCommands`. Do not change these settings yourself during a run; the hooks block it.

## Rules enforced in this run
- **Handoffs carry the task verbatim.** Every task you create and every lane you spawn includes
  `<original_task>` (the user's request, verbatim) and `<decisions>` (contracts, conventions, choices made).
- **Each lane owns its files.** A lane's scope is a `<lane_scope>` block, one repo-relative pattern per line:
  an exact file (`textkit/slug.py`), a directory ending in `/` (`textkit/notes/`) or a glob (`tests/test_slug*.py`).
  A hook records it; scopes that overlap another lane are rejected. You (the lead) do not implement.
- **Nothing outside the lanes changes.** With lanes in the run, any task completes only if every changed
  file belongs to some lane, whatever tool changed it.
- **Lanes are not verification.** Finished lanes still need a fresh verifier PASS for the combined diff
  before an `[IMPL]` task can complete (Pattern 1): launch `multi-agent-patterns:verify` with the Workflow tool.
- **Control files are off limits.** Nobody reads or writes `.team/`.

## With an agent team
1. Decompose by context. For each lane, spawn a teammate with a `name` and a prompt that contains
   `<original_task>`, `<decisions>` and its `<lane_scope>`. Give each lane one `[IMPL]` task. A docs lane, if any,
   starts after the code lanes.
2. A lane that needs a file outside its scope messages you; reassign scopes instead of letting it edit.
3. When all lanes are done, verify the combined diff (above), then complete the `[IMPL]` tasks.
4. Send every teammate its shutdown request (one final message each), then end the run with the `run_ctl … end`
   command the hook gave you in the same turn. Do not wait for the shutdown confirmations: ending the run
   does not need them, and in a background session they may never arrive.

## Without agent teams (`CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS` off)
1. Commit or stash first: lanes start from a committed base, and the launch is refused on a dirty tree.
2. Launch the workflow `multi-agent-patterns:lanes` with the **Workflow tool** and args
   `{"original_task": "<verbatim>", "decisions": "<decisions>", "base_sha": "<git rev-parse HEAD>",
   "lanes": [{"name": "lane-a", "scope": ["textkit/slug.py"], "task": "<this lane's part>"}, …]}`.
   Do not edit anything until its result arrives: a change to the main tree during the run means nothing is applied.
3. A hook gives each lane its own git worktree at the base commit. When the workflow ends, the hook commits
   each worktree, checks it against the lane's scope, applies the lanes that stayed inside it, rejects the
   others whole, removes the worktrees and tells you the outcome per lane.
4. Verify the applied diff (above). Redo any rejected lane yourself or with a corrected scope.
5. End the run with the `run_ctl … end` command.
