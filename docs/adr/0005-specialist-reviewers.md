# ADR-0005: Specialist Reviewers as a finder + verifier workflow

- **Status:** proposed
- **Date:** 2026-12-01
- **Pattern:** #5 Specialist Reviewers

## Context
Specialized reviewers (security, simplicity, edge cases, optionally UX) find more than one generalist, but they also produce false positives, and a verifier without explicit criteria approves everything (SCOPE.md §3.4). Reviews are a breadth task, where Anthropic's research system shows the largest gains from parallel subagents, at a much higher token cost (SCOPE.md §3.5).

## Decision
A **dynamic workflow** by default:
1. **Find:** one specialist subagent per dimension, run in parallel over the diff, each with an explicit severity rubric (blocker / major / nit) and a `schema` of findings.
2. **Verify:** each finding is checked by a fresh verifier subagent that must reproduce or refute it against the code.
3. **Report:** only confirmed findings, ranked by severity, with a verdict `APPROVE | CHANGES_REQUESTED`.

**Optional mode:** a debate in an agent team, where reviewers challenge each other's findings. Opt-in only, because it is noisy.

## Enforcement
- Findings and verdict are structured output (`schema`); the workflow, not a reviewer, decides what reaches the report.
- Only a refutation backed by evidence drops a finding, and that rule lives in code. A finding nobody could verify stays `unverified` and, if it is a blocker or major, blocks the APPROVE (see *Implementation*).
- Reviewers are read-only (no Edit/Write).

## Implementation (M1)
- `plugin/workflows/review.js`, launched with the Workflow tool as `multi-agent-patterns:review`, args `{original_task, decisions?}`. Without `original_task` it refuses to run (Pattern 6), and every agent prompt carries `<original_task>` and `<decisions>` verbatim.
- **Find:** the three existing specialists (`security`, `simplicity`, `edge-case`) run as a `pipeline`, so each dimension starts verifying as soon as its finder returns. No `ux` reviewer and no `dimensions` arg in v1.
- **Verify:** one fresh `finding-verifier` (read-only, `sonnet`) per finding. It returns `{confirmed, severity, evidence}`. The 20-character minimum for `evidence` is checked in code, for refutations only, and is not in the schema: the harness enforces schema constraints itself and throws after 5 retries, which turned a confirmation with short evidence into an `unverified` finding and skipped the retry below (found in run `wf_45c234f9-11e`, ADR-0004 *Evidence*).
- **Rules enforced in code** (`review.js`, and again in `on_verdict.py`). No model emits the verdict:
  - The final severity of a confirmed finding is the **less severe** of the finder's and the verifier's ratings. Both are kept (`finder_severity`, `verifier_severity`) so evals can measure how much verifiers downgrade.
  - A verifier with no result is retried once. If it fails again, the finding is `unverified` and keeps the finder's severity.
  - A refutation (`confirmed: false`) with empty or trivial evidence (under 20 characters) leaves the finding `unverified`, not refuted.
  - Cap: 5 findings per dimension, most severe first. A capped blocker or major counts as blocking (`capped_blocking`), because nobody verified it.
  - `CHANGES_REQUESTED` if any confirmed or unverified finding is a blocker or major, or `capped_blocking > 0`. Otherwise `APPROVE`. Unverified nits do not block.
  - A finder with no result aborts the workflow: that dimension was not reviewed, and an APPROVE would misstate the coverage.
  - The hook only ever coerces toward the stricter verdict (`coerced: true`). It rejects a result whose severities break the rules above.
- **Run state (ADR-0008).** `/review` behaves like `/verify`:
  - `PreToolUse(Workflow)` stores `pending_review = {tool_use_id, diff_sha}` and opens an ephemeral `review` run when no run is active. A typed `/review` opens nothing.
  - `on_verdict.py` persists `run.review` only if the diff hash is unchanged. It never touches the Pattern 1 `verdict` or `iterations`.
  - An ephemeral run ends once no `pending_*` is left, so a verify and a review launched together both land.
- **Result size.** The task-notification cuts `<result>` at about 8000 characters (ADR-0001).
  - `review.js` cuts `issue`, `evidence` and `verifier_evidence` to 400 code points each. If the result's JSON is still over 7000 characters, it lowers that cut by 20% at a time, down to 60. With 15 long findings, the cut ends near 100.
  - A result that still does not fit is read from the workflow record (ADR-0001).
- **Locations are checked.** In the M1 mechanics run, a verifier confirmed a finding about a file that does not exist. Two changes:
  - `finding-verifier` must start its evidence with real command output showing that `file:line` exists.
  - `on_verdict.py` sets `path_invalid` on every stored finding: `true` when the file is not a file inside the repo, or the line is past its end. Such findings are reported, not dropped, and the lead is told how many there are.
