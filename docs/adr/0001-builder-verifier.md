# ADR-0001: Builder + Verifier with a hash-bound PASS

- **Status:** proposed
- **Date:** 2026-12-01
- **Pattern:** #1 Builder + Verifier

## Context
A builder that grades its own work misses its own gaps. Anthropic's *Multi-agent coordination patterns* (SCOPE.md §3.4) recommends generator-verifier, but warns that a verifier without explicit criteria approves everything and that loops need an iteration cap plus a fallback to a human. MAST (Cemri et al., arXiv 2503.13657 v3; SCOPE.md §3.3) puts a whole category, FC3 Task Verification, on this failure.

## Decision
Every verification round uses a **fresh** verifier that never saw the builder's context. Two carriers, both `proposed`; the workflow is preferred:

1. **Preferred: workflow `/verify`.** One subagent with a `schema` that forces `{verdict: "PASS"|"FAIL", findings: [{file, line, severity, issue}]}`. The verdict is structured output, so the format is guaranteed by code. It works the same with or without agent teams.
2. **Fallback: `verifier` teammate.** A hook on `SubagentStop`/`TeammateIdle` reads the verifier's final message (or `agent_transcript_path`) and extracts a JSON verdict block.

**Carrier 1 is viable (M1 spike, `docs/research/m1-spike-results.md` Q3).** `PostToolUse(Workflow)` fires at launch with `status: "async_launched"` (`taskId`, `runId`, `transcriptDir`) and no result. The final result arrives as a `UserPromptSubmit` whose `prompt` is a `<task-notification>` carrying `<tool-use-id>`, `<task-id>`, `<status>` and `<result>{json}</result>`. The verdict hook listens there.
- **The `<result>` is cut at about 8000 characters** (M1 pattern 5 mechanics run, ADR-0009), with `... (truncated N chars, full result in <output-file>)` appended, so a long result does not parse.
  - `verify.js` cuts each `issue` to 400 code points, and `lib/journal.py` applies the same cut before comparing with the verifier's full output.
  - If `<result>` still does not parse, the hook reads `result` from the workflow record `<dir of transcript_path>/<session_id>/workflows/<wf_run_id>.json`. It requires `taskId` = `pending.task_id` and `status: completed`.
  - The path comes from the payload and `pending_verify`, never from the notification. The `<output-file>` it names is in tmp, so the hook never reads it. Carrier 2 is only for agent teams; its `SubagentStop` hook must filter on `agent_type`, because internal agents also stop with `agent_type: ""`.

**M1 implementation.** Only carrier 1 ships in M1, and carrier 2 is deferred. Inside an agent team, the lead launches `/verify` through the Workflow tool (teams-lab T6 showed a lead can launch workflows).
- When `/verify` is launched outside a pattern run, the launch hook opens an ephemeral run (`pattern: verify`) to hold `pending_verify`. The verdict hook ends that run once it has recorded the verdict.
- A typed `/multi-agent-patterns:verify` may not go through `PreToolUse(Workflow)`; still to be confirmed interactively. In that case no `pending_verify` exists and the verdict is reported but not persisted. The `build-verify` skill therefore launches it through the Workflow tool.

The loop has `max_rounds` (default 3). After that, it stops and escalates to the human with the last findings.

> **Amendment (2026-12-07).** Until this date the stop was a message only: the hook told the lead to escalate, and nothing refused a 4th round. Since the lead may end its own run (`run_ctl end`) and start another, a counter in the run could also be reset. Now, a FAIL recorded at `iterations >= max_rounds` in a pattern run (any non-ephemeral run, Pattern 7 included) makes `on_verdict.py` write `.team/escalations/<session_id>.json` with the round and the findings. While it exists, `on_run_entry.py` refuses with exit 2 every `verify` launch and every `build-verify` run in that session, ended run or not, and tells the lead to stop and ask the user. The user's next prompt (a `UserPromptSubmit` that is not a `<task-notification>`) clears it. A standalone `/verify` opens a new ephemeral run each time and keeps no count, so it never escalates on its own. Tests: `test_verify.py::EscalationTest`.

