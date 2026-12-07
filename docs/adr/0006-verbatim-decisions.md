# ADR-0006: Verbatim task + decisions in every handoff

- **Status:** proposed
- **Date:** 2026-12-01
- **Pattern:** #6 Verbatim + Decisions

## Context
Every delegation loses information. Cognition's *Don't Build Multi-Agents* (SCOPE.md §3.6) argues that actions carry implicit decisions, so passing the prompt verbatim is not enough: sub-agents also need the contracts, conventions and choices already made. A paraphrased task drifts from what the user asked.

## Decision
Every task handed to another agent carries two blocks:
- `<original_task>`: the user's request, verbatim.
- `<decisions>`: contracts, conventions and choices already made (APIs, file layout, rejected alternatives).

Mechanism per carrier:
- **Agent teams:** the task description must contain both blocks.
- **Workflows:** the blocks are interpolated from `args` (`args.original_task`, `args.decisions`) into every agent prompt by code.

## Enforcement
- **Teams:** `TaskCreated` exits 2 if the task description lacks `<original_task>` or `<decisions>` (both required from M1). The gate is active only inside a pattern run (ADR-0008); `TaskCreated` does not carry the creator, so the gate cannot exempt anyone and applies to every task in the run.
- **Workflows:** interpolation is code; a workflow refuses to start without `args.original_task`.
- **Ad hoc Agent calls (M1):** inside a run, `PreToolUse(Agent)` exits 2 when the `prompt` lacks `<original_task>` or `<decisions>`. The check applies only to handoffs: a spawn whose `subagent_type` starts with `multi-agent-patterns:`, or one with a `name` (a teammate). Utility subagents such as `Explore` are exempt, because they do not carry the task.

> **Amendment (2026-12-07).** "Inside a pattern run" above means a run opened by a pattern skill (`build-verify`, `parallel-lanes`, `best-of-n-pattern`, `super-team`). The six workflow runs (`verify`, `review`, `lanes`, `best-of-n`, `best-of-n-select`, `council`) are ephemeral (ADR-0008), and `gate_handoff.py` exits 0 in them. There the blocks are guaranteed by the workflows themselves, which interpolate them from `args` in code and refuse to start without `original_task`. Outside any run the gate is off too, and the ADR-0011 confirmation gate only decides whether a pattern may start. It never checks handoffs.

## Guarantees
Each guarantee with the test that exercises it in the positive and in the negative (ADR-0010). Test files are in `plugin/hooks/tests/`. Hook tests run `gate_handoff.py` on synthetic payloads in the real format; workflow tests run each workflow under Node with a stubbed `agent()`.

| # | Guarantee | Positive | Negative |
|---|---|---|---|
| H1 | Inside a skill run, a task is created only with both blocks in its description | `test_handoff.py`, `TaskCreatedTest::test_both_blocks_accepted` | `::test_missing_blocks_rejected_inside_run`, `::test_original_task_without_decisions_rejected`, `::test_decisions_without_original_task_rejected` |
| H2 | Inside a skill run, a plugin agent (`multi-agent-patterns:*`) or a named teammate is spawned only with both blocks in its prompt | `AgentSpawnTest::test_teammate_spawn_with_blocks_accepted`, `::test_plugin_agent_with_both_blocks_accepted` | `::test_named_teammate_spawn_without_blocks_rejected`, `::test_plugin_agent_without_blocks_rejected`, `::test_decisions_without_original_task_rejected` |
| H3 | Utility subagents are exempt, also in a `super-team` run | `::test_utility_subagent_without_blocks_exempt`; `test_super_team.py::VerbatimS2Test::test_utility_subagents_stay_exempt` | H2 negatives: a plugin or named spawn is not exempt |
| H4 | The gate is scoped: off outside a run, in another session, in an expired run and in an ephemeral workflow run; fail-closed on unreadable state inside a run | `TaskCreatedTest::test_missing_blocks_allowed_without_run`, `::test_ephemeral_verify_run_does_not_gate_tasks`, `AgentSpawnTest::test_spawn_inside_an_ephemeral_run_is_not_gated`; `test_run_state.py::GuardTest::test_other_session_is_not_gated_by_this_run`, `::test_expired_run_fails_open`; `test_project_root.py::ProjectRootTest::test_forged_run_in_a_worktree_does_not_gate_ordinary_work` | `GuardTest::test_corrupt_state_inside_run_fails_closed`, `::test_unparseable_payload_fails_open_without_runs_and_closed_with_one` |
| H5 | Every workflow refuses to start without `args.original_task` | Each workflow's prompt test in H6 | `test_verify_workflow.py::test_missing_original_task_refuses_to_run`; `test_review_workflow.py::test_missing_original_task_refuses_to_run`; `test_lanes_workflow.py::LanesWorkflowTest::test_refusals`; `test_best_of_n_workflow.py::GenerateWorkflowTest::test_refusals`, `SelectWorkflowTest::test_refusals`; `test_council_workflow.py::ProposeTest::test_bad_args_are_refused_before_any_agent_runs`. At launch, the hooks also refuse a missing task for Best of N and the council: `test_best_of_n.py::BestOfNTest::test_launch_refusals`, `test_council.py::LaunchTest::test_bad_args_are_refused_and_open_no_run` |
| H6 | The workflows put `original_task` and `decisions` from `args` into the agent prompts, in code | `test_verify_workflow.py::test_one_plugin_verifier_labelled_verifier_with_the_task_and_decisions_verbatim`; `test_review_workflow.py::test_every_prompt_carries_the_task_and_no_label_is_verifier`; `test_lanes_workflow.py::LanesWorkflowTest::test_one_agent_per_lane_in_the_hook_worktree_with_verbatim_task_and_scope`; `test_best_of_n_workflow.py::GenerateWorkflowTest::test_same_prompt_per_candidate_in_the_hook_worktree_with_the_given_models`; `test_council_workflow.py::ProposeTest::test_default_seats_propose_with_their_model_effort_and_own_stance_only`, `SynthesizeTest::test_the_synthesizer_gets_the_winner_the_scores_and_the_dissent` | H5: no task, no prompt. Without `decisions`, the block says "(none recorded)": `test_verify_workflow.py::test_without_decisions_the_block_says_none_recorded` |
| H7 | `original_task` stays frozen from Best of N generate to select | `test_best_of_n.py::BestOfNTest::test_select_needs_a_pending_record_and_the_exact_args` (the exact args pass) | Same test (a changed `original_task` is refused) |
| H8 | In a `super-team` run, after a decided council, the decision must appear verbatim inside `<decisions>` of every handoff and every `lanes`, `verify` and `review` launch (ADR-0007, S2) | `test_super_team.py::VerbatimS2Test::test_the_body_verbatim_passes_with_only_trailing_whitespace_or_surrounding_lines_different`, `::test_before_a_decision_any_decisions_pass` | `::test_anything_else_is_refused`, `::test_lanes_args_are_checked_too`, `::test_the_body_outside_the_decisions_element_does_not_count` |
| H9 | The council hook hands back the exact `<decisions>` block to copy | `test_council.py::NotificationTest::test_the_exact_decisions_block_is_handed_back`, `::test_without_earlier_decisions_the_block_holds_only_the_council_decision` | H8 negatives: any other text is refused at the next handoff |