- **Labels** are `review:<dim>` and `check:<dim>:<i>[:retry]`, never `verifier`, so the Pattern 1 journal cross-check (`lib/journal.py`) ignores review runs.
- **Evals (ADR-0009, layer a):**
  - `plugin/evals/review/` is the quality case: 3 real defects in different dimensions and 2 decoys, one grader per defect. It measures Δ.
  - `plugin/evals/review-arxiv/` is the quality case on the private arxiv-digest snapshot: a ~500-line change across 8 files with 3 defects and 3 decoys. It needs the fixtures from `scripts/build-eval-fixtures.sh` (see its README).
  - `plugin/evals/review-mechanics/` names the workflow in its prompt to check the infrastructure (launch, background result under `claude -p`, run opened by the hook). It does not measure Δ. Unit tests: `test_review_workflow.py` (Node, stubbed `agent()`) and `test_review.py` (hooks).

### Known gaps (for M3, Pattern 7)
- Nothing gates on the review yet. Pattern 7 should require an `APPROVE` bound to the current diff hash, the way `TaskCompleted` requires a PASS.
- The stored review is not cross-checked against the workflow journal, unlike the Pattern 1 PASS. A Bash-forged `run.review` would pass until that check exists.
- The 20-character evidence floor is a heuristic: it stops empty and token refutations, not a confident wrong one.
- **The specialist reviewers can be invoked on their own.** Any session can spawn `security-`, `simplicity-` or `edge-case-reviewer` with the `Agent` tool, outside the workflow and outside a run. That use gets none of the pattern's guarantees, and the guided eval shows that the model does it (2/3 runs). Options for M3/M4:
  - State in each reviewer's description that it is meant to run through `multi-agent-patterns:review`.
  - Have the trigger skill route review requests to the workflow.
  - Measure the effect with `runs_using_plugin_agents`.

## MAST failure modes addressed
- FM-3.2 No or incomplete verification: every finding is verified independently.
- FM-3.3 Incorrect verification: false positives are refuted before reporting.
- FM-2.5 Ignored other agent's input: in debate mode, each reviewer must answer challenges.
- FM-2.4 Information withholding: the schema requires file, line and evidence per finding.

## Evidence
teams-lab (`docs/research/teams-lab-results.md`):
- T6: the workflow found the NFC bug that the three team reviewers of T3 missed.
- T3: the debate did correct a biased benchmark and discarded false positives, but with much end-of-task message noise; the lead's context grew from 68k to 88k.

## Consequences
- **Capability ceiling on small diffs (M1 calibration, ADR-0009).** On the ~75-line textkit case, the no-plugin baseline found all 3 defects with exact lines and confirmed no decoy in 3/3 runs, for USD 0.17 per run. For changes of that size the pattern cannot beat one agent on detection. Its expected value lies in large diffs (`review-arxiv`). If that case also sits at the ceiling, the pattern is judged on false positives, consistency and cost (ADR-0009, *Ceiling exit*).
- **Second ceiling (M1, ADR-0009).** The 511-line, 8-file `review-arxiv-listener` change was also reviewed completely by the baseline: 3/3 defects, 0 decoys, USD 0.31. Pattern 5 detection is recorded as at the ceiling for diffs up to this size. The pattern is now measured with `review-arxiv-listener-guided` on consistency, false positives and USD per detected defect.
- **A generic instruction is not enough (guided measurement, ADR-0009).** With "If a code-review workflow is available, use it", the workflow ran in 0/3 runs. In 2/3 runs the model built an ad hoc version instead: it spawned the plugin's reviewers with `Agent`, without per-finding verifiers, code-enforced verdict rules, diff binding or `<original_task>`. It detected the same defects at twice the cost (USD 1.66 vs 0.85). The pattern activates only when it is named, so quality measurement waits for an explicit trigger: the M4 recommender skill and confirmation gate (ADR-0011).
- **Discovery.** The model did not choose `/review` on its own in any of 3 runs over 2 cases, with or without the rewritten `whenToUse`. The workflow is reliable once it is invoked (the mechanics case), but invoking it needs an explicit trigger: the user, a skill, or the M4 recommender skill (ADR-0011).
- Cost: one finder per dimension plus one verifier per finding; cap findings per dimension to bound it.
- Debate mode costs lead context and requires agent teams; without `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS` only the workflow mode exists.
- Workflow mode is fully covered by `claude plugin eval` (ADR-0009).
- Teammate hygiene in debate mode: shut down reviewers when done, one final message each (CLAUDE.md rule 6).