## Enforcement
- **Hash captured before verifying.** `PreToolUse` on the Workflow/Agent call that launches the verifier computes the diff hash (tracked diff vs `HEAD` + untracked files, as in `prototypes/teams-lab/hooks/diff_hash.py`). It stores `pending_verify: {tool_use_id, diff_sha}` in the run state (ADR-0008). `PostToolUse(Workflow)` adds `task_id`, `run_id` and `transcript_dir` to that entry.
- **Verdict persisted by a hook, never by the verifier** (CLAUDE.md rule 2). A `UserPromptSubmit` hook parses `<task-notification>` and accepts the `<result>` only when all of these hold:
  - `<tool-use-id>` matches `pending_verify.tool_use_id`. The `tool_use_id` is the binding key because it is known before launch; `<task-id>` must also match `task_id`.
  - `<status>` is `completed`.
  - The `<result>` validates against the verdict schema.
- **Any other notification is ignored.** A notification typed by a person has the same keys as a real one, and only the tool-use-id match separates them. For extra assurance, the hook can cross-check `<transcript_dir>/journal.jsonl`.
- **No PASS with a blocker or major finding.** The rule is enforced in code twice, not only in the verifier prompt. `verify.js` turns such a PASS into FAIL with `coerced: true`. `on_verdict.py` applies the same rule to any result, in case it did not come through `verify.js`. Tests: `test_verify_workflow.py` (Node, stubbed agent) and `test_verify.py`.
- **Hash recheck.** The hook then recomputes the hash. If it differs from `pending_verify.diff_sha`, the code changed during verification and the verdict is discarded.
- **Completion gate.** `TaskCompleted` on an `[IMPL]` task exits 2 unless the stored verdict is PASS **and** its hash equals the current hash. Any later edit invalidates the PASS (`Stale verdict`).
- **Journal cross-check (M1).** `TaskCompleted` also requires the stored PASS to match the **latest** verifier result in the workflow journal, at `<dir of transcript_path>/<session_id>/subagents/workflows/<wf_run_id>/journal.jsonl` (format observed in v2.1.333).
  - The match covers `wf_run_id`, `sessionId`, `verdict` and `findings`. The verifier is found by its agent label `verifier`.
  - The path is derived from the payload, not from run state. The journal sits outside the project tree, so a PASS written into `.team/` through Bash with no real verifier run behind it is rejected, and so is one that overrides a later FAIL.
  - Limits: the journal does not record the diff (see the ADR-0008 hardening notes). After an adopt, the fork must verify again, because its journals live under the new `session_id`.
- The verifier has no Edit or Write tool. Its Bash access is needed for `git diff` and tests; a Bash write to `.team/` is blocked by ADR-0008 §6, and a forged verdict still fails the hash check.

## Guarantees
Each guarantee with the test that exercises it in the positive and in the negative (ADR-0010). Hook tests run the real hook scripts on synthetic payloads in the real format; workflow tests run `verify.js` under Node with a stubbed `agent()`. Test files are in `plugin/hooks/tests/`.

