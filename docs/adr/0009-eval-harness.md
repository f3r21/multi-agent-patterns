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
| (c) Team mode | Interactive tmux harness (like `prototypes/teams-lab/TEST_PLAN.md`) or dogfooding in arxiv-digest (M4) | Agent-team carriers of #1, #2, #5 debate, #6, #7 | Manual; no automatic Δ |

### Layer (a) in detail
- **Location.** The eval dir must sit under the plugin root (`--eval-dir` rejects `..`), so suites live in `plugin/evals/`, the default.
- **Fixtures (mixed).**
  - *Synthetic `textkit`*: a tiny Python package with **visible tests only**, generated inline by each case's `scaffold.sh` (`plugin/evals/smoke/scaffold.sh`). It is used for gates and small-scope behavior. Anything placed in the workspace is visible to the evaluated agent, so the harness has no hidden tests. Hidden and stress cases are part of **Pattern 3's design**: its own evaluator runs them (ADR-0003). They are not an eval mechanism.
  - *Frozen arxiv-digest snapshot* at commit `2aa954a`, built by `scripts/build-eval-fixtures.sh` with `git archive`. It has no history, which avoids the cross-arm leak described in bake-off-variance.md. It goes to `plugin/evals/fixtures/` (gitignored, never published). The scaffold extracts it and runs `git init` + a base commit. **To verify in M1:** whether a scaffold can read a path outside its case directory. If not, the case copies the tarball in at build time.
- **Cases.** One directory per pattern, `tags: [pattern-N, synthetic|arxiv, fallback?]`. The prompt describes the **task**, never the pattern, because the baseline arm has no plugin. `runs: 3`; model and effort pinned in `execution`.
- **Graders, and the weakness they inherit (CLAUDE.md rule 2 applied to evals).** The documented way to check a test run is to have the prompt write the outcome to a file and grade that file. The evaluated agent writes that file, so it can be forged. Therefore:
  1. `regex` with `target: trace` looks for the test runner's summary line in the tool output. The docs do not say whether `trace` includes tool results. The M0 smoke case has the grader `trace-has-tool-output` to answer this. If tool output is not in the trace, this grader cannot exist, and that is a **known weakness** of the harness.
  2. An `llm` grader with `focus: trace` judges the transcript against a MAST-derived rubric. The judge sees only the first 12 and last 12 messages, so prompts ask for the test run as the **last** step, to keep its output in the window.
  3. The result file is a secondary signal only, never a case's sole grader.
  4. A `tool_used` grader with `input_match` confirms the test command ran.
  5. Indicators with `arm: with-only` (`tool_used: Skill` or `Workflow`) show the plugin fired; they do not score.
- **Pass criterion per pattern (v1).** Report Δ with spread: mean ± standard deviation of each arm, from `--json`. A pattern beats the baseline only if **Δ exceeds the observed spread of the W/OUT arm**; Δ > 0 is not enough. If 3 runs do not separate the arms, raise runs for that pattern instead of declaring a winner (ties go to the control, as in bake-off-variance.md).
- **Budget (Max 5x).** Evals always run **per pattern** and always with a cost cap:

  ```bash
  claude plugin eval ./plugin --tag pattern-N --scaffold --max-cost-usd 5 --json plugin/evals/results/pattern-N.json
  ```

  The default cap is USD 5 per pattern, raised explicitly when runs are raised. `--trust-plugin` and `--allow-tools Bash Edit Write` are added only for cases that need them.

### M0 skeleton
- `plugin/evals/smoke/` (`case.yaml` + `scaffold.sh`): fix one bug in `textkit/slug.py`, run the tests last with `tee test-result.txt`. Graders: `tool_used` (the test command ran), `regex` on the result file, `regex` on `trace` (the probe above), and `tool_used` with `max: 0` (tests not edited). The plugin has no components yet, so WITH ≈ W/OUT. The smoke case validates the pipeline, not quality.
- `plugin/hooks/tests/fixtures/payloads/`: five synthetic payloads (lead spawning a lane, an out-of-scope teammate Edit, an Edit from a session with no run, a workflow-subagent Bash, a `TaskCreated` without `<original_task>`).
- Layer (c) is described only; its harness is built with the team-mode patterns (M1/M2).

## Enforcement
Not applicable; this ADR defines measurement. The harness respects rule 2 by not trusting agent-written result files as a sole signal.

## MAST failure modes addressed
The `llm` rubric per pattern lists the FM-x.y modes from that pattern's ADR (MAST v3, arXiv 2503.13657). For example, the Pattern 1 rubric checks FM-3.2 (No or incomplete verification) and FM-3.3 (Incorrect verification) in the transcript.

## Evidence
- `claude plugin eval --help` and the plugin-evals docs (Claude Code v2.1.269+) for the grader types and scaffold limits.
- The M0 smoke case **could not run inside the sandboxed authoring session**. The harness creates each run's workspace with `mkdtemp` directly under `/tmp` (`EPERM: mkdtemp '/tmp/e-…'`) and writes `~/.claude.json`, and that session's sandbox blocks both paths. It must be run from a normal terminal. Its result (Δ, and whether `trace` includes tool output) will be recorded here.

## Consequences
- Team mode has no automatic baseline comparison; its quality claim rests on layer (c) and dogfooding.
- Each pattern costs about 2 × 3 runs per case plus judge calls. Per-pattern runs and `--max-cost-usd` keep it within the Max 5x budget (SCOPE.md §2).
- If `trace` does not include tool output, test outcomes rely on the `llm` judge and a forgeable file. Quality cases should then prefer arxiv-digest tasks whose result can be judged from the final diff in the transcript.
