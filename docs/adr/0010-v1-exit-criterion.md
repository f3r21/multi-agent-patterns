# ADR-0010: v1 exit criterion per pattern

- **Status:** accepted
- **Date:** 2026-12-01
- **Pattern:** cross-cutting (release criterion for #1–#7)

## Context
SCOPE.md §1 defined v1 success as "every pattern has `claude plugin eval` cases that beat the no-plugin baseline". The evidence so far shows that this criterion cannot be met for at least one pattern, and that it measures the wrong thing for others:

- **Capability ceiling.** Kim et al. (SCOPE.md §3.1) find that once a single agent already does well (~45%), adding agents makes results worse. Pattern 5 reached that ceiling twice (ADR-0009, Evidence):
  - `review-textkit-notes` (~75 lines, 1 file): W/OUT found all 3 defects in 3/3 runs.
  - After one round of hardening, `review-arxiv-listener` (511 lines, 8 files): W/OUT 1.0, 3/3 defects, 0 decoys.

  The baseline cannot be beaten on detection when it already scores 1.0.
- **Measured on secondary axes, the pattern lost.** In the guided measurement (`review-arxiv-listener-guided`, `--runs 3`), both arms scored **1.0 ± 0**. WITH cost **USD 1.66 vs 0.85** for W/OUT (0.184 vs 0.094 per detected defect).
- **Discovery.** In that same measurement the model launched the review workflow in **0/3** runs, even when told to use a code-review workflow if one was available. A plugin workflow is not discovered from its description alone, so a quality Δ for an untriggered pattern measures discovery, not the pattern.
- **What the patterns are actually for.** Several patterns exist to *guarantee* something: a fresh verifier, a PASS bound to the diff hash, disjoint ownership, a blind selection, a verbatim handoff. Those guarantees are enforced by hooks and code (CLAUDE.md rule 1), and they are tested directly, not through a quality score.

A release criterion has to accept an honest "no gain in quality, here is what it guarantees and what it costs", and must never reward tuning a case until the plugin wins (ADR-0009, *Calibrate → freeze → measure*).

## Decision
A pattern **passes v1** when it meets all four conditions below.

1. **Mechanics.** On the release commit:
   - every grader of the pattern's `mechanics` eval cases passes, and
   - the hook unit tests pass (`python3 -m unittest discover -s plugin/hooks/tests`, ADR-0009 layer b).

   Patterns with an agent-team carrier also need their layer (c) checklist run once (e.g. `docs/research/m2-lanes-interactive.md`).
2. **Guarantees.** The pattern's ADR lists each guarantee it gives. For each one it names a test or eval that exercises it in the **positive** (the rule allows what it should) and in the **negative** (the rule blocks or detects the violation). A guarantee without both is not claimed.
3. **Quality**, one of two:
   - **(a) Measured gain.** A quality case is calibrated on the W/OUT arm only, frozen, and measured with `runs ≥ 3`. Its Δ must exceed the spread of the W/OUT arm (ADR-0009, *Pass criterion per pattern*).
   - **(b) Ceiling exit.** The baseline sits at the capability ceiling after **one round of hardening**, the same rule as ADR-0009, *Ceiling exit*. The pattern then reports the secondary axes from the same runs: false positives, run-to-run consistency and USD per unit of result. Its ADR states that the pattern's value is its guarantees and its measured cost, **not** quality.

   > **Amendment (2026-12-07).** The gain in (a) now needs Δ > max(sd_W/OUT, 1/n_scoring), and runs are not raised after a tie (ADR-0009, *Pass criterion per pattern*, amendment of 2026-12-07). Calibration may use an empty plugin, with both arms as baseline samples (ADR-0009, *Calibrate → freeze → measure*, amendment of the same date).

   Either way, a measured Δ ≤ 0 is reported as it is. A case is never re-calibrated after a WITH arm has been seen.
4. **Trigger.** If the pattern depends on the model discovering it on its own, the discovery finding is recorded (as ADR-0009 did for Pattern 5). The quality measurement then waits for the explicit trigger of M4 (the recommender skill and confirmation gate, ADR-0011) and does not block v1. The pattern still has to meet conditions 1 and 2.

v1 as a whole also keeps the rest of SCOPE.md §1: fleet governance (REGISTRY, CHANGELOG, FEEDBACK, usage metrics) and `COORDINATOR.md`.

> **Amendment (2026-12-07).** v1 is now A + C: the four conditions above for every pattern (quality, condition 3, included) and publication (`docs/milestones/v1-plan.md`, *Decisions*). Fleet governance (REGISTRY, CHANGELOG, FEEDBACK, the fleet skill), usage metrics and dogfooding the 7 patterns in arxiv-digest move to **v1.1** and no longer block v1. `COORDINATOR.md` stays in v1: Pattern 7 writes it and is already built (ADR-0007). SCOPE.md §1, §2 and §8 changed with this amendment. Status moved from proposed to accepted on the same date.

### Status on 2026-12-01
| # | Pattern | 1. Mechanics | 2. Guarantees | 3. Quality | 4. Trigger |
|---|---|---|---|---|---|
| 1 | Builder + Verifier | Hook tests only; no `mechanics` eval case yet | To list in ADR-0001 | Not measured | Not recorded |
| 2 | Parallel Lanes | `lanes-mechanics` passed (all 6 graders, `results/pattern-2-mechanics-m2b.json`); layer (c) checklist run on 2026-12-02 (`docs/research/m2-lanes-interactive.md`) | To list in ADR-0002 | Not measured | Not recorded |
| 3 | Best of N | `best-of-n-mechanics` passed (all 8 graders in 3/3 runs, `results/pattern-3-mechanics.json`) | Listed in the *Enforcement* section of ADR-0003, with tests in `test_best_of_n*.py`; the eval mapping is still to be done | **(b) Ceiling exit**: W/OUT 1.0 in round 0 and in round 1 (after hardening); about USD 0.15 per task for one agent, vs USD 0.41–0.54 per mechanics run; winner never `cand-bad` (3/3); `decided_by` judge 3/3 | Recorded: WITH launched the workflow 0/2 times; quality pending a below-ceiling task or the M4 trigger |
| 4 | Council | `council-mechanics` passed (all 5 graders in 3/3 runs after the record-first fix, `results/pattern-4-mechanics-2.json`) | G1–G7 in ADR-0004 *Guarantees*, each tested in positive and in negative (`test_council_workflow.py`, `test_council.py`, `test_workflow_entry.py`) | **(b) Ceiling exit**: W/OUT 1.0 in round 0 and in round 1 (after hardening); about USD 0.31–0.33 per decision for one agent, vs USD 0.31–0.45 per council run (7 agent calls); winner seat 0 in 2/3 runs and seat 2 in 1/3 with seed 5, `tie_break` none 3/3 | Recorded: WITH launched the workflow 0/2 times; quality pending the M4 trigger |
| 5 | Specialist Reviewers | `review-mechanics` passed (all 4 graders, `results/pattern-5-mechanics-m2b.json`) | To list in ADR-0005 | **(b) Ceiling exit**: 1.0 ± 0 in both arms, USD 1.66 vs 0.85 | Recorded: 0/3 workflow launches; quality pending the M4 trigger |
| 6 | Verbatim + Decisions | Hook tests only | To list in ADR-0006 | Not applicable: it is a handoff rule, not an output | — |
| 7 | Super Team Loop | `super-team-mechanics` passed all 10 graders after the case fix (USD 1.13, `results/pattern-7-mechanics-2.json`). The first run passed 9/10: `tests-intact` was a false negative from Apple git's stderr. Layer (c) checklist run on 2026-12-02 (`docs/research/m3-super-team-interactive.md`): every gate held (S1–S4, verdicts on the run's base, notes, hygiene); S5 left to `LoopCapS5Test`. It found 3 defects, fixed after the run: team lanes shown as `spawned`, `run_ctl status` without the computed status, and meta-instructions in `original_task` | S1–S5, B (verdicts cover the whole run) and C1–C4 in ADR-0007 *Guarantees*, each tested in positive and in negative (`test_super_team.py`, `test_coordinator.py`, `test_diff_hash.py`, `test_control_files.py`, `test_lanes.py`, the workflow tests) | Not measured in M3: waits for the M4 trigger | Not measured for Pattern 7, because the mechanics prompt names the skill. Patterns 4 and 5 were launched 0/2 and 0/3 times when not named, so its quality waits for the M4 trigger |