| # | Guarantee | Positive | Negative |
|---|---|---|---|
| V1 | The verdict has the schema `{verdict: PASS\|FAIL, findings[{file, line, severity, issue}]}` | `test_verify.py`, `VerifyFlowTest::test_pass_persisted_by_hook` | `::test_result_outside_schema_rejected`: `{"verdict":"LGTM"}` records nothing |
| V2 | The diff hash is captured at launch, and the launch ids go only to the matching launch | `::test_pending_verify_captured_with_hash_and_launch_ids` | `::test_launch_ids_go_only_to_the_matching_pending_verify`: a `PostToolUse` with another `tool_use_id` adds nothing |
| V3 | Only the notification of this launch is accepted: same `<tool-use-id>` and `<task-id>`, status `completed` | `::test_pass_persisted_by_hook` | `::test_notification_for_other_tool_use_ignored`, `::test_notification_with_other_task_id_ignored`, `::test_failed_status_records_nothing` |
| V4 | The verdict comes from this launch's result: the workflow record (same `taskId`, `completed`) when the notification is cut, else the unescaped notification | `test_review.py`, `TruncatedResultTest::test_truncated_verify_read_from_record`; `test_verify.py::VerifyFlowTest::test_escaped_notification_result_is_unescaped` | `TruncatedResultTest::test_truncated_verify_without_record_says_so`, `::test_verify_record_of_another_launch_is_ignored` (another `taskId`, or not `completed`) |
| V5 | No PASS with a blocker or major finding, in `verify.js` and again in the hook | `test_verify_workflow.py::test_pass_with_only_nits_is_returned_as_is`, `::test_model_fail_is_not_marked_coerced`; `test_verify.py::VerifyFlowTest::test_pass_with_only_nits_stays_pass` | `test_verify_workflow.py::test_pass_with_blocker_or_major_is_coerced_to_fail`; `test_verify.py::VerifyFlowTest::test_pass_with_blocking_finding_becomes_fail`, `::test_coerced_pass_cannot_complete_impl_task` |
| V6 | A verdict is discarded when the code changed during verification | `::test_pass_persisted_by_hook` (stored `diff_sha` = current hash) | `::test_code_changed_during_verification_discards_verdict` |
| V7 | The hash covers the tracked diff and untracked files, minus `.team/`, `.claude/`, the root `COORDINATOR.md` and `hash_exclude` | `test_diff_hash.py`, `DiffHashTest::test_new_py_changes_hash`, `::test_tracked_source_edit_changes_hash`, `CoordinatorFileTest::test_only_the_root_file_is_excluded` | `DiffHashTest::test_new_pyc_does_not_change_hash`, `::test_other_generated_artifacts_do_not_change_hash`, `::test_tracked_pyc_rewrite_does_not_change_hash`, `CoordinatorFileTest::test_an_untracked_root_coordinator_does_not_change_the_hash_or_the_changed_files`, `test_verify.py::TaskCompletedTest::test_team_dir_changes_do_not_change_hash` |
| V8 | An `[IMPL]` task completes only with a stored PASS bound to the current hash | `test_verify.py`, `TaskCompletedTest::test_current_pass_confirmed_by_journal_allows_completion`, `VerifyFlowTest::test_launch_notify_journal_complete`; `::test_non_impl_task_not_gated` | `TaskCompletedTest::test_impl_without_verdict_blocked`, `::test_impl_with_fail_blocked`, `::test_stale_pass_blocked`, `::test_untracked_file_also_invalidates_pass` |
| V9 | The stored PASS must equal the session's latest `verifier` result in the workflow journal (`wf_run_id`, `sessionId`, verdict, clipped findings) | `::test_current_pass_confirmed_by_journal_allows_completion`, `::test_long_issue_clipped_by_workflow_still_matches_journal`; `test_verify_workflow.py::test_long_issue_is_clipped_like_the_journal_check` | `::test_forged_pass_without_journal_blocked`, `::test_forged_pass_over_latest_fail_blocked`, `::test_pass_from_older_run_when_a_newer_verifier_ran_blocked`, `::test_non_verifier_journal_entries_ignored`, `::test_journal_result_from_another_session_blocked`; `test_review.py::ReviewFlowTest::test_review_journal_does_not_satisfy_completion_gate` |
| V10 | `verify.js` runs one plugin `verifier` with that label, the task and decisions verbatim from `args`, and refuses to run without `original_task` | `test_verify_workflow.py::test_one_plugin_verifier_labelled_verifier_with_the_task_and_decisions_verbatim`, `::test_without_decisions_the_block_says_none_recorded` | `::test_missing_original_task_refuses_to_run`, `::test_no_verdict_throws` |
| V11 | `.team/` is written only by hooks; `run_ctl` has no verdict command | `test_control_files.py`, `EditWriteTest::test_hooks_still_write_the_record`, `BashTest::test_lead_run_ctl_end_allowed`, `::test_workflow_subagent_git_diff_allowed` | `EditWriteTest::test_write_into_team_dir_blocked`; `BashTest::test_lead_echo_into_team_dir_blocked`, `::test_teammate_touching_team_dir_blocked`, `::test_lead_run_ctl_chained_with_write_blocked`; `test_session.py::SessionEndAndRunCtlTest::test_run_ctl_has_no_verdict_command`; `test_project_root.py::ProjectRootTest::test_forged_team_in_a_worktree_is_never_read` |
| V12 | Outside a run, a Workflow launch opens an ephemeral run that ends after its verdict; a typed `/verify` opens none | `test_verify.py::VerifyFlowTest::test_verify_outside_run_opens_and_closes_ephemeral_run`; `test_review.py::ReviewFlowTest::test_ephemeral_run_ends_only_after_verify_and_review_report` | `test_verify.py::VerifyFlowTest::test_typed_verify_command_does_not_open_run` |
| V13 | `diff_base` only in a `super-team` run, as a full sha | `test_super_team.py`, `HeadScopeTest::test_a_plain_verify_run_binds_to_head`; `test_verify_workflow.py::test_the_verifier_reads_the_diff_against_head_by_default`, `::test_a_diff_base_makes_the_verifier_read_the_whole_run` | `HeadScopeTest::test_a_diff_base_outside_super_team_is_refused`; `test_verify_workflow.py::test_a_diff_base_that_is_not_a_full_sha_refuses_to_run` |
| V14 | `verify` runs only when launched by name, so its hooks always see it | V2 positive | `test_workflow_entry.py::WorkflowEntryTest::test_a_script_path_copy_of_any_plugin_workflow_is_refused` (`verify` subtest) |
| V15 | `max_rounds` escalates to the human: it blocks new verifications in the session until the user's next prompt (amendment above) | `test_verify.py`, `EscalationTest::test_below_the_cap_or_a_pass_sets_no_flag`, `::test_an_ephemeral_verify_run_sets_no_flag`, `::test_the_users_next_prompt_clears_the_flag`, `::test_another_session_is_not_affected`, `::test_a_typed_build_verify_after_an_escalation_passes_in_the_observed_order` | `::test_fail_at_max_rounds_blocks_verify_and_build_verify_after_the_run_ends`, `::test_a_task_notification_does_not_clear_the_flag`, `::test_a_super_team_run_escalates_too`, `::test_an_unreadable_flag_still_blocks`, `::test_a_typed_build_verify_is_refused_if_expansion_came_first` |

