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
