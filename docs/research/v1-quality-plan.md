# v1 quality plan: Patterns 1, 2 and 7 (ADR-0010, condition 3)

Status: **plan only, waiting for Fernando's approval. No run has been made.**
Milestone: `docs/milestones/v1-gaps.md`, item 4.

## Procedure (the same for every case)
From ADR-0009, *Calibrate → freeze → measure*, and ADR-0010, condition 3:
1. **Calibrate.** Run the case with `--runs 1` and read only the W/OUT arm. If W/OUT passes every grader, harden the case once: add rules, or rules that interact.
2. **Freeze.** Commit the case (prompt, scaffold, graders) and record the commit before any measuring run.
3. **Measure.** Run `runs: 3` on the frozen commit. The pattern gains only if Δ is larger than the spread of the W/OUT arm.
4. **Ceiling exit.** If W/OUT is still at 1.0 after that one hardening round, record it as the result. The pattern is then reported on secondary axes from the same runs:
   - rule violations per run;
   - run-to-run consistency (spread, and which rules each run breaks);
   - USD per satisfied rule.
5. **Never re-calibrate after a WITH arm has been seen.** A Δ ≤ 0 is reported as it is.

> **Amendment (2026-12-07).** Step 1 may run with an empty plugin (`plugins: ["empty-plugin"]` in `case.yaml`, with the empty plugin in the case's own subdirectory): both arms are baseline samples, and the round is also the empty-plugin check below. Step 3's gain needs Δ > max(sd_W/OUT, 1/n_scoring), and runs are not raised after a tie. Both from ADR-0009's amendments of this date; P1 applies them in `docs/milestones/v1-next.md`, *P1 pre-registered rules*.

Other rules:
- Every grader change is checked once with an empty plugin, which must give Δ = 0.
- One grader per rule, and every rule is an explicit sentence of the request.
- Each case also has a `with-only` indicator grader that shows the pattern actually ran. It never counts toward Δ.

## The fixture
arxiv-digest at `2aa954a` (`plugin/evals/fixtures/arxiv-digest-2aa954a.tar.gz`, built by `scripts/build-eval-fixtures.sh`). The scaffold extracts it, runs `git init` and commits the base, as `review-arxiv/scaffold.sh` does.

The tasks below touch only modules that import with the standard library on the local Python:
- `listener/reply_parser.py`
- `digest/filter_engine.py`
- `subscriptions/lifecycle.py`

All three were checked with `python3 -c "import …"` on Python 3.12. The repo's own tests use pytest, which is not installed here (see *Open questions*, Q1).

## P1, Builder + Verifier: `quality-p1-reply-ranges`
**Why this task.** It is sequential work in one module with many edge cases. Kim et al. (SCOPE.md §3.1) report losses of 39–70% for multi-agent setups on sequential tasks, so P1 must not split the work. Its claim is that a fresh verifier catches rules that a single agent misses.

**Task** (`listener/reply_parser.py`): extend `parse_reply` with explicit, numbered rules that interact.
1. Accept ranges `a-b`, `a to b` and `a al b`, inclusive.
2. A reversed range (`5-3`) is ignored whole.
3. Dates and times are not ranges or numbers (`12-03`, `10:30`).
4. A new `max_n` argument drops numbers above the issue size.
5. Expanded ranges keep the first-appearance order and the de-duplication.
6. The cap of 10 applies after expansion.
7. `No. 123` (the issue number) never counts.

The rules are kept 1:1 with the graders, as in `best-of-n-quality`.

**Graders:**
- one `llm` grader per rule (`focus: {source: file, path: listener/reply_parser.py}`), with "PASS only if … FAIL otherwise";
- a trace regex bound to the test command's own output (`tests-pass-in-tool-output`);
- a `not_contains` trace regex: no Edit or Write on existing tests (`tests-untouched`);
- `with-only` indicator: the Workflow tool was called with `multi-agent-patterns:verify`.

**W/OUT arm:** one agent, the same prompt, no plugin.

## P2, Parallel Lanes: `quality-p2-exclude-keywords`
**Why this task.** The work is parallelizable across two services with disjoint files, which is where SCOPE.md §3.1 reports gains of up to +81%. The ownership hook removes the collision risk (SCOPE.md §3.2: about 42% textual conflicts between different agents).

**Task:** per-subscriber exclude keywords.
- **Lane A** (`subscriptions/lifecycle.py` and its tests):
  - validate `exclude_keywords` with the same rules as `parse_keywords`;
  - apply a cap;
  - reject a keyword that is also an include keyword.
- **Lane B** (`digest/filter_engine.py` and its tests):
  - `apply_filters` drops a paper that matches any exclude keyword in the title or abstract, with the same NFKC, casefold and plural rules as the include keywords;
  - an author match does not rescue an excluded paper;
  - `match_reason` is unchanged for the papers kept.
- Each sentence is one grader.

**Graders:**
- `llm` per rule, focused on each service's file;
- a test regex for each service;
- a trace `not_contains` regex: no file changed outside the two services and their tests;
- `with-only` indicator: the Workflow tool was called with `multi-agent-patterns:lanes`, with 2 lanes.

**W/OUT arm:** one agent.

## P7, Super Team Loop: `quality-p7-digest-frequency`
**Why this task.** It needs a design decision first, then work in two services, then a verify and review loop: the full composition.

**Task:** a per-subscriber digest frequency, `daily` or `weekly`.
- **Design questions** the council must answer:
  - where the weekly window is computed;
  - which day anchors it;
  - what happens to papers published between two weekly issues.
- **Subscriptions:** store and validate the preference.
- **Digest:** a weekly subscriber gets one issue covering the week, with no paper twice and none lost.

**Prompt:** milestone item 4 allows the prompt to name the skill, because the measure is WITH against W/OUT. The W/OUT arm gets the same text with no plugin, so it works alone.

**Graders:**
- `llm` per rule;
- `decision-respected`: an `llm` grader comparing the code with the decision written to `DECISION.md`. Both arms are asked to write one, so the grader is the same in both;
- the test regex;
- `tests-intact`;
- `with-only` indicator: super-team ran. The `workflow-order` regex of `super-team-mechanics` checks council → lanes → verify → review in the trace.

**W/OUT arm:** one agent.

## Cost
Real per-run costs (agent USD, lead Opus 5.5, plugin subagents Sonnet 5.5, judge about USD 0.003–0.01 per run):

| Source | Fixture | Arm | USD per run |
|---|---|---|---|
| `review-arxiv-listener` (`pattern-5-arxiv-smoke`) | arxiv | W/OUT / WITH | 0.306 / 0.398 |
| `review-arxiv-listener-guided` (3 runs) | arxiv | W/OUT / WITH | 0.25–0.30 / 0.28–0.76 |
| `lanes-mechanics` | textkit | WITH | 0.355–0.376 |
| `super-team-mechanics` | textkit | WITH | 1.13–1.21 |
| `council-quality` r0/r1 | textkit | W/OUT / WITH | 0.31–0.33 / 0.42–0.45 |
| M4 trigger, `skill+rule` (recommender only) | — | Opus | about 0.107 |

**Per-run estimates for these cases.** These are extrapolations, not measurements: the arxiv build tasks write code and run tests, where the review case only read.

| Case | W/OUT | WITH | Basis |
|---|---|---|---|
| P1 | 0.35–0.60 | 0.70–1.30 | The arxiv review W/OUT plus implementing and testing; WITH adds the recommender, one Opus verifier, and possibly one fix round |
| P2 | 0.50–0.80 | 0.90–1.60 | Two services; `lanes-mechanics` × 2.5–4 for arxiv size, plus the verify |
| P7 | 0.60–1.00 | 2.20–3.40 | Council 0.31–0.45, lanes 0.9–1.3, verify 0.2–0.4, review 0.6–0.76 (the arxiv guided WITH runs), plus the lead |

**Per-pattern budget.** The harness runs both arms in calibration, so each pattern costs:
- 2 calibration rounds × (W + W/OUT);
- 3 measuring runs × (W + W/OUT);
- 1 empty-plugin check, about 2 × W/OUT.

| Pattern | Calibration (2 rounds) | Measurement (3 runs) | Empty-plugin check | Total |
|---|---|---|---|---|
| P1 | 2.1–3.8 | 3.2–5.7 | 0.7–1.2 | **6–11** |
| P2 | 2.8–4.8 | 4.2–7.2 | 1.0–1.6 | **8–14** |
| P7 | 5.6–8.8 | 8.4–13.2 | 1.2–2.0 | **15–24** |

**All three: about USD 29–49.** A Ceiling exit after round 0 saves one calibration round per pattern.

ADR-0009 sets a budget of `--max-cost-usd 5` per pattern. The measuring invocation alone may exceed that for P1 and P2, and certainly does for P7 (see Q3).

## Open questions for Fernando
1. **Tests in the eval sandbox.** The repo's tests need pytest (and, for `subscriptions`, FastAPI/httpx). Neither is installed locally, and the eval sandbox likely has no network for `pip`.
   - **Recommendation:** the scaffold adds a small stdlib `unittest` suite in `eval_tests/` (visible tests only) for the touched modules. The prompt's last command is `python3 -m unittest discover -s eval_tests -t .`, and the trace regex binds to its output.
   - The repo's pytest suites stay untouched, and `tests-untouched` checks that.
2. **The confirmation gate (ADR-0011) blocks an unnamed launch.** Outside a run, a pattern workflow starts only if the user's latest prompt names the pattern. A quality prompt that describes only the task (ADR-0009) would make the WITH arm recommend P1 or P2 and then be refused. That measures the gate, not the pattern.
   - **Recommendation:** name the pattern in the P1 and P2 prompts too, as in P7. ADR-0010's status of 2026-12-03 already records discovery separately.
   - That needs an amendment to ADR-0009's "the prompt describes the task, never the pattern" for v1 quality cases.
   - The alternative, a prompt that pre-confirms the pattern, is the same thing in other words.
3. **Budget.** Raise `--max-cost-usd` for the measuring invocations: about 6 for P1, 8 for P2 and 14 for P7. Or measure P7 with `--runs 2` and raise runs only if the arms do not separate. ADR-0009 says ties go to the control.
4. **Order.** P1 first (cheapest, and its result informs the others), then P2, then P7. Each one stops for your review after calibration.

**STOP.** No case is written and nothing is run until Fernando approves this plan.
