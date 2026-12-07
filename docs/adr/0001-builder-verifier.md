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
  - Untracked files are **not** ignored wholesale: a new source file from the builder must change the hash. Ignoring all of them is the `_capture_diff` bug of Antigravity v1.2.0.
  - Regression tests: `plugin/hooks/tests/test_diff_hash.py`.

m1-spike (`docs/research/m1-spike-results.md`, Q3): two runs of a one-agent workflow. A marker that exists only in the script's `return` appeared in the `<task-notification>` `UserPromptSubmit`. The marker was not in `SubagentStop`, which has no `last_assistant_message` for schema agents, or in `Notification`, which never fired `agent_completed`.

## Validation
- In `-p` mode (and the Agent SDK) teammates are not spawned; a named subagent runs as a plain subagent. `claude plugin eval` runs in `-p`, so it covers only the workflow carrier (and the fallback without teams).
- The teammate carrier is covered by hook unit tests with synthetic payloads (no LLM) and by an interactive tmux harness or dogfooding in M4 (ADR-0009).

## Consequences
- Cost: one extra fresh agent per round, plus re-verification after any edit. Token use explains ~80% of variance in multi-agent performance (SCOPE.md §3.5), so `max_rounds` stays small.
- Known gap: a Bash write could still alter files between hash capture and verdict; the recompute catches it but costs a round.
- Without `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS`: the workflow carrier is the only one, which is why it is preferred.
- Pending from SCOPE.md §4: idle cost of live teammates and `/resume` behavior (see ADR-0008 §3b).
