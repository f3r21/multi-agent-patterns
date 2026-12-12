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

    > **Amendment (2026-12-12).** Two more steps in `on_verdict.py`, both from the release smoke test (`scripts/smoke.py`, js-review and go-review). (1) Reviewers reported absolute paths (`/Users/<name>/…`); an absolute path inside the repo is now stored repo-relative, and one outside it is kept as given and marked `path_invalid`. Verify records are not rewritten, because the journal cross-check compares them field by field. (2) The three reviewers reported the same bug as three findings; findings that point at the same file within 3 lines are now grouped: the first (most severe) gets `reported_by`, the others `duplicate_of`, the message lists the group once and says how many repeat. Nothing is dropped and the verdict is unchanged, because agreement between reviewers is a signal. Also, a review run opened outside a pattern run now says in its message that it ended on its own. Tests: R16 below (relative paths), `PathInvalidTest::test_findings_near_the_same_line_are_grouped_not_dropped`, `ReviewFlowTest::test_review_outside_run_opens_and_closes_ephemeral_run`.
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

## Guarantees
Each guarantee with the test that exercises it in the positive and in the negative (ADR-0010). Test files are in `plugin/hooks/tests/`. `test_review_workflow.py` runs `review.js` under Node with a stubbed `agent()`; `test_review.py` runs the hooks on synthetic payloads.

| # | Guarantee | Positive | Negative |
|---|---|---|---|
| R1 | Every finder and verifier prompt carries `<original_task>` and `<decisions>` from `args`; no `original_task`, no run | `test_review_workflow.py::test_every_prompt_carries_the_task_and_no_label_is_verifier` | `::test_missing_original_task_refuses_to_run` |
| R2 | The agent schemas carry no length or count caps (the harness would kill the agent instead) | `test_workflow_schemas.py::test_no_caps_in_agent_schemas`, `::test_every_workflow_is_covered` | `::test_the_check_sees_a_cap` |
| R3 | One finder per dimension; a finder with no result aborts the review | `test_review_workflow.py::test_no_findings_approves` | `::test_missing_finder_throws` |
| R4 | Each finding gets a verifier, retried once; a finding nobody verified stays `unverified` with the finder's severity | `::test_verifier_retry_that_answers_confirms` | `::test_verifier_failing_twice_leaves_finding_unverified`; `test_review.py::ReviewFlowTest::test_invalid_results_rejected` ("unverified lowered severity") |
| R5 | A refutation drops a finding only with at least 20 characters of evidence, in the workflow and again in the hook; the floor applies to refutations only | `test_review_workflow.py::test_refuted_blocker_is_dropped`, `::test_confirmation_with_short_evidence_stays_confirmed`; `test_review.py::ReviewFlowTest::test_refutation_with_evidence_stays_refuted` | `test_review_workflow.py::test_refutation_without_evidence_is_unverified`; `test_review.py::ReviewFlowTest::test_refutation_without_evidence_becomes_unverified` |
| R6 | A confirmed finding has the less severe of the two ratings, and both are kept; a verifier cannot raise it | `test_review_workflow.py::test_severity_is_the_less_severe_and_both_are_kept` | `test_review.py::ReviewFlowTest::test_invalid_results_rejected` ("verifier upgraded severity") |
| R7 | At most 5 findings per dimension, most severe first; a capped blocker or major still blocks | `test_review_workflow.py::test_cap_drops_nits_before_majors` | `::test_cap_keeps_most_severe_and_capped_blocking_requests_changes`; `test_review.py::ReviewFlowTest::test_approve_with_capped_blocking_is_coerced`, `::test_invalid_results_rejected` ("capped_blocking over capped") |
| R8 | The verdict comes from code: `CHANGES_REQUESTED` with any confirmed or unverified blocker or major, or a capped one | `test_review_workflow.py::test_only_nits_approve`, `::test_no_findings_approves` | `::test_confirmed_blocker_requests_changes` |
| R9 | The hook re-applies the verdict rule and only ever coerces toward the stricter verdict | `test_review.py`, `ReviewFlowTest::test_nits_only_stay_approve`, `::test_changes_requested_with_only_nits_is_kept` | `::test_approve_with_blocking_finding_is_coerced` |
| R10 | The hook rejects a result off the schema or the rules | `::test_approve_persisted_by_hook` | `::test_invalid_results_rejected` |
| R11 | Only this launch's notification is accepted: same `<tool-use-id>` and `<task-id>`, status `completed` | `::test_pending_review_captured_with_hash_and_launch_ids`, `::test_approve_persisted_by_hook` | `::test_notification_for_other_tool_use_ignored`, `::test_notification_with_other_task_id_ignored`, `::test_failed_status_records_nothing` |
| R12 | The review is stored only if the diff is unchanged since launch | `::test_approve_persisted_by_hook` | `::test_code_changed_during_review_discards_it` |
| R13 | A cut notification is read from this launch's workflow record | `TruncatedResultTest::test_truncated_review_read_from_record` | `::test_truncated_without_record_says_so`, `::test_record_of_another_launch_is_ignored` |
| R14 | A review never touches Pattern 1 state, and its journal never satisfies the Pattern 1 gate | `ReviewFlowTest::test_review_does_not_touch_pattern_1_state` | `::test_review_journal_does_not_satisfy_completion_gate` |
| R15 | Outside a run, a Workflow launch opens an ephemeral run that ends once every launch reported; a typed `/review` opens none | `::test_review_outside_run_opens_and_closes_ephemeral_run`, `::test_ephemeral_run_ends_only_after_verify_and_review_report` | `::test_typed_review_command_does_not_open_run` |
| R16 | A finding whose `file:line` is not in the repo is marked `path_invalid` and reported, not dropped | `PathInvalidTest::test_file_line_checked_inside_repo_and_reported_not_dropped` (valid paths) | Same test (missing file, line past the end, outside the repo) |
| R17 | The result fits the notification: text fields are clipped until the JSON is at most 7000 characters | `test_review_workflow.py::test_short_fields_are_not_clipped` | `::test_fifteen_long_findings_fit_the_notification` |
| R18 | `diff_base` only in a `super-team` run, and equal to the run's base | `::test_every_prompt_names_the_diff_against_head_by_default_or_the_diff_base`; `test_super_team.py::DiffBaseTest::test_the_launch_binds_to_the_base_not_to_head` | `DiffBaseTest::test_verify_and_review_must_name_the_runs_base`; `HeadScopeTest::test_a_diff_base_outside_super_team_is_refused` |
| R19 | `review` runs only when launched by name, and outside a run only when the user named it | `test_workflow_entry.py::WorkflowEntryTest::test_a_launch_by_name_is_recorded` | `::test_an_inline_copy_is_refused`, `::test_a_script_path_copy_of_any_plugin_workflow_is_refused`; `test_trigger_gate.py::GateTest::test_unnamed_workflow_outside_a_run_is_refused_before_any_side_effect` |
| R20 | The reviewers and the finding-verifier deny every file-writing tool in their frontmatter | `test_agents.py::ReadOnlyAgentsTest::test_every_read_only_agent_denies_the_write_tools` | `::test_every_agent_in_the_plugin_is_checked` (a new agent fails until it is classified) |
| R21 | In a `super-team` run, `[IMPL]` closes only with an APPROVE bound to the current diff | `test_super_team.py::ClosureS4Test::test_impl_closes_with_pass_and_approve_on_the_current_diff` | `::test_impl_without_a_review_is_refused`, `::test_changes_requested_is_refused`, `::test_an_approve_for_an_older_diff_is_refused` |

