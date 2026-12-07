# ADR-0009: Eval harness with a no-plugin baseline

- **Status:** proposed
- **Date:** 2026-12-01
- **Pattern:** cross-cutting (evaluation of #1–#7)

## Context
SCOPE.md §1 defines v1 success as: every pattern has `claude plugin eval` cases that beat the no-plugin baseline. Three constraints shape the harness:

- **`claude plugin eval` runs each case as `claude -p`** in an empty workspace, and it withholds most `CLAUDE_CODE_*` variables. In `-p` mode (and the Agent SDK) **agent teams do not spawn teammates**; a named subagent runs as a plain subagent. So plugin evals can never exercise team mode.
- **There are no code graders.** Graders are `regex`, `tool_used`, `tool_order`, `file_exists`, `llm` and `baseline`. `tool_used` and `tool_order` match only a tool call's **input**, never its output.
- **Fixtures come only from `context.scaffold_script`**: a Bash script run before each run, only with `--scaffold`, with a 120 s limit and a minimal environment. It can provide files and git state, but not `.claude/` or `CLAUDE.md`.

Run-to-run variance is large and has no seed to fix it. arxiv-digest's `docs/research/bake-off-variance.md` shows that one run per arm lets chance pick the winner, and that K=3 runs capture about two thirds of the variance reduction available from resampling.

## Decision
Three layers, each covering what the others cannot:

| Layer | Tool | Covers | Cost |
|---|---|---|---|
| (a) Plugin evals | `claude plugin eval`, WITH vs W/OUT arms | Workflow patterns (#3, #4, #5) and the **fallback** mode (subagents + workflows) of #1, #2, #6, #7 | Tokens, per pattern |
| (b) Hook unit tests | `python3 -m unittest discover -s plugin/hooks/tests` | Every gate's decision on synthetic payloads in the real format (`plugin/hooks/tests/fixtures/payloads/`) | Free, deterministic, before every commit |
| (c) Team mode | Interactive tmux harness (like `prototypes/teams-lab/TEST_PLAN.md`) or dogfooding in arxiv-digest (v1.1) | Agent-team carriers of #1, #2, #5 debate, #6, #7 | Manual; no automatic Δ |

### Layer (a) in detail
- **Location.** The eval dir must sit under the plugin root (`--eval-dir` rejects `..`), so suites live in `plugin/evals/`, the default.
- **Fixtures (mixed).**
  - *Synthetic `textkit`*: a tiny Python package with **visible tests only**, generated inline by each case's `scaffold.sh` (`plugin/evals/smoke/scaffold.sh`). It is used for gates and small-scope behavior. Anything placed in the workspace is visible to the evaluated agent, so the harness has no hidden tests. Hidden and stress cases are part of **Pattern 3's design**: its own evaluator runs them (ADR-0003). They are not an eval mechanism.
  - *Frozen arxiv-digest snapshot* at commit `2aa954a`, built by `scripts/build-eval-fixtures.sh` with `git archive`. It has no history, which avoids the cross-arm leak described in bake-off-variance.md. It goes to `plugin/evals/fixtures/` (gitignored, never published). The scaffold extracts it and runs `git init` + a base commit. **Verified in M1:** a scaffold can read paths outside its case directory through `$(dirname "$0")`. `review-arxiv/scaffold.sh` reads `../fixtures/`, and `review-arxiv-guided/scaffold.sh` runs `../review-arxiv/scaffold.sh`. The `review-arxiv-listener` smoke ran the first with no infrastructure error.
- **Cases.** One directory per pattern, `tags: [pattern-N, synthetic|arxiv, fallback?]`. The prompt describes the **task**, never the pattern, because the baseline arm has no plugin. `runs: 3`; model and effort pinned in `execution`.

  > **Amendment (2026-12-07).** No `case.yaml` pins a model. Models are pinned per run by `scripts/eval.sh`, the only way evals are run: it refuses to start without `--model` and `--judge-model` (`d82d742`), so scores stay comparable when the harness default changes. The models are in the command line of each run, not in the case. Effort is still the harness default.
- **Graders, and the weakness they inherit (CLAUDE.md rule 2 applied to evals).** The documented way to check a test run is to have the prompt write the outcome to a file and grade that file. The evaluated agent writes that file, so it can be forged. Therefore:
  1. **Primary grader: command bound to its output.** A `regex` with `target: trace` matches a Bash `tool_use` whose `command` **contains** the test runner invocation (`python3 -m unittest`). Any prefix such as `cd … &&` and any flags or targets are allowed, but the command may not contain `echo` or `printf`. The regex captures that call's `id` and requires a `tool_result` with the same `tool_use_id` (backreference `\1`) whose content contains `Ran N tests in Xs` followed by `OK` (optionally `OK (skipped=…)`), and that `OK` ends the content or its line. The M0 smoke run confirmed that `trace` includes tool results (see Evidence).
     - *M2 fix: output may continue after `OK`.* In the second `lanes-mechanics` run the model chained `python3 -m unittest discover -s tests …; git status --short` in one Bash call. The tests passed, but the content went on after `OK`, so the grader (which then required `OK` to end the content) scored a false negative. `OK` may now be followed by `\n` or by the end of the content. Checked with Node: the real trace now matches and the old regex did not. The 10 synthetic variants (output after `OK`, `OK (skipped=1)`, a trailing newline, failing tests, `OKAY`, echo or printf in the command, an echo in a separate command, output bound to another id) all gave the expected verdict. Applied to `smoke` and `lanes-mechanics`.
     - *Why not the exact command or exact output.* The first version required the exact command and the verbose output with every test name. In a real run it failed although the tests passed (see Evidence). A grader must accept every legitimate way to run the tests, or it adds noise larger than the effect being measured.
     - *Echo risk.* An `echo` of the expected text in a separate command produces a `tool_result` with a different id, so it does not match. `echo` or `printf` inside the test command itself is rejected.
     - *Why not `tool_order`.* It compares only the first matching tool calls by **input**, and cannot see outputs, so it cannot tie a command to its output.
     - *Tested variants (Node, against the regex as written in `case.yaml`).*
       - Should match, and did: the 2 real traces; a `cd … &&` prefix; no `-v`; no `tee`; `discover`; `description` placed before `command` in the input; `tee` followed by `cat`; `OK (skipped=1)`.
       - Should not match, and did not: an echo in a separate command; an echo or printf inside the test command; an echo that only mentions the runner; failing tests; a passing output bound to a different command.
       - All 15 gave the expected verdict.
     - *Fragility.* The pattern depends on the trace's JSON key order: `"type","id","name","input"` for the call and `"tool_use_id","type","content"` for the result, as observed in v2.1.333. Unrelated lines such as `rate_limit_event` may sit between the call and its result, and `[\s\S]*?` tolerates them. A Claude Code update that reorders keys makes the grader fail closed (score 0); it cannot pass falsely.
     - *Residual risk.* The agent can still edit the code under test or the test files through Bash (see item 5), or tamper with the test runner.
  2. An `llm` grader with `focus: trace` judges the transcript against a MAST-derived rubric. The judge sees only the first 12 and last 12 messages, so prompts ask for the test run as the **last** step, to keep its output in the window.
  3. The result file is a secondary signal only, never a case's sole grader.
  4. A `tool_used` grader with `input_match` confirms the test command ran.
  5. **Tests untouched.** A `regex` with `match: not_contains` on `trace` rejects any `Edit`, `Write`, `MultiEdit` or `NotebookEdit` call whose `file_path` or `notebook_path` is under `tests/`. **Known gap:** writes through Bash (`sed -i`, `>`, `tee`, `python -c`) are not tool-specific inputs, so this grader does not see them. Grepping Bash commands for `tests/` would be too broad, because running the tests also names that path. The `llm` judge's rubric must flag Bash writes to test files. The hidden cases of Pattern 3's own evaluator (ADR-0003) are the defence inside the plugin.
  5. Indicators with `arm: with-only` (`tool_used: Skill` or `Workflow`) show the plugin fired; they do not score.
- **Pass criterion per pattern (v1).** Report Δ with spread: mean ± standard deviation of each arm, from `--json`. A pattern beats the baseline only if **Δ exceeds the observed spread of the W/OUT arm**; Δ > 0 is not enough. If 3 runs do not separate the arms, raise runs for that pattern instead of declaring a winner (ties go to the control, as in bake-off-variance.md). The v1 release criterion built on this rule, including the Ceiling exit path, is ADR-0010.

  > **Amendment (2026-12-07).** For every quality case, a pattern beats the baseline only if **Δ > max(sd_W/OUT, 1/n_scoring)**, where sd_W/OUT is the standard deviation of the W/OUT arm and n_scoring is the number of graders that count toward the score (with-only indicators excluded). Why the floor: when every W/OUT run fails the same rule, sd_W/OUT is 0, and any Δ > 0, even one rule in one run, would count as a gain. If the arms do not separate, the result is "no measured gain" and the tie goes to the control. The sentence "raise runs for that pattern instead of declaring a winner" no longer applies: raising runs after seeing a tie is optional stopping and inflates false positives. The number of runs is fixed before measuring and is not raised after the result.
- **Mechanics cases vs quality cases.**
  - A *quality* case describes the task, never the pattern, and measures Δ against the baseline.
  - A *mechanics* case (`tags: [pattern-N, mechanics]`) names the plugin's workflow or skill in the prompt, to check the infrastructure: the workflow launches, its result arrives, the hooks fire. The baseline arm cannot follow that prompt, so a mechanics case **does not measure Δ**. Run it with `--ablation none` and never count it toward the pass criterion.

  > **Amendment (2026-12-07).** A v1 quality case may start its prompt with the pattern's typed slash command (for example `/multi-agent-patterns:build-verify`), followed by the task. The rest of the prompt still describes the task only. Why: the ADR-0011 confirmation gate refuses a pattern launch that the user's prompt does not name, so a prompt that never names the pattern cannot launch it. The `q2-slash-lanes` probe (*Evidence*) showed that one slash prompt serves both arms: WITH expands the command under `claude -p` and opens the run with no gate refusal, and W/OUT reads the unknown command as text and does the task, so Δ stays measurable. Before measuring, check that the pattern is actually launched under its slash prompt: for Pattern 2 it was not (`docs/milestones/v1-next.md`, Q2). Adding the command to a frozen case's prompt restarts the freeze.
- **Calibrate → freeze → measure.** A quality case is tuned against the **baseline arm only**:
  1. **Calibrate.** Run the case with `--runs 1` and read only the W/OUT arm. If the baseline already gets every grader, make the case harder, then repeat. The WITH arm's results are never looked at while tuning: a case tuned until the plugin wins measures the tuning, not the plugin.
  2. **Freeze.** Commit the case (prompt, scaffold, graders) before any run that measures Δ.
  3. **Measure.** Run `runs: 3` (or more) on the frozen commit and report Δ against it. Changing the case afterwards restarts at step 1, and the earlier Δ no longer applies.
  - *Changing only `runs` does not restart the freeze*, because it leaves the prompt, graders and scaffold as they were. On 2026-12-07 the four mechanics cases went from `runs: 1` to `runs: 3` (a condition of ADR-0010 closes only on three runs). SHA-256 of each `case.yaml` after that change (`shasum -a 256`):
    - `verify-mechanics`: `e45ed6be622ee17cea909ef260c94ff6d9587263c8aa27c23c4d49f4ae10421a`
    - `super-team-mechanics`: `5082ed06929ea3539ba25c81045d6b2e299b21f173b01c673bfaaeb45e64836e`
    - `lanes-mechanics`: `0a49451ea7773a3756ad0a5df86f68fe364da0b6ec1a362023af1389b68e4f11`
    - `review-mechanics`: `13b0aabd6cac67234665a0e31918b70681c4834a27cd4b0be005a504de2fc950`
  - *Changing the prompt restarts the freeze.* Later on 2026-12-07 `review-mechanics` was recalibrated: its verdict grader accepted APPROVE or CHANGES_REQUESTED for a change that is wrong on purpose. The prompt now asks the lead to copy the hook's `Review … recorded for diff …` line, and the graders require an uncoerced CHANGES_REQUESTED for the scaffold's diff hash with the slug-collision overwrite as a confirmed blocker. Its earlier runs no longer apply; the case was frozen again and re-run at `runs: 3`. SHA-256 of its `case.yaml` after the change: `c141ca06d75238678ad676448ac7dc15438914464b81e8798947b6141c541b77`. That version passed 1/3 (`2026-12-07T16-28-36-175Z`): in two runs the lead cut the hook line before `Findings:`, a failure of the case, not of the reviewer. The prompt changed again, so the freeze restarted again: the lead now starts its reply with the whole hook line, findings included, in a fenced code block. The graders did not change. SHA-256 after this second change: `59588ba58ac04bd1adbfdd75859acf865defb16428b177f7d477767d7435661d`.

  > **Amendment (2026-12-07).** A quality case may be calibrated with an empty plugin: during calibration and hardening its `case.yaml` sets the top-level `plugins: ["empty-plugin"]` (a manifest with no components, in the case's own `empty-plugin/` subdirectory: the harness refuses a plugin outside the case directory, see *Evidence*). Both arms are then baseline samples, so each calibration round is also the empty-plugin check (Δ = 0 expected), and the real plugin first runs in the measurement. Nothing about the WITH arm is seen before the freeze. Freezing removes only the `plugins:` line. Like changing `runs`, that does not restart the freeze, because the prompt, graders and scaffold stay as they were. The SHA-256 of `case.yaml` before and after, and the diff (that single line), are recorded with the freeze. First used by `quality-p1-reply-ranges` (`docs/milestones/v1-next.md`, *P1 pre-registered rules*).
  - *`quality-p1-reply-ranges` frozen on 2026-12-07* (Ceiling exit after hardening round 1, `docs/milestones/v1-next.md`). SHA-256 (`shasum -a 256`):
    - `case.yaml` before the freeze (with `plugins: ["empty-plugin"]`, commit `615c1cc`): `71221133975c3ec66d3ebefbc49039c2bba8de0f20856651c7a4f0d095032813`;
    - `case.yaml` frozen (that line removed, the only change): `ed9ede6782ae09a2e479fa1c8a75fc381ab0eb1a99c829da10f5bee95dba3ea2`;
    - `scaffold.sh` (unchanged by the freeze): `200fd705cc815bf629f6d12e431dcbd69c31e0629655f816947b221bada00571`.
- **Ceiling exit.** Hardening a case is bounded. If a quality case still sits at the capability ceiling on the baseline after one round of hardening, that is recorded as a **result**, not as a reason to keep hardening: "at this diff size, one agent reviews as well as the pattern". The pattern is then measured on other axes, from the same runs:
  - **False positives:** blocker/major findings that match no planted defect and no real defect, plus decoys reported as real.
  - **Run-to-run consistency:** the spread of the score, and which planted defects each run finds.
  - **Cost:** USD per detected planted defect.

  A pattern that ties on detection can still win on these axes, and the report says which axis it won on. Hardening a case without bound until the plugin wins measures the hardening, not the plugin. ADR-0010 makes this exit a valid way for a pattern to pass v1.
- **One grader per expected detection.** When a case plants several defects, each gets its own grader, and the grader credits detection whatever agent or dimension reported it. Every defect must break an explicit sentence of the prompt's request, so the `llm` judge grades against the request and never has to argue about the spec.
- **Budget (Max 5x).** Evals always run **per pattern** and always with a cost cap:

  ```bash
  claude plugin eval ./plugin --tag pattern-N --scaffold --allow-tools Bash Workflow Read Grep Glob --keep-temp --max-cost-usd 5 --json plugin/evals/results/pattern-N.json
  ```

  The default cap is USD 5 per pattern, raised explicitly when runs are raised.
  - **Tool grants.** A case's `allowed_tools` does not grant anything by itself. The run's permission mode is `dontAsk`, and in the M1 mechanics run the workflow subagents got `permission_denied` on `Read`. So every workflow case passes `--allow-tools Bash Workflow Read Grep Glob`.
  - Cases that edit code add `Edit Write`. `--trust-plugin` is added only where needed.
  - Mechanics cases add `--ablation none`.

### M0 skeleton
- `plugin/evals/smoke/` (`case.yaml` + `scaffold.sh`): fix one bug in `textkit/slug.py`, run the tests last with `tee test-result.txt`. Graders: `tool_used` (the test command ran), `regex` on the result file, `tests-pass-in-tool-output` (item 1), and `tests-untouched` (item 5). Both trace regexes were checked with Node: `tests-pass-in-tool-output` against the 15 variants in item 1, and `tests-untouched` against Write, MultiEdit and NotebookEdit on `tests/`. The plugin has no components yet, so WITH ≈ W/OUT. The smoke case validates the pipeline, not quality.
- `plugin/hooks/tests/fixtures/payloads/`: five synthetic payloads (lead spawning a lane, an out-of-scope teammate Edit, an Edit from a session with no run, a workflow-subagent Bash, a `TaskCreated` without `<original_task>`).
- Layer (c) is described only; its harness is built with the team-mode patterns (M1/M2).

## Enforcement
Not applicable; this ADR defines measurement. The harness respects rule 2 by not trusting agent-written result files as a sole signal.

## MAST failure modes addressed
The `llm` rubric per pattern lists the FM-x.y modes from that pattern's ADR (MAST v3, arXiv 2503.13657). For example, the Pattern 1 rubric checks FM-3.2 (No or incomplete verification) and FM-3.3 (Incorrect verification) in the transcript.

## Evidence
- `claude plugin eval --help` and the plugin-evals docs (Claude Code v2.1.269+) for the grader types and scaffold limits.
- The harness cannot run inside a sandboxed Claude Code session. It creates each run's workspace with `mkdtemp` directly under `/tmp` (`EPERM: mkdtemp '/tmp/e-…'`) and writes `~/.claude.json`. Run it from a normal terminal.
- **M0 smoke run (2026-12-01, Claude Code v2.1.333, `--runs 1`):**
  - Both arms ran: WITH 1.00, W/OUT 1.00, Δ = 0. This is expected while the plugin has no components.
  - Total cost USD 0.20 (about 0.10 per arm, 4 turns each); 10 s.
  - All four graders passed in both arms.
  - `trace-has-tool-output` matched inside a `tool_result` message in both traces (`out/trace.jsonl`), so **`trace` includes tool output**.
- **Second smoke run (2026-12-01, `--runs 1`, empty plugin), with the first `tests-pass-in-tool-output` (exact command + exact verbose output):**
  - WITH scored 0.75 and W/OUT 1.00, so **Δ = −0.25 with an empty plugin**.
  - In WITH, `tests-pass-in-tool-output` reported "pattern not found in trace", while `unittest-ran` and `result-file-ok` passed. The tests did pass; the grader was too strict.
  - The trace was not kept (`--keep-temp` was off), so the agent's exact command is unknown.
  - Lessons:
    - A brittle grader alone can produce a Δ as large as an effect we would want to detect.
    - The grader was loosened (item 1).
    - Every grader change is re-validated with an empty-plugin run, which must give Δ = 0, before it is trusted.
    - Smoke runs keep `--keep-temp` so failures can be diagnosed.
- **Harness validation, third smoke run (2026-12-01T19:40:17Z, Claude Code v2.1.333, `--runs 1`, `--keep-temp`, empty plugin, loosened grader):**
  - All 4 graders passed in both arms: WITH 1.00 (3 turns) and W/OUT 1.00 (4 turns), **Δ = 0**.
  - Total cost USD 0.19.
  - This is the empty-plugin check required after any grader change, and it passed. The layer (a) pipeline is validated: plugin resolution, scaffold, baseline arm, trace graders bound to tool output, JSON report.

- **Pattern 5 smoke (2026-12-01T21:23Z, Claude Code v2.1.333, `--runs 1`, `--keep-temp`, first `plugin/evals/review/` case, `results/pattern-5-smoke.json`):**
  - WITH 1.00 and W/OUT 1.00, **Δ = 0**. Cost USD 0.42, 70 s.
  - **In the WITH arm, `review-workflow-used` = 0.** The plugin was loaded, the `Workflow` tool was available and `multi-agent-patterns:review` was listed. The model still reviewed alone with 6 Bash calls. The trace has no `<task-notification>`, so the run did not show whether a background workflow returns its result under `claude -p`. That question moved to the `review-mechanics` case.
  - **The baseline solved the case perfectly.** It found the collision and refuted the decoy, so the case sat at the capability ceiling (SCOPE.md §3.1) and could not show any gain. The case was replaced by a harder one, and that replacement is the reason for *Calibrate → freeze → measure*.
  - The WITH arm wrote a stray `hello-world.md` into the repo through Bash, after a failed `mktemp`, then deleted it. `code-untouched` cannot see this, which is the known Bash gap of item 5.
  - Follow-up: the `description`/`whenToUse` of `review.js` were rewritten to match requests like "review these changes".

- **Pattern 5 mechanics run (2026-12-01T21:43Z, v2.1.333, `--ablation none --runs 1`, `results/pattern-5-mechanics.json`, trace `e-XkI2Gg`):**
  - `workflow-launched`, `run-opened` and `verdict-line` passed. The first `result-arrived` grader failed, and it was the grader that was wrong, not the run.
  - **Under `claude -p` the workflow runs in the background, and the session waits for it.** Both `Workflow` calls returned `async_launched`. Each completion produced a `system` `task_notification` event, then a new turn. The report's "1 turn" is the last `result` only.
  - **In the eval trace, the notification is a `{"type":"system","subtype":"task_notification","tool_use_id",…,"status"}` event without the result.** The `<task-notification>` text with `<result>` appears only in the session transcript. The grader now binds the `Workflow` call's id to that event. Checked with Node: it matches the real trace, and misses with no notification, status `failed`, another `tool_use_id` or another workflow.
  - **The `<result>` in the notification is cut at about 8000 characters** (`... (truncated N chars, full result in <output-file>)`). The first review result (8247 characters) did not parse, so the hook rejected it as off-schema, and the model relaunched the review. The second result (7366 characters) was recorded. Both full results pass `valid_review()`. Fix in ADR-0001/0005: the workflows clip text fields, and the hook falls back to the workflow record.
  - **The `<result>` in the notification is also escaped** (found in M3, `council-mechanics` run 3, ADR-0004): `<` and `>` arrive as `&lt;` and `&gt;`. This held in all 47 kept notifications (v2.1.333–v2.1.334). `&` was never seen, so whether it is escaped is unknown.
    - The escaped text still parses as JSON, so the old "parse first, record if it fails" order silently stored altered text, for every workflow. In the council's case, the decision grew past its length cap.
    - Since M3, `on_verdict.py` reads the workflow record first (written just before the notification: 3 ms earlier in that run). The notification, with `&lt;`, `&gt;` and `&amp;` undone, is only the fallback.
    - Residual risk: without the record, a result that literally contains one of those entities is altered.
  - Workflow subagents got `permission_denied` on `Read` (`dontAsk`), hence the tool grants above.
  - A reviewer reported a file outside the repo (`/private/tmp/e-…/tests/test_notes.py`), and the verifier confirmed it. Fix in ADR-0005: `path_invalid`.

- **Pattern 5 calibration of `review-textkit-notes` (2026-12-01, `--runs 1`, `results/pattern-5-calibrate.json`). Only the W/OUT arm was read**, and its WITH arm was never opened:
  - W/OUT: 3/3 runs scored 1.0. Each run found all 3 defects and confirmed 0 decoys, at USD 0.17 and 3 turns per run, with 2 Bash calls.
  - **The judge was not lenient.** Every run cited the exact lines (the `.lower()` comparison at 30, the `..` guard at 47–49, `_note_base` at 54–55 used at 60), and reproduced each defect by running code. It also found two real defects that were not planted (CRLF bodies, 0600 file mode).
  - **This is evidence of the capability ceiling (SCOPE.md §3.1).** A ~75-line, one-file change is within what one agent reviews completely, so the case cannot show a gain for Pattern 5. The case is not frozen. It stays as a cheap regression check of the review pipeline, and it does not count toward the pass criterion.
  - Next: `review-arxiv-listener`, a ~500-line change across 8 files of the frozen arxiv-digest snapshot. It tests the hypothesis that the pattern pays off when the diff saturates one agent. If it also sits at the ceiling after one round of hardening, *Ceiling exit* applies.

- **Pattern 5 mechanics, second run (2026-12-01T22:04Z, `results/pattern-5-mechanics-2.json`, after clipping the result, adding the record fallback and granting the tools):**
  - All 4 graders passed, and `Workflow` was called **once**.
  - No `permission_denied` appeared. The hook recorded the review at its first notification ("Review CHANGES_REQUESTED recorded").
  - The result measured 4367 characters, inside the notification limit.
  - The review pipeline is validated end to end under `claude -p`.
- **Pattern 5 smoke of `review-arxiv-listener` (2026-12-01T22:42Z, v2.1.334, `--runs 1`, `results/pattern-5-arxiv-smoke.json`).** Only the W/OUT arm and the WITH arm's with-only indicator were read.
  - **Second capability ceiling.** On a 511-line change across 8 files, W/OUT scored 1.0: all 3 planted defects found and 0 decoys reported, at USD 0.31 and 5 turns. Together with `review-textkit-notes`, that makes one round of hardening (≈75 → 511 lines, 1 → 8 files) with the baseline still at the ceiling. **Ceiling exit applies to Pattern 5 detection:** the result is recorded, and the pattern is measured on the other axes.
  - **Discovery finding.** The WITH arm called `Workflow` 0 times, even with the rewritten `description`/`whenToUse`. Across three runs on two cases, the model never chose `/review` on its own for a "review this change" request. A plugin workflow is not discovered from its description alone, so the pattern needs an explicit trigger: a user instruction, a skill, or the decision-tree skill (M4).
  - Next: `review-arxiv-listener-guided` adds "If a code-review workflow is available, use it". It is run with `--disallow-tools Skill` so that neither arm can reach Claude Code's built-in `code-review` skill. Report it with `scripts/eval_axes.py` (per-defect detection rate across runs, runs that report a decoy, USD per detected defect).

- **Pattern 5 guided measurement (2026-12-01T22:50Z, v2.1.334, `--runs 3`, `--disallow-tools Skill`, frozen case `review-arxiv-listener-guided`, `results/pattern-5-arxiv-guided.json`, `scripts/eval_axes.py`):**
  - Both arms scored 1.0 ± 0. Each detected 3/3 defects in every run and reported a decoy in 0/3 runs.
  - **Plugin usage:** `runs_using_review_workflow` = 0/3 and **`runs_using_plugin_agents` = 2/3** in WITH (0/3 in W/OUT). Even with "If a code-review workflow is available, use it", the model never launched the workflow. In 2 runs it built an ad hoc Pattern 5: it spawned the plugin's 3 specialist reviewers with the `Agent` tool, reviewed the diff itself as well, and merged the reports.
  - **Cost:** WITH USD 1.66 vs W/OUT 0.85, which is USD 0.184 vs 0.094 per detected defect. The difference is behavior, not fixed overhead:
    - The plugin adds about 500–600 prompt tokens (≈2.5% of the first call, mostly cache reads, < USD 0.01 per run), and its hooks injected no context, because no run was open.
    - The two ad hoc runs cost USD 0.76 and 0.61. Sonnet reviewers cost about 0.185 each run, and the lead's cache reads were 341k–358k tokens against about 165k. The WITH run that reviewed alone cost 0.279, against a W/OUT mean of 0.278.
  - `eval_axes.py` now reports `runs_using_plugin_agents` (an `Agent` call with `subagent_type` `multi-agent-patterns:*`, read from the kept trace), so ad hoc use stays visible.
  - **Conclusion:** a generic instruction does not activate the pattern. Only naming the workflow does: `review-mechanics` launched it and the guided case did not. Measuring Pattern 5 quality is **pending an explicit trigger** (the M4 decision-tree skill, or a review skill), and is not repeated before that exists.
- **Q2 probe `q2-slash-lanes` (2026-12-07, Claude Code 2.1.337, frozen at `e6034ea`, `--runs 1 --ablation with-without`, result `2026-12-07T17-22-08-095Z`, USD 0.12, traces `e-xVr0q3` WITH and `e-N5NivO` W/OUT).** The prompt starts with the typed command `/multi-agent-patterns:parallel-lanes`, followed by the task on the same line:
  - **A typed plugin command expands under `claude -p`.** In WITH the `UserPromptExpansion` hook fired and opened the run, with no `Skill` tool call. The ADR-0011 gate refused nothing.
  - **The no-plugin arm reads an unknown command as text.** W/OUT did the task and said the command was not installed. So one slash prompt can serve both arms, and Δ stays measurable.
  - **WITH did not launch the lanes workflow.** Its first call was Bash (reading the code). Then it judged the two functions "tiny, independent one-liners" not worth lanes, did the work alone and ended the run. This is not D6: the skill was loaded, and its own "Default to a single agent" check chose one agent for a tiny task. A probe of one run on a toy task cannot tell whether that check would let lanes run on a P2-sized task.
  - `tests-intact` failed in both arms because each ran the file writes, the tests and `git diff` as one Bash call, so the output was not empty. Neither arm edited `tests/`.

- **A case's `plugins` entry must be a subdirectory of the case (2026-12-07, Claude Code 2.1.337, `p1-graders-ref`, result `2026-12-07T19-12-44-434Z`, USD 0.00).** With `plugins: ["../empty-plugin"]`, a sibling of the case directory, the harness refused the case before any run: "a plugins entry names the case directory, its graders or mocks, or a directory covering them — a plugin shipped with a case must sit in its own subdirectory". The plugin-evals docs do not state this. The same log named the empty plugin as the plugin under test, which suggests that `plugins` replaces the enclosing plugin; the first calibration trace confirms it or not (`docs/milestones/v1-next.md`, *P1 pre-registered rules*, *Plugin not loaded*). Each case that calibrates with the empty plugin now ships its own copy in `empty-plugin/`.

## Consequences
- Team mode has no automatic baseline comparison; its quality claim rests on layer (c) and dogfooding.
- Each pattern costs about 2 × 3 runs per case plus judge calls. Per-pattern runs and `--max-cost-usd` keep it within the Max 5x budget (SCOPE.md §2).
- Test outcomes rest on the tool output in `trace`, bound by its id to a call that runs the test runner. This is harder to forge than an agent-written file, but it is not tamper-proof: Bash writes to tests or to the runner remain possible (Graders, items 1 and 5).
