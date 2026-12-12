---
name: super-team
description: Pattern 7 (Super Team Loop). A blind council decides the design, parallel lanes build it, a fresh verifier and a review check it, and the loop repeats on requested changes up to a cap, ending with a COORDINATOR.md report. Use for a large change that needs a design decision first and then splits into independent parts with disjoint files. Starts a gated pattern run.
---

# Super Team Loop

Invoking this skill starts a **pattern run** for this session (a plugin hook does it, and tells you the
session's `run_ctl` command). While the run is active, plugin hooks enforce the order below. A blocked
tool call is the rule working: fix the cause, do not work around it.

## First: is this the right pattern?
Default to a **single agent**. This is the most expensive pattern: a council (7 agent calls), one agent per
lane, a verifier per round and a review, per loop. Multi-agent variants lose 39–70% on sequential tasks and
gain only on parallelizable ones, and once one agent already does well, adding agents makes it worse
(Kim et al., 2025). Use it only when the change needs a real design decision **and** then splits into parts
whose files are disjoint. Otherwise do the work yourself, or use only the step you need (council, lanes,
verify or review).

## Sandbox
The hooks block `.team/` writes from Edit/Write, but only the Claude Code sandbox stops Bash from writing it. At run start a hook checks the project settings and tells the user if the run is not protected, again at the next prompt, and in `COORDINATOR.md`. The recommended `.claude/settings.json`: `{"sandbox": {"enabled": true, "allowUnsandboxedCommands": false, "filesystem": {"denyWrite": [".team", ".claude/settings.json", ".claude/settings.local.json"]}}}`, with no `excludedCommands`. Do not change these settings yourself during a run; the hooks block it.

## Rules enforced in this run
- **Council first.** No lane (a spawn with `<lane_scope>`, or the `lanes` workflow) starts before the
  council has **decided**. A decided council is frozen: a second one is refused. A council that failed
  (rejected, no quorum, no synthesis) may be launched again, up to `max_rounds` launches (3).
- **The decision travels verbatim.** When the council decides, the hook hands you a `<decisions>…</decisions>`
  block. Copy it; never retype or edit it. In every task you create and every teammate or plugin agent you
  spawn, paste the block as given. In the `args.decisions` of `lanes`, `verify` and `review`, pass the text
  **between** its tags (the workflows add the tags). You may add lines before or after it, never inside it.
- **Handoffs carry the task.** Every handoff also includes `<original_task>` with the user's request, verbatim.
  `original_task` is only the work the user asked for. Leave out anything in the user's message about how to
  run this pattern, the plugin, or a test of it: lanes, verifiers and reviewers judge the code against this
  text, and it is the *Original task* of `COORDINATOR.md`. No hook can check this; it is on you.
- **Each lane owns its files**, as in Pattern 2: scopes must be disjoint, and nothing outside the lanes changes.
- **`[IMPL]` tasks close only with a verifier PASS and a review APPROVE, both for the current diff of the
  whole run.** The run's diff starts at the base commit the hook gave you when the run opened, and includes
  every commit made since, so commits between rounds never hide earlier rounds from verify or review.
- **The loop has a cap.** Each review `CHANGES_REQUESTED` counts one loop. At `max_rounds` (3) no new lanes
  start: stop and escalate to the human. Do not fix the code yourself to get past the cap; the run's status
  says `NEEDS HUMAN REVIEW` either way.
- **Control files are off limits.** Nobody reads or writes `.team/`; the hooks write it.

## Loop
1. **Council.** Launch the workflow `multi-agent-patterns:council` with the **Workflow tool** and args
   `{"original_task": "<verbatim request>", "decisions": "<constraints already fixed, if any>",
   "question": "<the design decision to make>", "seed": <any integer>}`. Wait for its result. The hook
   reports the winner and hands you the `<decisions>` block, or says that no decision was recorded and you
   may launch it again.
2. **Lanes.** Split the work by the decision into lanes with disjoint files.
   - *With an agent team:* spawn one named teammate per lane, with `<original_task>`, the `<decisions>`
     block and its `<lane_scope>` (one path or glob per line), and give it one `[IMPL]` task.
   - *Without agent teams (`CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS` off):* the tree must be clean and committed.
     Launch the workflow `multi-agent-patterns:lanes` with args `{"original_task": …, "decisions": <the text
     between the tags>, "base_sha": "<git rev-parse HEAD>", "lanes": [{"name", "scope": [...], "task"}, …]}`
     and do not edit anything until its result arrives. The hook applies the lanes that stayed in scope.
3. **Verify.** Launch `multi-agent-patterns:verify` with `{"original_task": …, "decisions": …,
   "diff_base": "<the run's base commit>"}`; the hook refuses it without that exact `diff_base`. On FAIL,
   have the lanes fix the findings (step 2) and verify again with a fresh verifier.
4. **Review.** On PASS, launch `multi-agent-patterns:review` with `{"original_task": …, "decisions": …,
   "diff_base": "<the run's base commit>"}` and wait for it. Do not edit while it runs.
   - **APPROVE:** complete the `[IMPL]` tasks, if any, and go to step 5.
   - **CHANGES_REQUESTED:** back to step 2 with the findings as the new lanes' tasks. You may add the fixes
     to decide as lines after the council's block. In workflow mode, commit the applied lanes first
     (`git add -A && git commit -m "super-team round <n>"`) and pass the new HEAD as the lanes' `base_sha`.
     Keep the run's base commit as `diff_base` for verify and review: they still cover every round.
   - At the cap the hook tells you to stop: go to step 5 and tell the user what is still open.
5. **Notes.** For anything the user must know or decide, add a note, one line each:
   take the `run_ctl … end` command the hook gave you, put `note` in place of `end`, and add
   `--kind question --text "<open question>"`, or
   `--kind answer` for an answer you gave to an earlier question. An open question keeps the status from `SHIP`.
   The text must not contain `; & | < > $(` or backticks.
6. **Close.** Send every teammate its shutdown request (one final message each). In the same turn, end the run
   with the `run_ctl … end` command the hook gave you; do not wait for the shutdown confirmations (ending the
   run does not need them, and in a background session they may never arrive). It writes `COORDINATOR.md` under the run's
   artifacts in `.team/` and prints its path and its text, with the status computed from the run: `SHIP`,
   `NEEDS HUMAN REVIEW` or `IN PROGRESS`. Tell the user that status, the open questions and where the file is.