End to end: `review-mechanics` (ADR-0009). Its graders are positive only: `workflow-launched` (R19), `result-arrived` bound to the launch's `tool_use_id` (R1 did not refuse, R11), `run-opened` (R15). The `verdict-line` grader is written by the agent and covers no guarantee.

**Not guaranteed.**
- **A severity downgrade cannot loosen the verdict.** R6 takes the less severe rating, so a verifier can confirm a blocker or major as a nit, and that **can produce an APPROVE**. R9 covers the hook's coercion of the verdict, not severities. `finder_severity` and `verifier_severity` are kept so the frequency can be measured before deciding whether the design changes (tracked in [#1](https://github.com/f3r21/multi-agent-patterns/issues/1)).
- **Read-only reviewers.** R20 is frontmatter enforced by the harness. Reviewers and verifiers keep Bash, so they can still write.
- **A review that cannot be forged.** The stored `run.review` is not cross-checked against the workflow journal, unlike the Pattern 1 PASS (*Known gaps*).
- **That specialists run only through the workflow.** They can be spawned with `Agent` directly, without any of the guarantees above (*Known gaps*).
- **That a refutation is right.** The 20-character floor stops empty refutations, not a confident wrong one. Verifier evidence starting with real command output is a prompt rule; R16 is its code backstop.
- **The meaning of blocker, major and nit.** Only the enum is in the schema; the rubric is prompt text.
- **Outside Pattern 7, nothing gates on a review.**
- **Debate mode** is not implemented.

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
