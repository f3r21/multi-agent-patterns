# v1 gaps: guarantees, mechanics and the quality plan

Source: the status table in ADR-0010 (*Status on 2026-12-01* and *Status on 2026-12-03*). Condition 4
(trigger) is met for every pattern. This milestone closes the cheap gaps in conditions 1 and 2, and
plans condition 3 for the patterns that have not been measured.

Branch: `v1-gaps`, from `master`.

## 1. Guarantees still marked "To list" (condition 2)
- ADR-0001 (P1), ADR-0002 (P2), ADR-0005 (P5) and ADR-0006 (P6) each get a `## Guarantees` section,
  in the same shape as ADR-0004 and ADR-0007: a table with the guarantee, the positive test and the
  negative test.
- First map the tests that already exist. Write a new test only where a guarantee has no positive or
  no negative test, and list those new tests in the PR body.
- Do not invent guarantees the code does not enforce. If a guarantee is only a prompt instruction,
  write it under a "Not guaranteed" line instead.

## 2. Mechanics for P1 and P6 (condition 1)
- For each pattern, decide between a mechanics eval case and a documented reason why the hook tests
  already cover the mechanics. Propose one or the other, with the reason, in the plan. Fernando decides.
- P6 is a handoff rule used inside the other patterns. A documented reason is the likely answer.

## 3. P3: map its guarantees to the evals
- ADR-0010 says "the eval mapping is still to be done". Add it.

## 4. Quality plan for P1, P2 and P7 (condition 3). Plan only, no runs
- For each pattern, propose:
  - the task (or tasks) in the arxiv-digest fixture;
  - the grader;
  - the W/OUT arm (one agent);
  - the expected cost, using the real per-run costs in `docs/research/m4-trigger-eval.md` and in the
    ADR-0010 table.
- Follow ADR-0010: calibrate against W/OUT, one hardening round, then the Ceiling exit.
- P7 does not need the trigger: the prompt can name it, because the measure is WITH against W/OUT.
- Write it to `docs/research/v1-quality-plan.md`, then STOP for Fernando's approval before any run.

## Update at the end
- The ADR-0010 status table: a new "Status on <date>" with conditions 1 and 2 per pattern.

## Rules
- Plan mode first; list your questions.
- One commit per item.
- Before each commit, show `git diff --stat` and a 3-line summary.
- PR body goes in `plugin/evals/results/pr-v1-gaps.md`.

## Status (2026-12-07)
Done on `v1-gaps`. Hook tests are green and `claude plugin validate --strict` passes at every commit.

| Commit | What |
|---|---|
| `3326a0a` | `max_rounds` escalation flag in code. Fernando's decision: it blocks `verify` and `build-verify` in the session until the user's next prompt, super-team included. Amends ADR-0001 and ADR-0007 |
| `30afa13`, `e0965f6`, `b3ed6b2`, `5702a38` | Item 1: Guarantees in ADR-0001 (V1–V15), ADR-0002 (L1–L20, amendment), ADR-0005 (R1–R21) and ADR-0006 (H1–H9, amendment). No new test failed |
| `51577b2` | Item 2: `verify-mechanics` (P1); documented reason for P6 in ADR-0006 |
| `847d5f7` | Item 3: ADR-0003 Guarantees B1–B21 and the `best-of-n-mechanics` mapping |
| `9e2c533` | Item 4: `docs/research/v1-quality-plan.md`. Plan only, waiting for approval |
| `96bfe0f` | `verify-mechanics` grader calibration fix, refrozen (`case.yaml` `119cf8f`, `scaffold.sh` `10fe44a`) |

`verify-mechanics` is frozen at `96bfe0f`. Expected `diff_sha` is `078f39112f9cc546e8088463b0e23f0b843764b2a81206d778faf65dc9d654e2`. Earlier runs on `51577b2` do not count: the first ran without `--scaffold`, and the second ran under the old graders and its trace was lost. Command:

```
claude plugin eval plugin/evals/verify-mechanics --ablation none --scaffold --keep-temp --no-publish --allow-tools Bash Workflow Skill Read Grep Glob
```

The trace path is `tracePath` in the new `plugin/evals/results/<timestamp>/aggregate-result.json`, which has the form `/private/tmp/e-XXXXXX/out/trace.jsonl`.

**Still open:**
- **Commit F.** Add a new "Status on <date>" section to ADR-0010 with conditions 1 and 2 per pattern, and update its Consequences bullet. It waits for the `verify-mechanics` run on `96bfe0f`:
  - P1: `verify-mechanics` result;
  - P6: documented reason;
  - P2 and P5: guarantees listed;
  - P3: mapping done.
- **PR.** Paste the run result into `plugin/evals/results/pr-v1-gaps.md`. Then Fernando runs `gh pr create --title "v1 gaps: guarantees, verify-mechanics and the quality plan" --body-file plugin/evals/results/pr-v1-gaps.md`.
- **P5 issue.** The text is in `plugin/evals/results/issue-p5-severity-downgrade.md`, for `gh issue create`.
- **Quality plan, waiting on Fernando:**
  - **Q2:** the ADR-0011 confirmation gate refuses an unnamed launch, so P1 and P2 quality prompts must name the pattern. That needs an amendment to ADR-0009's "never names the pattern".
  - **Budget:** about USD 29–49 for P1, P2 and P7. The measuring invocations exceed `--max-cost-usd 5` for P2 and P7, and maybe for P1.
  - **Q1:** tests in the sandbox (stdlib `eval_tests/`).
  - **Q4:** order of the patterns.