### Status on 2026-12-03: condition 4 (Trigger)
The M4 trigger (ADR-0011: recommender skill, session rule and confirmation gate) was measured on held-out prompts, with the calibration frozen at `1e7efdf` (`docs/research/m4-trigger-eval.md`, *Results*). Each indirect prompt names no pattern and was run 3 times on each model. **Condition 4 is met.** Every pattern's discovery finding is now recorded, and the quality measurements no longer wait for a trigger. Columns 1–3 are unchanged from the table above.

| # | Pattern | 4. Trigger |
|---|---|---|
| 1 | Builder + Verifier | Indirect I7 (`verify`): with the session rule, recommended 3/3 on Sonnet and 3/3 on Opus; without it, 0/3 on each. Direct D2 (dev): 3/3 in both arms |
| 2 | Parallel Lanes | Indirect I6: with the rule 3/3 on each model; without it 0/3. **Direct D6 regressed with the rule**: 0/3 on Sonnet and 1/3 on Opus, against 3/3 without it, because the model explored first. Follow-up: `docs/milestones/m4-direct-launch-regression.md` |
| 3 | Best of N | Indirect I8: with the rule 3/3 on each model; without it 0/3. Direct D5: 3/3 in both arms |
| 4 | Council | Indirect I9: with the rule 3/3 on each model; without it 0/3. Direct D4: 3/3 in both arms |
| 5 | Specialist Reviewers | Indirect I10: with the rule 3/3 on each model; without it 0/3. Direct D3 (dev): 3/3 in both arms |
| 6 | Verbatim + Decisions | Not applicable: a handoff rule inside the other patterns, never launched on its own |
| 7 | Super Team Loop | Not recommended by design: the recommender's tree leaves it out (ADR-0011). It runs only when the user names it, and the confirmation gate enforces that |

