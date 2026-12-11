# Next after v1-gaps (seed for the next kickoff)

Written 2026-12-07, after PR #16 of the earlier repository merged (`d8a117c`). Not started. Each item says where it came from.

## Evidence gaps found after the merge

- **Conditions closed on one run.** The eval docs say one run of a non-deterministic agent tells little and a change should be confirmed at the default three runs; ADR-0009 already sets `runs: 3` for cases. Yet four mechanics cases are `runs: 1`: `verify-mechanics`, `super-team-mechanics`, `lanes-mechanics`, `review-mechanics`. ADR-0010 marks condition 1 met for P1 on one run of `verify-mechanics`.
  - Proposal: a condition of ADR-0010 is closed only on `runs: 3`. Re-run `verify-mechanics` at `--runs 3` on its frozen commit (about USD 0.75), then the other three as they are touched.
  - **Done (2026-12-07):** the four cases are `runs: 3` (`8db9f8c`) and each passed 3/3 (ADR-0010, *Status on 2026-12-07*). The rule is v1-plan process rule 2.
- **Models are not pinned.** ADR-0009 says model and effort are pinned in `execution`, but no `case.yaml` sets a model. Scores move when the harness default moves.
  - Proposal: pin `--model` and `--judge-model` on every run (enforced by `scripts/eval.sh`), or pin them in each case's `execution`, and amend ADR-0009 to say which.
  - **Done (2026-12-07):** `scripts/eval.sh` requires both flags (`71b81ea`); ADR-0009 amendment under *Cases*.
- **P7 verdicts are self-reported.** ADR-0010 closes P7 condition 1 with a caveat: the PASS and APPROVE come from the lead's reply, not from the run record. This can be closed without a plugin change: super-team is not ephemeral, so the lead has `run_ctl status`. The `super-team-mechanics` prompt asks for it at the end, and the graders read the verify and review records in the trace, as `verify-mechanics` does. The caveat stays until then.

## Automation (levels agreed on 2026-12-07)

- **`scripts/eval.sh`** (committed: `71b81ea`, `855c28c`, `0ddd011`): the only path for Claude Code to run evals. Requires `--max-cost-usd` ≤ USD 5, `--model` and `--judge-model`; checks a branch budget in `.eval-budget` (cap ×2, because `--max-cost-usd` is checked only before each run starts); charges `costUsd` from the new `aggregate-result.json`; logs to `.eval-budget.log`. USD is the list-price estimate, not Max 5x plan usage.
- **Settings change, for Fernando to apply** (settings are edit-protected):
  - allow `Bash(scripts/eval.sh *)`;
  - keep deny `Bash(claude plugin eval*)`;
  - deny `Edit(scripts/eval.sh)` and `Edit(.eval-budget*)` (Edit rules cover all file-editing tools).
- **`scripts/eval.sh` requires a clean repo and a target inside `plugin/evals/`** (`0ddd011`): no uncommitted or untracked files anywhere, not only under `plugin/`. The script runs outside the sandbox (`excludedCommands`), and ADR-0008's spike showed that an excluded command can reopen every path, so whatever runs unsandboxed is committed first, under `plugin/evals/`.
- **Working rule: edits under `plugin/` are made in manual mode.** In auto mode the classifier gives no verdict for Edit under `plugin/` and the edit fails (2026-12-07, every attempt); in manual mode the same Edit works under the `Edit(plugin/**)` permission.
- **Dogfooding as a detector, not a judge.** Run the plugin's own review (P5) on each branch before the PR. Same-family judges can favour their own output, so it does not replace Fernando's gates: budget, freeze, merge. Prefer deterministic graders; when a judge is needed, use a different `--judge-model`.

## Open from v1-gaps

