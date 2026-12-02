---
name: best-of-n-pattern
description: Pattern 3 (Best of N). Use when one task can be attempted several times independently and a test-based evaluator (hidden or generated cases) can tell the attempts apart; candidates are frozen by a hook, scored by cases, and only the winner's frozen commit is applied. Starts a gated pattern run.
---

# Best of N

Invoking this skill starts a **pattern run** for this session (a plugin hook does it, and tells you the
session's `run_ctl` command). While the run is active, plugin hooks enforce the rules below. A blocked
tool call is the rule working: fix the cause, do not work around it.

## First: is it worth N attempts?
Default to a **single agent**. Best of N costs about N full implementations plus one evaluator per candidate
(and a judge on ties). It only pays when an evaluator can **discriminate**: hidden or generated cases that some
attempts pass and others fail. If every attempt would pass the same tests, selection is a coin flip, and the
result will say so ("evaluator did not discriminate"). When one agent already solves the task reliably, adding
attempts does not help (Kim et al., 2025).

## Sandbox
The hooks block `.team/` writes from Edit/Write, but only the Claude Code sandbox stops Bash from writing it. At run start a hook checks the project settings and tells the user if the run is not protected. The recommended `.claude/settings.json`: `{"sandbox": {"enabled": true, "allowUnsandboxedCommands": false, "filesystem": {"denyWrite": [".team", ".claude/settings.json", ".claude/settings.local.json"]}}}`, with no `excludedCommands`. Do not change these settings yourself during a run; the hooks block it.

## Two launches
1. **Commit or stash first.** Candidates start from a committed base; the launch is refused on a dirty tree.
2. Launch `multi-agent-patterns:best-of-n` with the **Workflow tool** and args:
   - `original_task`: the user's request, verbatim; `decisions`: contracts, conventions, choices made;
   - `base_sha`: `git rev-parse HEAD`; `seed`: any integer;
   - `test_command`: runs the visible tests from a candidate's root (e.g. `python3 -m unittest discover -s tests`);
   - `case_command`: runs **one** case file from a candidate's root, with `{case}` for its path, which lies outside
     the candidate (e.g. `PYTHONPATH=. python3 {case}`). A case passes when the command exits 0;
   - `models` (optional): default `["opus", "sonnet", "sonnet"]`; `fable` only if asked;
   - `hidden_tests` (optional): repo-relative files, each **untracked and gitignored**, outside `.team/` and
     `.claude/`, at most 16 files of 256 KiB. One file is one case. Without them, a case-writer generates cases;
   - `extra_candidates` (optional): git refs of existing attempts to compete too.
   Do not edit anything until its result arrives: a change to the main tree means nothing is applied.
3. The hook freezes each candidate as a commit, prepares one evaluation copy per candidate and tells you the
   exact args for step 4. Copy them **exactly**: the hook refuses any other.
4. Launch `multi-agent-patterns:best-of-n-select` with those args. Fresh read-only evaluators run the tests and
   cases on each copy; code picks the candidate with green visible tests and the most cases passed; a blind
   judge breaks ties. The hook checks that no copy or case changed, then applies the winner's frozen commit and
   removes every worktree. Without this second launch there is no winner, and the run ends `incomplete`.

## After the result
- **Applied is not verified.** The applied winner changes the diff, so any earlier PASS is stale. Launch
  `multi-agent-patterns:verify` before completing `[IMPL]` tasks.
- Report what the result says: the winner, `decided_by` (`cases`, `judge`, `lines` or `none`), `tie_rate`,
  `discriminating_cases` and `suspect_cases` (generated cases that every candidate failed, left out of the score).
- **Control files are off limits.** Nobody reads or writes `.team/`.
- End the run with the `run_ctl … end` command the hook gave you.