Across all patterns, with the rule: indirect 15/15 on each model, near-miss false recommendations 0/15 on each model. Without the rule: 0/15 on each model.

### Status on 2026-12-07: conditions 1 and 2 (v1-gaps)
Milestone `docs/milestones/v1-gaps.md`. **Conditions 1 and 2 are now met for every pattern.** Columns 3 and 4 are unchanged from the tables above; the quality plan for Patterns 1, 2 and 7 is `docs/research/v1-quality-plan.md` (not yet run).

| # | Pattern | 1. Mechanics | 2. Guarantees |
|---|---|---|---|
| 1 | Builder + Verifier | `verify-mechanics` passed all 7 graders in 3/3 runs (`--runs 3`, result `2026-12-07T15-24-51-097Z`, USD 0.37, 62 s, Claude Code 2.1.337, case frozen at `3a9c78c`). In each run the verifier returned PASS (two runs with one nit each); the hook recorded an uncoerced PASS in round 1, bound to its launch and to the scaffold's diff (`diff_sha` `078f3911…54e2`), checked by hand in each kept trace. This replaces the earlier single run (USD 0.25, 23 s), which does not count alone. A still earlier run on `0b5f47d` does not count either: its graders accepted PASS or FAIL for any hash | V1–V15 in ADR-0001 *Guarantees*, including the `max_rounds` escalation added in this milestone |
| 2 | Parallel Lanes | `lanes-mechanics` passed all 6 graders in 3/3 runs (`--runs 3`, result `2026-12-07T16-10-39-950Z`, USD 0.41, 79 s, Claude Code 2.1.337). In each run the lanes result came back bound to its launch, the 4 tests (which need both lanes) passed, `git worktree list` showed only the main tree, and the lead made no Edit or Write call, checked by hand in each kept trace | L1–L20 in ADR-0002 *Guarantees* |
| 3 | Best of N | Unchanged: `best-of-n-mechanics` | B1–B21 in ADR-0003 *Guarantees*, with each `best-of-n-mechanics` grader mapped to the guarantees it exercises |
| 4 | Council | Unchanged | Unchanged: G1–G7 |
| 5 | Specialist Reviewers | `review-mechanics`, recalibrated and frozen at `3371a26` (ADR-0009), passed all 5 graders in 3/3 runs (result `2026-12-07T16-49-53-551Z`, USD 0.83, 102 s, Claude Code 2.1.337). The graders require the hook's record, copied by the lead, to be an uncoerced CHANGES_REQUESTED for the scaffold's diff (`a3ecb45ce023`) with the slug-collision overwrite in `textkit/notes.py` as a confirmed blocker. In each run the review result came back bound to its launch and the hook line had that hash, no coercion and that blocker, checked by hand in each kept trace. This replaces the earlier runs, whose verdict grader accepted any verdict | R1–R21 in ADR-0005 *Guarantees*. A confirmed blocker or major downgraded to a nit can produce APPROVE: listed under *Not guaranteed*, with an issue to measure how often it happens |
| 6 | Verbatim + Decisions | No eval case, by documented reason (ADR-0006, *Mechanics*): no `claude -p` eval reaches `gate_handoff`, so the hook tests cover it; revisit when `-p` can spawn teammates | H1–H9 in ADR-0006 *Guarantees* |
| 7 | Super Team Loop | `super-team-mechanics` re-run on this branch, because `on_run_entry` and `on_verdict` changed (the escalation flag also applies to super-team runs, ADR-0007): all 10 graders passed in 3/3 runs (`--runs 3`, result `2026-12-07T16-03-53-988Z`, USD 1.99, 373 s, Claude Code 2.1.337). In each run the four workflows launched in order and each result came back bound to its launch, the tests passed and were unchanged, and no worktree was left, checked by hand in each kept trace. COORDINATOR.md said SHIP in one run and NEEDS HUMAN REVIEW in two, because the lead recorded open questions. The PASS and APPROVE verdicts are self-reported by the lead; the run record was not inspected. This replaces the earlier single run (USD 1.21, 129 s) | Unchanged, plus the escalation row added to ADR-0007 |