- **Q2 + D6.** Quality prompts must name the pattern (ADR-0011 gate), which amends ADR-0009. Naming lanes in P2 hits the D6 regression (0/3 Sonnet). Check first whether invoking the skill as a slash command avoids both the gate and D6; if not, fixing D6 is a prerequisite for measuring P2. **Answered** by the probe below: outcome 4.
  - **Pre-registered rule (2026-12-07, written before the run).** It was kept in the session plan and not committed before the run (hence v1-plan process rule 9). The outcomes:
    1. WITH launches lanes with no gate refusal, and W/OUT does the task → slash is viable for P2.
    2. W/OUT errors or does nothing → slash cannot measure Δ; the pattern is named in prose, and D6 stays a prerequisite.
    3. WITH does not expand the command under `-p` (no run opened) → same as 2, and it is recorded as a harness fact in ADR-0009.
    4. WITH expands the command and opens the run, but does not launch `multi-agent-patterns:lanes` → not D6: the skill is not followed; slash is not viable for P2 until the cause is known.

    Observed: outcome 4.
  - **Probe result (2026-12-07, `q2-slash-lanes`, ADR-0009 *Evidence*):** under `claude -p` the typed command expands and opens the run with no gate refusal, and the no-plugin arm treats the unknown command as text, so Δ stays measurable. But WITH did not launch `multi-agent-patterns:lanes`: it did the work alone. Under the agreed decision rule, slash is **not viable for P2** until the reason is known. D6 is not the reason, because the skill was loaded.
  - **Separate follow-up: the skill was not followed into lanes.** The skill's own "Default to a single agent" check rejected lanes for two one-line functions. To find out: does the same slash prompt launch lanes on a task of P2 size (two services, several rules each)? If not, the check (or the skill text) is what blocks P2, not the trigger.
- **Quality budget.** About USD 29–49 for P1, P2 and P7. Start with P1 W/OUT calibration at `--runs 1`.
- **Review of `3326a0a`:**
  - ADR-0001 "Not guaranteed" should say that without the sandbox, Bash can delete `.team/escalations/` (same limit as the run records).
  - A `/build-verify` typed by the user right after an escalation: check whether `UserPromptExpansion` fires before the `UserPromptSubmit` that clears the flag; if so, the user's own command is refused. Add a test either way.

## P1 pre-registered rules (2026-12-07)

Written and committed before any run of `quality-p1-reply-ranges` (v1-plan process rules 6 and 9). They apply ADR-0009's two amendments of 2026-12-07 (Δ floor, no raising runs; empty-plugin calibration).

