# hooks/tests/

Layer (b) of the eval harness (ADR-0009): deterministic unit tests for the gate scripts, no LLM.
Run with `python3 -m unittest discover -s plugin/hooks/tests` (tests arrive in M1 with the gates).

`fixtures/payloads/` holds synthetic hook payloads in the real format captured in
`prototypes/teams-lab/logs/` (Claude Code v2.1.333): the lead has no `agent_type`, teammates carry their
name in `agent_type`, workflow subagents use `agent_type: workflow-subagent`, and all agents of one
session share `session_id`. Session `...0001` has an active run; `...0002` has none.