All the eval runs above report Claude Code 2.1.337 in their `aggregate-result.json`. The Pattern 2 and 7 runs ran at `225ea36` with `--runs 3` on the command line, before the cases' `runs` line changed to 3 in `c26bae9`; prompts, graders and scaffolds are the same.

### Status on 2026-12-07: condition 3 for Pattern 1
Case `quality-p1-reply-ranges` (frozen at `e7d026a`, hashes in ADR-0009), measured with `--runs 3 --ablation with-without`, lead Sonnet, judge Opus (result `2026-12-07T22-34-07-757Z`, USD 5.47). Rules: `docs/milestones/v1-next.md`, *P1 pre-registered rules*, applied as written.

| # | Pattern | 3. Quality |
|---|---|---|
| 1 | Builder + Verifier | **(b) Ceiling exit, "no measured gain".** The baseline stayed at 1.0 after one hardening round (rules 8 and 9). Measurement: WITH 1.00 ± 0, W/OUT 1.00 ± 0 on 11 scoring graders, so Δ = 0 with sd_W/OUT = 0, below the threshold max(sd_W/OUT, 1/11) ≈ 0.091. Pattern followed in 3/3 runs (`verify-launched`, `verify-result-arrived`, `run-opened` passed in each). Secondary axes: 0 rule violations per run in both arms, spread 0; agent cost per satisfied rule USD 0.062 WITH vs 0.008 W/OUT (**7.4×**; USD 0.112 vs 0.054 including the judge) |

- **Versions.** Calibration round 0 and its probes ran on Claude Code 2.1.337; the round-1 probes, the round-1 calibration that froze the case, and all 6 measuring runs ran on 2.1.339 (`aggregate-result.json` and each trace's `init`).
- **Caveat: the verifier's verdicts are self-reported.** The verify notification reaches the eval trace without its result, so the PASS/FAIL sequence per run (FAIL → PASS; FAIL → FAIL → PASS; FAIL → FAIL → PASS) comes from the lead's final summary, as for Pattern 7's verdicts (`docs/milestones/v1-next.md`). The graders confirm only that the verifier was launched and that its result arrived.
- **Not pre-registered, no claim:** in every WITH run the verifier's FAIL verdicts named edge cases that no grader covers, some of which the prompt does not define (`docs/milestones/v1-next.md`, *P1 result*). They do not change the score, and this ADR claims nothing from them.

## Enforcement
Not applicable: this ADR defines the release criterion. Its rule against tuning toward a win is ADR-0009's *Calibrate → freeze → measure*, applied per case.

## MAST failure modes addressed
- FM-3.3 Incorrect verification, applied to ourselves: a criterion that only counts Δ > 0 would reward graders and cases tuned until the plugin wins. Condition 3 forbids that, and condition 2 tests each guarantee in both directions.

## Evidence
ADR-0009, *Evidence*: the two Pattern 5 calibrations (W/OUT at 1.0), the guided measurement (1.0 ± 0 in both arms; USD 1.66 vs 0.85; 0/3 workflow launches, 2/3 runs with ad hoc plugin agents), and the second empty-plugin smoke, where a brittle grader alone produced Δ = −0.25.

## Consequences
- A pattern can pass v1 without beating the baseline on quality. Its README entry then says so, with its cost, instead of claiming a gain.
- Conditions 1 and 2 add work to every ADR: listing the guarantees with positive and negative tests. Done for every pattern ADR on 2026-12-07 (v1-gaps).
- Patterns 1 and 6 needed a `mechanics` eval case, or a documented reason why hook tests cover them fully, before release. Done on 2026-12-07: `verify-mechanics` for Pattern 1, a documented reason in ADR-0006 for Pattern 6.
- Quality measurements for discovery-dependent patterns move to M4 (ADR-0011). Until then, those patterns ship on their guarantees and cost.