End to end: no `claude plugin eval` case reaches `gate_handoff.py`. The workflow side (H5, H6) runs in every mechanics case.

**Not guaranteed.**
- **Fidelity.** The gate checks presence with a plain substring match. An empty `<original_task></original_task>`, an unclosed tag or a paraphrase inside the block all pass (see *Consequences*). Only H8 checks content, and only the council's decision.
- **That the lead's `args.original_task` is the user's request.** The workflows copy what the lead passes, verbatim. Nothing compares it with the user's prompt.
- **That the decisions are complete.** Nothing can check which decisions the lead left out.
- **`<decisions>` in workflows.** `args.decisions` is optional; without it the block says "(none recorded)". Both blocks are required only for tasks and spawns in a skill run.
- **Handoffs inside ephemeral runs and outside runs.** An ad hoc `Agent` spawn there is not gated (H4).

## Mechanics (ADR-0010, condition 1)
Pattern 6 has no `mechanics` eval case. The hook unit tests above cover its mechanics, for these reasons:
- **No eval can reach the gate.** `gate_handoff.py` acts only on `TaskCreated` and on `PreToolUse(Agent)` inside a skill run. Under `claude -p` teammates are not spawned, so there are no team tasks (see *Validation*). The mechanics cases launch workflows, whose runs are ephemeral and exempt (H4). A case could only reach the gate by asking the lead for an ad hoc `Agent` spawn inside a skill run, which tests the lead's compliance with a prompt more than the hook.
- **The hook tests run the real gate.** `test_handoff.py`, `test_super_team.py::VerbatimS2Test` and `test_run_state.py::GuardTest` run the real hook script as a subprocess, on payloads in the format recorded in teams-lab. That is what an eval would exercise.
- **The workflow side already runs end to end.** Every mechanics case exercises H5 and H6 in the positive, because a workflow that lacked `original_task` would throw and no `result-arrived` grader would pass:
  - `result-arrived` in `review-mechanics`, `lanes-mechanics` and `verify-mechanics`;
  - `select-result-arrived` in `best-of-n-mechanics` (H7: the select args matched the frozen `original_task`);
  - `decisions-block-echoed` in `council-mechanics` (H9);
  - `review-arrived` in `super-team-mechanics` (H8: the review launch passed the S2 check on `args.decisions`).

**Revisit when** any of these holds:
- `claude -p` or the Agent SDK spawn real teammates, so `TaskCreated` fires in an eval;
- the eval harness exposes hook decisions (exit codes or block messages) in its trace, so a negative can be graded;
- a mechanics case needs an ad hoc `Agent` handoff inside a skill run for another reason.

## MAST failure modes addressed
- FM-1.1 Disobey task specification: the original wording reaches every agent.
- FM-1.4 Loss of conversation history: decisions travel with the task instead of living only in the lead's context.
- FM-2.4 Information withholding: the lead must write down the decisions it took.

## Evidence
teams-lab T1 (`docs/research/teams-lab-results.md`): `TaskCreated` rejected the task created without `<original_task>`; the retry with the block succeeded.

## Validation
- In `-p` mode (and the Agent SDK) teammates are not spawned; a named subagent runs as a plain subagent. `claude plugin eval` therefore covers the workflow interpolation and the fallback, not the `TaskCreated` gate.
- The `TaskCreated` gate is covered by hook unit tests with synthetic payloads in the real format (no LLM), and by an interactive tmux harness or dogfooding in v1.1 (ADR-0009).

## Consequences
- Cost: small; longer prompts per handoff.
- Known gap: the gate checks presence, not fidelity. A paraphrase inside `<original_task>` passes. Workflows avoid this because the text comes from `args`.
- Without `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS`: only the workflow form exists, which is enforced by code.
