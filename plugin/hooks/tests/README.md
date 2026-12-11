# hooks/tests/

Layer (b) of the eval harness (ADR-0009): deterministic unit tests for the gate scripts, no LLM.
Run with `python3 -m unittest discover -s plugin/hooks/tests`. Each test runs the hook scripts as subprocesses against a throwaway git repo (`helpers.py`).

`fixtures/payloads/` holds synthetic hook payloads in the real format captured in
`prototypes/teams-lab/logs/` (Claude Code v2.1.333): the lead has no `agent_type`, teammates carry their
name in `agent_type`, workflow subagents use `agent_type: workflow-subagent`, and all agents of one
session share `session_id`. Session `...0001` has an active run (seeded by each test), `...0002` has none, and `...0003` is a fork. Payloads for `UserPromptExpansion`, `Workflow` launch and `<task-notification>` follow the M1 spike (`docs/research/m1-spike-results.md`). The `*_review*` payloads are the same events for `/review` (`toolu_fixture_07`, `wfixture02`).

The `test_*_workflow.py` files and `test_workflow_schemas.py` run the workflow scripts under Node with stubbed `agent()`, `parallel()` and `pipeline()` (`helpers.run_node`, stub on stdin: Linux caps one argument at 128 KiB); they are skipped when `node` is missing. In `test_council_workflow.py` and `test_review_workflow.py` the stub `agent()` behaves like the real harness on a schema violation: it throws instead of returning an over-long value (`helpers.SCHEMA_STUB_JS`, run `wf_45c234f9-11e`).

Where the harness keeps the records of a real workflow run, when a test needs to match them:
- `<session>/workflows/<wf_run_id>.json`: the workflow record; read it when the `<result>` in the notification is cut.
- `~/.claude/projects/<project>/<session>/subagents/workflows/<wf_id>/journal.jsonl`: the journal, with each agent's result and its retries.

Known flake (not reproduced): in one restricted sandbox, two worktree-cleanup tests failed
(`test_best_of_n.py` `test_no_select_marks_the_run_incomplete_on_run_ctl_end_session_end_and_relaunch`,
`test_lanes.py` `test_unreported_launch_is_cleaned_by_the_next_launch_run_ctl_end_and_session_end`). Both
pass on macOS with git 2.56, in the working repo and in a fresh clone with an isolated `HOME` and no
global git config. The cause was not found; CI (Ubuntu) is the reference.
