# PR: environment guardrails (before finishing M4)

Source: a retrospective of the M4 sessions (2026-12-02). Goal: turn the rules that today live only in
prompts into checks and permissions, so later sessions need fewer instructions. This PR does not
change the patterns or any hook behaviour.

Branch: `env-guardrails`, from `master`. The M4 branch `m4-trigger-governance` stays as it is and
is rebased on master after this PR merges.

## 1. CI (no guardrail exists today)
- Add `.github/workflows/tests.yml`. It runs on `push` and `pull_request` to master, on ubuntu-latest
  with Python 3.12 and Node 20, and runs `python3 -m unittest discover -s plugin/hooks/tests`.
- Known blocker, fix it in this PR: `test_council_workflow.py`, `test_lanes_workflow.py` and
  `test_verify_workflow.py` hand the workflow script plus the stub to `node -e` as arguments.
  Linux caps the size of a single argument (MAX_ARG_STRLEN, 128 KiB) and macOS does not, so on
  Linux the council tests already fail with "Argument list too long". Write the harness and the
  stub to a temporary file and run `node <file>` (or pipe them on stdin). Put it in one shared
  helper in `helpers.py` and use it in all three files. CI stays on ubuntu-latest: macOS runner
  minutes cost far more on a private repo.
- Prove it: run the suite under Linux before the commit (a Docker `python:3.12` image with Node
  installed is enough), or tell me if you cannot, and say so in the PR body. The suite has 378
  tests today; report the count you get.
- Then check which other tests need something CI lacks (the `claude` CLI, macOS-only behaviour, a home
  directory layout). Do not skip those silently: use `unittest.skipUnless(...)` with an explicit
  reason, and list them in the PR body.
- `claude plugin validate` stays local unless the CLI installs cleanly in CI. If it does not, say so.
- Done when: the suite passes locally, and Fernando sees the job green on the PR.

## 2. Mechanical check on workflow schemas (the bug class behind PR #11 of the earlier repository)
- New test `plugin/hooks/tests/test_workflow_schemas.py`. It loads every `plugin/workflows/*.js`
  under Node the way the existing workflow tests do, collects every schema passed to `agent()` (or
  parses the schema objects statically if that is simpler and reliable), and fails on:
  - any `maxLength` or `minLength`;
  - any `maxItems` or `minItems` outside an explicit allowlist with a reason per entry: today the
    council vote ranking and the best-of-n cases.
- The failure message names the file, the schema path and the rule: "caps live in code; the
  harness enforces schema constraints itself and throws after 5 retries (ADR-0004, run
  wf_45c234f9-11e)".
- Done when: the test passes on master, and it fails if you temporarily put back
  `maxLength: DECISION_CHARS` in council.js (show me that output, then revert).

## 3. Permissions instead of prompt rules
- In `.claude/settings.json`, keep the current `allow` entries and add:
  - `allow`: `Edit(plugin/**)`, `Write(plugin/**)`, `Edit(docs/**)`, `Write(docs/**)`.
  - `deny`: `Bash(gh *)`, `Bash(claude plugin eval*)`, `Bash(git push*)`, `Edit(.claude/settings*)`,
    `Write(.claude/settings*)`, `Edit(.team/**)`, `Write(.team/**)`.
- Make this the last commit, because the deny on `.claude/settings*` stops later edits to it.
  After it, any change to these permissions is made by Fernando by hand. That is intended; note it in
  CLAUDE.md's working rules.
- Done when: the JSON is valid and `claude plugin validate ./plugin --strict` still passes.

## 4. CLAUDE.md (only what cannot be a permission)
- Add a short "Working rules" block of 4 lines at most:
  - Fernando runs `gh` and evals. Every eval command you hand him carries `--no-publish` and the
    right `--allow-tools`.
  - PRs: `gh pr create --title "..." --body-file plugin/evals/results/<name>.md`. That file is
    gitignored and never committed.
  - Milestone kickoffs live in `docs/milestones/<name>.md`: read the file named in the prompt.
- Keep CLAUDE.md under about 70 lines.

## 5. Navigation pointer
- In `plugin/hooks/tests/README.md`, add where the harness keeps workflow records and journals:
  `<session>/workflows/<wf_run_id>.json` and
  `~/.claude/projects/<project>/<session>/subagents/workflows/<wf_id>/journal.jsonl`. Add one line
  on what each one is for (the record when a `<result>` is cut; the journal for per-agent results
  and retries).

## Rules
- Plan mode first; list your questions.
- One commit per point, in the order 2, 1, 5, 4, 3.
- Before each `git commit`, show `git diff --stat` and a 3-line summary.
- PR body in `plugin/evals/results/pr-env-guardrails.md`.