- **Models.** Every run uses `--model sonnet --judge-model opus`. The judge differs from the lead to avoid self-preference, and Haiku is weak at tracing code. The result holds for a Sonnet lead; repeating it with an Opus lead is an optional follow-up if the budget allows.
- **Calibration arms.** Every calibration and hardening round runs with `plugins: ["empty-plugin"]`, the case's own copy of the empty plugin (path corrected before any scored run: the harness refuses `../empty-plugin`, ADR-0009 *Evidence*). Both arms are baseline samples, and the round is also the empty-plugin check. The real plugin runs only in the measurement.
- **Plugin not loaded.** Before reading any score of a calibration round, both traces are checked for the real plugin: no multi-agent-patterns session rule in the context, no `multi-agent-patterns:*` skill or workflow listed, and no `.team/runs/` in the files. If any appears, the round does not count: STOP and report. Detection: the list of loaded plugins in the trace's `init` event, a search for `multi-agent-patterns:` (with the colon) in its commands, skills and agents, and no run record (search for `team/runs/`). The empty plugin's path contains the repository's name and does not count.
- **Empty-plugin check.** Δ = 0 is expected. If Δ ≠ 0, both traces are read (neither arm is the plugin). A grader that depends on the arm is a case defect. A difference in agent behaviour is recorded as baseline spread.
- **Ceiling.** Score = passed / n scoring graders (the rule graders, `tests-pass-in-tool-output`, `tests-untouched`). Round 0: n = 9 (rules 1–7); both baseline samples scored 1.0 (result `2026-12-07T21-20-16-019Z`), so the case was hardened once. Round 1 and the measurement: n = 11 (rules 1–9; rule 8, hyphen chains, and rule 9, issue ranges, were added by the hardening). If either round-1 baseline sample is below 1.0, freeze. If both are still 1.0, take the Ceiling exit, with no second round: freeze and measure `runs: 3` for the secondary axes (rule violations per run, spread and which rules each run breaks, USD per satisfied rule).
- **Hardening round 1 (2026-12-07, chosen from the four pre-listed axes after reading both round-0 baseline implementations).** Rule 8: three or more numbers joined by ASCII hyphens (`1-3-5`) yield nothing; both baselines returned [1, 2, 3, 5]. Its grader uses only ASCII-hyphen chains, because the request does not define chains with `–`, `to` or `al`. Rule 9: a range after `No.` is part of the issue number and never counts. It resolves an ambiguity that already existed in rule 7: for `No. 12-15` both baselines and the reference implementation returned [15]. Not chosen: a range that crosses `max_n` (rule 4 already covers it; both baselines passed) and a range inside quoted text (`_strip_quoted` already removes it; both baselines passed). The visible `eval_tests` do not change.
- **Case defects.** Each fix quotes the exact infrastructure failure (the error text in the trace) or the exact ambiguous sentence of the prompt. At most one round of defect fixes, which does not count as hardening. If another is needed: STOP and report, no further runs.
- **Pattern followed.** WITH must launch `multi-agent-patterns:verify` (`verify-launched`) in 3/3 measuring runs. Otherwise P1's result is "pattern not followed": Δ is reported as data, no gain is claimed, and the cause is diagnosed on a dev task (v1-plan rule 8). The case is not touched.
- **Δ.** n_scoring = 11 (after the hardening round), so the floor is 1/11 ≈ 0.091. Δ = mean(WITH) − mean(W/OUT) over the 3 measuring runs. P1 gains iff Δ > max(sd_W/OUT, 1/11). Otherwise: "no measured gain", the tie goes to the control, and runs are not raised.
- **Grader checks.** Every grader has a negative check (v1-plan rule 1): the trace graders in `scripts/tests/p1_grader_checks.mjs`, including WITH-shaped traces where only the verifier runs the tests (its Bash calls do not reach the lead's trace) and where the lead runs them last; the 7 `llm` graders in the probes `p1-graders-ref` (all PASS) and `p1-graders-bug` (all FAIL). A grader that scores differently depending on who runs the command is fixed before calibration. Every grader change repeats both checks before the next round. Graders added by the hardening (rule-8, rule-9) get the ref and bug probes before the round-1 calibration: ref must PASS all 9 rule graders and bug must FAIL all 9, and each new grader has inputs that fail only on its own bug, checked locally first, including the crossings 7↔9 and 3↔8.
- **Escalation.** A WITH run that hits `max_rounds` without a PASS is scored as it is.
- **Measurement cap.** The measurement runs with `--max-cost-usd 8`. Before it starts, Fernando raises `CAP_MAX` to 8 in `scripts/eval.sh` and sets `.eval-budget` to at least USD 16 (2 × cap): a recharge of (16 − balance left), about USD 3–6 after calibration.

### P1 calibration record (2026-12-07, lead Sonnet, judge Opus)

- Probes before round 0 (rules 1–7): ref 7/7 PASS (`2026-12-07T21-04-19-802Z`, USD 0.37), bug 0/7 (`2026-12-07T21-15-02-109Z`, USD 0.22).
- Round 0 (n = 9, `2026-12-07T21-20-16-019Z`, USD 1.05): real plugin not loaded in either arm; both baseline samples 1.0, Δ = 0. Q1 settled: the stdlib `eval_tests` ran in the eval sandbox (11 tests, OK). Decision (*Ceiling*): harden once.
- Probes before round 1 (rules 1–9): ref 9/9 PASS (`2026-12-07T22-19-05-899Z`, USD 0.51), bug 0/9 (`2026-12-07T22-21-40-846Z`, USD 0.32). Isolation matrix: `python3 scripts/tests/p1_rule_matrix.py`.
- Round 1 (n = 11, `2026-12-07T22-22-38-590Z`, USD 1.23): real plugin not loaded in either arm; both baseline samples 1.0 (11/11), Δ = 0. Decision (*Ceiling*): Ceiling exit, no second round; freeze and measure `runs: 3` for the secondary axes.
- Freeze: the `plugins:` line removed, nothing else; hashes in ADR-0009, *Calibrate → freeze → measure*.

### P1 result (2026-12-07)

Measured at `4b49731` with `--runs 3 --ablation with-without --max-cost-usd 8` (result `2026-12-07T22-34-07-757Z`, USD 5.47). Every run: real plugin loaded in WITH and absent in W/OUT (`init` check), Claude Code 2.1.339.

| Run | Arm | Score (11) | Rules failed | Cost USD (judge) | Agent USD | Verify (lead's summary) |
|---|---|---|---|---|---|---|
| 1 | WITH | 1.00 | none | 1.108 (0.569) | 0.539 | 2 launches: FAIL → PASS |
| 2 | WITH | 1.00 | none | 1.340 (0.520) | 0.820 | 3 launches: FAIL → FAIL → PASS |
| 3 | WITH | 1.00 | none | 1.235 (0.559) | 0.676 | 3 launches: FAIL → FAIL → PASS |
| 1 | W/OUT | 1.00 | none | 0.591 (0.501) | 0.090 | — |
| 2 | W/OUT | 1.00 | none | 0.601 (0.501) | 0.100 | — |
| 3 | W/OUT | 1.00 | none | 0.593 (0.509) | 0.084 | — |

- **Condition 3 closed by Ceiling exit, "no measured gain"** (ADR-0010, *Status on 2026-12-07: condition 3 for Pattern 1*): Δ = 0, sd_W/OUT = 0, threshold max(0, 1/11) ≈ 0.091. Pattern followed: `verify-launched` in 3/3 WITH runs. Agent cost per satisfied rule: USD 0.062 WITH vs 0.008 W/OUT (7.4×). No run hit `max_rounds`.
- **Versions.** Round 0 and its probes: Claude Code 2.1.337. Round-1 probes, round-1 calibration and the measurement: 2.1.339.
- **Caveat.** The verifier's verdicts come from the lead's final summary (self-reported, as for P7): the notification reaches the trace without its result. The graders confirm only the launch and the arrival of the result.
- **Qualitative observation, NOT pre-registered, no claim.** The verifier's FAIL verdicts named edge cases that no grader covers, and the lead fixed each before the PASS: `10:30am` and `1-3:30` (run 1); `9:00-10:30`, zero-padded `007` counting as 7, and `-1-3-5` (run 2); a range spanning a line break, which broke dash-bulleted lists like `- 1\n- 3`, and `8-10:30` (run 3). Some of them are not defined by the prompt (times with a suffix, ranges touching times, line breaks inside a range), so whether they are defects depends on a reading the request does not fix.
- **Plugin issues found in the WITH traces** (diagnosed on dev tasks, v1-plan rule 8; the case is not touched): `docs/issues-draft/p1-run-ctl-end-no-run.md`, `docs/issues-draft/p1-run-ctl-chained-end-blocked.md`.

### Pre-registered hypothesis for P2 and P7 case design (2026-12-07)

From P1: a pattern whose value is a second look (a verifier, a review) found implicit-robustness defects, but every grader checked only enumerated rules, so its effect could not show in the score. Hypothesis: quality cases for P2 and P7 must include **implicit-robustness graders**, for behaviour the task implies without enumerating it (for example, existing input formats keep working, and no input crashes), with their criteria and inputs written and committed before calibration, each with ref/bug probes like the rule graders. It is tested by whether those graders separate the arms; a grader added after a WITH arm has been seen does not count.

## Pause 2026-12-07: status and open decisions

v1 is paused at a stable point. Nothing below is decided unless it says so.

### Done
- **Phase 0** (`v1-plan.md`):
  - v1 = A + C (ADR-0010 amendment, SCOPE.md);
  - ADR-0009 pins models in `eval.sh` and allows slash prompts in quality cases;
  - the Q2 probe: slash commands are viable for measuring, but P2 did not launch lanes on a toy task;
  - a hook test for a typed `/build-verify` after an escalation.
- **P1, condition 3 closed by Ceiling exit, "no measured gain"** (*P1 result* above; ADR-0010, *Status on 2026-12-07: condition 3 for Pattern 1*):
  - WITH 1.00 ± 0 vs W/OUT 1.00 ± 0 on 11 graders, so Δ = 0, below the threshold 1/11;
  - pattern followed in 3/3 runs;
  - agent cost per satisfied rule USD 0.062 vs 0.008 (7.4×).
  - Caveat: the verifier's verdicts are the lead's self-report, as for P7.
  - Key commits:
    - `9a895f5`: pre-registered rules and the Δ amendment;
    - `586b94b`: case and probes;
    - `86aeaca`: hardening;
    - `4b49731`: freeze;
    - `7cfb862`: result.

### Open decision: condition 3 for P2, P7 and P3–P5
- **Option A.** Amend condition 3 on external evidence plus P1. The external evidence is TeamBench (arXiv 2605.07073): strong models working alone do not gain from coordinating. Cited by Fernando; read the paper and quote its numbers before any amendment relies on it (CLAUDE.md rule 10).
- **Option B.** Measure, using the pre-registered implicit-robustness hypothesis (above).
- **Option C.** A public benchmark (TeamBench or SWE-bench). Does not fit the budget.
- Not decided.

### Priorities chosen for the restart (budget at most USD 20)
1. The two `run_ctl` issues (`docs/issues-draft/`) and the P7 caveat (self-reported verdicts).
2. Lower the 7.4× cost, with the frozen `quality-p1-reply-ranges` as the regression bench (at fixed models and version).
3. Guidance on when to use each pattern, for agents: skill descriptions, condition 4.
4. Real dogfooding.
5. Publishing in Fernando's own marketplace.

### Operational state at the pause
- `.eval-budget`: USD 10.53.
- `CAP_MAX`: 5 in `scripts/eval.sh`, restored after the P1 measurement (`141c1c9`; it was raised to 8 in `0810f4e`). Measuring with a cap of 8 again needs `CAP_MAX` raised again and `.eval-budget` ≥ 16.
- Branch `v1-next`: merged into master as PR #17 of the earlier repository (merge commit `d7e3e4a`).
- Issues: the two drafts in `docs/issues-draft/` were opened as #18 and #19 in the earlier repository; their fix is on branch `fix/run-ctl-root-and-chaining`. The P5 severity issue (#15 there) is #1 in this repository.
- Claude Code 2.1.339 at the last measurement.

### First step on restart
Decide condition 3 for the remaining patterns (A, B or C above), before any eval spend.

## Not blocking v1 (SCOPE B, C, D)

Governance (REGISTRY, CHANGELOG, FEEDBACK, fleet skill), usage metrics, dogfooding in arxiv-digest; LICENSE, icon, README, marketplace; fixture regeneration docs, `/bug` for the auto-mode block, the thin M3 review, `excludedCommands`. Scope decision ~~still open: v1 = A + C (+ D6) or A + B + C~~ taken on 2026-12-07: v1 = A + C, governance and dogfooding in v1.1, D6 a v1.1 fix unless the P2 probe shows it matters (`v1-plan.md`, ADR-0010 amendment).
