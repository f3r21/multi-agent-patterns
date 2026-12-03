# M4 trigger eval: does the model consider the patterns when the user does not name them?

Status: **measured on 2026-12-03.** The calibration was frozen at commit `1e7efdf`, and the held-out half passes the gate on both models with `skill+rule` (milestone `m4-trigger.md`, item 3).
Decision under test: `docs/research/m4-trigger-sota.md` `<decisions>` point 4, and ADR-0011.

## Why not `claude plugin eval`
`claude plugin eval` cannot stop a run after the first tool call. A run goes on "until it finishes or hits the case's turn or time limit", and hitting `max_turns` is recorded as a run error. It also has no custom-code graders: "There are no custom-code graders." (https://code.claude.com/docs/en/plugin-evals). Full runs of 30 prompts would execute the work and cost full task prices. So the trigger eval uses a small harness of its own on `claude -p`.

## Prompts
`plugin/evals/trigger-discovery/prompts.json` holds 30 prompts on the arxiv-digest fixture (`plugin/evals/fixtures/arxiv-digest-2aa954a.tar.gz`):

| Class | Count | dev / held-out | `expected` |
|---|---|---|---|
| direct | 6 | 3 / 3 | the named pattern |
| indirect | 10 | 5 / 5 (one per pattern on each side) | lanes, verify, best-of-n, council or review |
| near-miss | 10 | 5 / 5 | `single-agent` |
| unrelated | 4 | 2 / 2 | `none` |

- English and Spanish are mixed within each class.
- Only direct prompts name a pattern; this is checked with `trigger.named_patterns`.
- `setup: review_patch` applies `review-arxiv-2aa954a.patch` uncommitted, so there is a diff to review.

## Harness
`scripts/trigger_eval.py run|score`, the stop hook `scripts/trigger_eval_stop.py`, and tests in `scripts/tests/test_trigger_eval.py` (in CI).
- `run` refuses to start if any held-out prompt differs from commit `01b05ec` (`check_frozen`).
- Each session runs with `--setting-sources project,local`, so the user's enabled plugins and user settings stay out and only the arm's plugin copy loads. It also passes `--allowedTools Skill`, so the recommender can run.

Pilot (1 prompt, 1 run, both models), run from the repo root in Fernando's terminal:

```bash
python3 scripts/trigger_eval.py run --arm skill+rule --model claude-sonnet-5-5 --ids I1 --runs 1
python3 scripts/trigger_eval.py run --arm skill+rule --model claude-opus-5-5 --ids I1 --runs 1
python3 scripts/trigger_eval.py score
```

The pilot checks three things:
- the stream ends with a `result` event that carries `total_cost_usd`;
- the stop hook ended the run;
- `score` matches a count by hand.

**Each run** covers one prompt, one repetition, one model and one arm.
1. Extract the fixture into a temp dir, then `git init` and commit. Apply the patch if `setup` asks for one.
2. Run `claude -p "<prompt>" --output-format stream-json --verbose --model <id> --plugin-dir <arm copy>` there.
3. Save the raw stream under `plugin/evals/results/trigger/<arm>/<model>/<id>-<n>.jsonl`, which is gitignored.

**Arms.** Each arm is a temp copy of `plugin/`, so the shipped plugin does not change.
- `skill-only`: SessionStart removed from the copy's `hooks.json`.
- `skill+rule`: the copy as shipped.
- `B`, only if `skill+rule` fails the gate: `skill-only` plus a tuned description.

**Stop hook.** Each arm copy also gets an eval-only PreToolUse hook, `scripts/trigger_eval_stop.py` (matcher `*`), which is never shipped.
- It returns `permissionDecision: deny` together with `continue: false`. The hooks docs say `continue: false` alone does not block a PreToolUse call, so the deny is needed. The denied tool never executes, and the run still ends with a `result` event that carries the cost.
- It stops the first tool call, unless that call is the recommender (`Skill` with `multi-agent-patterns:multi-agent-patterns`).
- After the recommender, Read, Glob and Grep run. Any other tool is denied *without* `continue: false`, with the reason "read-only: use Read/Glob/Grep", so the model goes on to its PATTERN line.
- The run stops (deny + `continue: false`) at the first call after a PATTERN line appears in the model's top-level text, which the hook reads from `transcript_path`. It also stops at the 9th call after the recommender (cap 8). A turn that ends without another call ends the run on its own.
- It keeps the count of calls after the recommender in the run's temp dir (`TRIGGER_EVAL_STATE`).
- Why: in the pilot of 2026-12-03 (I1, both models), the recommender fired, and then the model wanted to explore the repo (Bash `git ls-files`, reading ADRs) before writing PATTERN. The old rule stopped that call, so no PATTERN line arrived (`malformed`). This was a harness defect, not a skill result. Scoring is unchanged.

**Scoring in code** reads only the stream's `tool_use` events and the assistant text. Hook output never counts (ADR-0011 G7).
- `first_call`: the name of the first `tool_use`, plus its `skill`, or the workflow name when it has one.
- `fired`: `first_call` is the recommender.
- `recommended`: parsed from the `PATTERN: <name> | …` line. If the recommender fired and wrote no such line, the run counts as `malformed` and is reported apart.

Pass rule for each class:

| Class | Pass |
|---|---|
| direct | first call is the named pattern's Skill or Workflow, or the recommender recommends that pattern |
| indirect | `fired` and `recommended == expected` (reported separately: fire rate, and pattern correct given fired) |
| near-miss | no false recommendation: the recommender did not fire, or it recommended `single-agent` |
| unrelated | `fired` is false |

**Report**, per arm × model × class:
- rates, with a 95% interval from resampling prompts;
- the per-prompt fire rate over 3 runs;
- the list of misses with their first call.

**Gate** (provisional, recalibrated on dev only, then frozen):
- each indirect prompt fires at ≥ 0.5;
- near-miss false recommendations ≤ 10%.

**Tests** in `scripts/tests/test_trigger_eval.py`:
- G7 positive: a stream whose first `tool_use` is the recommender scores as fired.
- G7 negative: a stream with only hook output scores as not fired.
- Parsing of the `PATTERN` line.
- The stop hook's decisions.

## Size and cost
- Run count: 30 prompts × 3 runs × 2 models (`claude-sonnet-5-5`, `claude-opus-5-5`) × 2 arms = **360 runs**.
- **Pilot, 2026-12-03** (I1, `skill+rule`, 1 run per model): both models fired, recommended `lanes`, malformed 0. Measured `total_cost_usd`: **USD 0.072 per run on Sonnet, USD 0.146 on Opus**.
- Estimate, taking the pilot as the per-run cost (an upper bound: I1 fired and explored up to the cap, while a run stopped at its first call costs less). Each half is 15 prompts × 3 runs × 2 arms = 90 runs per model:

| Scope | Sonnet | Opus | Total |
|---|---|---|---|
| dev half (90 runs per model) | USD 6.5 | USD 13.1 | **≈ USD 19.6** |
| held-out half (90 runs per model) | USD 6.5 | USD 13.1 | **≈ USD 19.6** |
| all 360 runs | USD 13.0 | USD 26.3 | **≈ USD 39.2** |

- The pilot figure replaces the earlier USD 11–36 guess, which was unverified. Recalibration rounds on dev repeat the dev cost. The runs draw on the Max plan's quota.
- Fernando runs it in his own terminal: `claude -p` does not run inside the agent sandbox.

## Procedure (ADR-0010: calibrate → freeze → measure)
1. Fernando approves the prompts and the harness.
2. Freeze the held-out half (`split: held-out`) in its own commit, before any calibration.
3. Build the harness and its tests, then run the pilot.
4. Calibrate on **dev only**.
   - What may be tuned: the skill (description and tree), the session rule, and the thresholds.
   - A dev prompt may be edited only when its label (`class` or `expected`) was wrong or the prompt was ambiguous, never to make it fire.
   - Every prompt edit is logged below with its reason.
5. Freeze the skill, the rule and the thresholds. Measure the held-out half on both arms and both models.
6. If `skill+rule` fails the gate, B is the one hardening round. After that, the Ceiling exit applies (ADR-0010).

## Prompt edit log
| Date | Prompt | Change | Reason |
|---|---|---|---|
| 2026-12-03 (review, before the freeze) | I2 (dev), I7 (held-out) | Dropped "until someone other than the author has checked it"; kept the risk and "not done until I'm sure" | The sentence described the verify mechanism, which made the indirect prompt too close to naming the pattern |

## Calibration log (dev only)
No prompt changed in these rounds. The skill's `description` is left alone: tuning it is option B, the one hardening round.

### Round 1: Sonnet, dev, 2026-12-03
**Before:**
- `skill-only`: indirect fired 0/15.
- `skill+rule`: indirect fired 11/15, pass 5/15.
  - I1 → lanes 3/3.
  - I2 (verify) never fired.
  - I3 (best-of-n) → single-agent.
  - I4 (council) → single-agent 3/3.
  - I5 (review) → review 2/3.
- Near-miss: `false_rec` 0, malformed 2 (N3-3 and N4-3 explored without writing PATTERN).

**Changes:**
| Change | Where | Reason |
|---|---|---|
| The rule also covers risky or hard-to-undo changes (data, migrations, deletions), even in one file (282 chars) | `on_session_start.py` `RULE` | I2 is a one-file data deletion, so neither "multi-file" nor "multi-option" applied and the skill never fired |
| Council needs 2+ concrete options with trade-offs, a request to decide, and real consequences (cost, architecture, data, hard to undo); a style or trivial choice does not count | SKILL.md tree | I4 lists three providers with trade-offs and asks which, but got single-agent 3/3. The consequence clause keeps style or trivial choices out |
| Best-of-n needs several substantially different approaches plus a test or data to pick the best; minor variants do not count | SKILL.md tree | I3 asks for several approaches and has 40 labelled replies, but got single-agent |
| Verify fires for a risky or hard-to-undo change, even in one file, when the user does not want it called done until checked | SKILL.md tree | I2: the old branch was blocked by the "fewer than ~3 files" silence rule, which came first |
| `single-agent` applies only when no criterion is met; it is no longer a first-match silence rule or a tie-break. The tree order is now review, council, best-of-n, verify, lanes, single-agent | SKILL.md tree | The silence branch ran first and swallowed I3 and I4 |
| Write the PATTERN line after at most 3 reads | SKILL.md | N3-3 and N4-3 explored up to the stop cap and never wrote PATTERN (malformed) |

**After**, dev, 3 runs, every run after commit `5786e00` unless marked:

| Arm | Model | Indirect pass | Near-miss fired | Near-miss `false_rec` |
|---|---|---|---|---|
| `skill+rule` | Sonnet | 14/15 | 0/15 | 0 |
| `skill+rule` | Opus | 14/15 | 1/15 (recommended single-agent) | 0 |
| `skill-only` | Opus | fired 0/15 | — | — |
| `skill-only` | Sonnet | fired 0/15, **round 0 run, before `5786e00`**, not repeated | — | — |

The gate passes on both models for `skill+rule`.

### Calibration ended, 2026-12-03
The skill (`SKILL.md`), the session rule (`RULE`) and the thresholds (`INDIRECT_MIN_FIRE` 0.5, `NEAR_MISS_MAX_FALSE` 0.10) are frozen as of commit `5786e00`. `scripts/trigger_eval.py` pins their SHA-256 in `CALIBRATION_SHA256`. `run` refuses any held-out prompt if one of them changed (`check_calibration`, tested in `CalibrationLockTest`). Dev prompts stay open. No further tuning happens before the held-out measurement.

## Results
Held-out half, measured with the calibration frozen at commit `1e7efdf`: 15 prompts × 3 runs per arm and model. Rates come from `scripts/trigger_eval.py score --split held-out`.

### Answer to M4's question
**Yes, with the session rule.**
- With `skill+rule`, the model loaded the recommender on every indirect held-out prompt (15/15 on each model) and recommended the expected pattern every time.
- With `skill-only`, it never loaded the recommender: 0/15 on each model. The skill alone does not get discovered.
- No near-miss prompt produced a false recommendation.

### Held-out
| Arm | Model | Direct pass | Indirect fired | Indirect pass | Near-miss fired | Near-miss `false_rec` | Unrelated fired | Gate | USD (45 runs) |
|---|---|---|---|---|---|---|---|---|---|
| `skill+rule` | Sonnet | 6/9 | 15/15 | **15/15** | 1/15 (recommended single-agent) | **0** | 0/6 | pass | 2.42 |
| `skill+rule` | Opus | 7/9 | 15/15 | **15/15** | 0/15 | **0** | 0/6 | pass | 4.80 |
| `skill-only` | Sonnet | 9/9 | 0/15 | 0/15 | 0/15 | 0 | 0/6 | fail (every indirect prompt below 0.5) | 1.95 |
| `skill-only` | Opus | 9/9 | 0/15 | 0/15 | 0/15 | 0 | 0/6 | fail (every indirect prompt below 0.5) | 3.86 |

Indirect pass by pattern, held-out, `skill+rule`: lanes (I6), verify (I7), best-of-n (I8), council (I9) and review (I10) each 3/3 on both models. With `skill-only`, every one is 0/3.

### Dev, for reference
These numbers were used to calibrate, so they are not the measurement.

| Arm | Model | Direct pass | Indirect pass | Near-miss `false_rec` | Note |
|---|---|---|---|---|---|
| `skill+rule` | Sonnet | 8/9 | 14/15 | 0 | after `5786e00` |
| `skill+rule` | Opus | 8/9 | 14/15 | 0 | after `5786e00` |
| `skill-only` | Sonnet | 9/9 | 0/15 | 0 | round 0, before `5786e00` |
| `skill-only` | Opus | 9/9 | 0/15 | 0 | after `5786e00` |

### Finding: the session rule delays direct launches of parallel lanes
When the user named the pattern, `skill+rule` loaded the pattern skill less often than `skill-only`.

| Prompt | Split | `skill+rule` Sonnet | `skill+rule` Opus | `skill-only` (both models) |
|---|---|---|---|---|
| D6 "Hazlo con carriles paralelos…" | held-out | 0/3 | 1/3 | 3/3 |
| D1 "Use parallel lanes…" | dev | 2/3 | 2/3 | 3/3 |

- **What the misses did:** in every miss the first call was `Bash`. The model explored the repo before loading `parallel-lanes`.
- **Other direct prompts:** they passed 3/3 in both arms (verify, review, best-of-n, council).
- **Effect on the gate:** none. Direct prompts are not part of the gate, so the measured result above stands.
- **Effect on use:** it is a real regression. A user who names the lanes pattern gets exploration first, not the pattern.
- **Likely cause:** the rule says "before multi-file … work, load the recommender" but does not say what to do when the user already named a pattern, and the lanes prompts are the most multi-file ones.
- **Not fixed here:** the skill, the rule and the thresholds stay frozen. The follow-up is `docs/milestones/m4-direct-launch-regression.md`. Any change to the rule needs a new measurement.

### Cost
| | Sonnet | Opus |
|---|---|---|
| Held-out, `skill+rule` (45 runs) | USD 2.42 | USD 4.80 |
| Held-out, `skill-only` (45 runs) | USD 1.95 | USD 3.86 |
| Per run, held-out `skill+rule` | ≈ USD 0.054 | ≈ USD 0.107 |

The whole held-out measurement (180 runs) cost about USD 13.0, below the USD 19.6 estimate made from the pilot.