End to end: `verify-mechanics` (ADR-0010, condition 1), run with `--ablation none`. Its graders map to the table:
- `skill-started` and `run-opened`: the `build-verify` skill opens a pattern run;
- `workflow-launched`: V14;
- `result-arrived`: the notification bound to the launch's `tool_use_id`, status `completed` (V3);
- `verdict-recorded`: the run record printed by `run_ctl status` holds a verdict with a sha256 `diff_sha` and the launch's `tool_use_id` (V1, V2, V3, V6);
- `run-ended`: the lead's `run_ctl end`.

All of them are positive. Every negative is a hook unit test. `super-team-mechanics` also launches `verify` in order (`workflow-order`), but no grader of that case checks the verify result.

**Not guaranteed.**
- **A fresh verifier context.** A workflow `agent()` is a new subagent; that is the harness, not plugin code, and no test checks it.
- **A read-only verifier.** `disallowedTools` in `agents/verifier.md` is enforced by the harness (`test_agents.py` checks only that the frontmatter asks for it). The verifier still has Bash, and the prompt asks it not to write. A change it makes is only detected afterwards, by V6.
- **Explicit criteria and an adversarial stance.** Prompt only (`agents/verifier.md`).
- **A cap for a standalone `/verify`.** Each launch opens a new ephemeral run with no count, so V15 applies only inside a pattern run.
- **Prompts that do not come from the user.** Any `UserPromptSubmit` that is not a `<task-notification>` clears the escalation. No plugin hook or workflow generates one, but prompts injected by the harness (`/loop`, scheduled tasks, possibly teammate messages in agent teams) would. Not yet checked interactively.
- **The escalation record without the sandbox.** Bash can delete `.team/escalations/` unless the sandbox denies writes to `.team/`: the same limit as the run records (ADR-0008, OS-level deny).
- **A typed `/build-verify` right after an escalation.** It passes only because the harness fires `UserPromptSubmit` (which clears the flag) before `UserPromptExpansion` (which checks it). That order comes from the M1 spike (`docs/research/m1-spike-results.md` Q1, interactive, v2.1.333) and was not re-checked on later versions or under `-p`. If it flipped, the user's own command would be refused once, and their next message would clear the flag. `EscalationTest` pins both orders.
- **A forked session.** `run_ctl adopt` re-keys a run to a new session id, which carries no escalation. A fork is started by the user.
- **Carrier 2** (a `verifier` teammate read at `SubagentStop`/`TeammateIdle`) is not implemented.

## MAST failure modes addressed
- FM-3.2 No or incomplete verification: completion is impossible without a PASS.
- FM-3.3 Incorrect verification: fresh context plus explicit findings schema; a PASS cannot outlive the diff it judged.
- FM-3.1 Premature termination: the `TaskCompleted` gate blocks closing early.
- FM-1.5 Unaware of stopping conditions: `max_rounds` + escalation to a human.

## Evidence
teams-lab (`docs/research/teams-lab-results.md`):
- T2: lanes stayed blocked until a PASS existed. The lab verifier wrote `verdict.json` itself (probably via Bash), which is what this ADR removes.
- T4c: the gate rejected a PASS from an earlier diff (`Stale verdict: 6c8a083c5c3a → a33bbd4f2f41`); a new verifier unblocked the close.
- T4b: the lead launched the verifier before closing.

M1 interactive test (`docs/research/m1-interactive-test.md`):
- **Stale verdict worked.** An edit after the PASS blocked `TaskCompleted`.
- **A false negative.** The verifier ran the tests, so Python wrote untracked `__pycache__/*.pyc` in a fixture with no `.gitignore`. The diff hash changed, and the verdict was discarded as "the code changed during verification".
  - Fix: `diff_hash` now skips the generated artifacts listed in `plugin/hooks/config.json` `hash_exclude` (`__pycache__/`, `*.pyc`, tool caches, `node_modules/`, `.DS_Store`, `.coverage`). The exclusion applies both to untracked files and to the `git diff` pathspec.

    > **Amendment (2026-12-12).** The defaults also cover non-source build caches of other ecosystems (`.venv/`, `.tox/`, `.gradle/`, `.next/`, `.turbo/`, `.nyc_output/`, `.dart_tool/`, `zig-cache/`, `*.class`, `*.o`). `max_rounds` (default 3) is a user option in `/config`, frozen into each run at start (ADR-0008 amendment of the same date).
  - Untracked files are **not** ignored wholesale: a new source file from the builder must change the hash. Ignoring all of them is the `_capture_diff` bug of Antigravity v1.2.0.
  - Regression tests: `plugin/hooks/tests/test_diff_hash.py`.

m1-spike (`docs/research/m1-spike-results.md`, Q3): two runs of a one-agent workflow. A marker that exists only in the script's `return` appeared in the `<task-notification>` `UserPromptSubmit`. The marker was not in `SubagentStop`, which has no `last_assistant_message` for schema agents, or in `Notification`, which never fired `agent_completed`.

## Validation
- In `-p` mode (and the Agent SDK) teammates are not spawned; a named subagent runs as a plain subagent. `claude plugin eval` runs in `-p`, so it covers only the workflow carrier (and the fallback without teams).
- The teammate carrier is covered by hook unit tests with synthetic payloads (no LLM) and by an interactive tmux harness or dogfooding in v1.1 (ADR-0009).

## Consequences
- Cost: one extra fresh agent per round, plus re-verification after any edit. Token use explains ~80% of variance in multi-agent performance (SCOPE.md §3.5), so `max_rounds` stays small.
- Known gap: a Bash write could still alter files between hash capture and verdict; the recompute catches it but costs a round.
- Without `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS`: the workflow carrier is the only one, which is why it is preferred.
- Pending from SCOPE.md §4: idle cost of live teammates and `/resume` behavior (see ADR-0008 §3b).
