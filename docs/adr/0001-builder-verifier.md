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

**M1 spike (blocking the choice):** workflows run in the background, so `PostToolUse(Workflow)` may fire at launch with no verdict in it. Determine which event and payload carry the workflow's final result. If no hook can see it, carrier 2 becomes the default.

The loop has `max_rounds` (default 3). After that, it stops and escalates to the human with the last findings.

## Enforcement
- **Hash captured before verifying.** `PreToolUse` on the Workflow/Agent call that launches the verifier computes the diff hash (tracked diff vs `HEAD` + untracked files, as in `prototypes/teams-lab/hooks/diff_hash.py`) and stores `pending_verify: {diff_sha}` in the run state (ADR-0008).
- **Verdict persisted by a hook, never by the verifier** (CLAUDE.md rule 2). The hook that receives the verdict recomputes the hash. If it differs from `pending_verify.diff_sha`, the code changed during verification and the verdict is discarded.
- **Completion gate.** `TaskCompleted` on an `[IMPL]` task exits 2 unless the stored verdict is PASS **and** its hash equals the current hash. Any later edit invalidates the PASS (`Stale verdict`).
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

## Validation
- In `-p` mode (and the Agent SDK) teammates are not spawned; a named subagent runs as a plain subagent. `claude plugin eval` runs in `-p`, so it covers only the workflow carrier (and the fallback without teams).
- The teammate carrier is covered by hook unit tests with synthetic payloads (no LLM) and by an interactive tmux harness or dogfooding in M4 (ADR-0009).

## Consequences
- Cost: one extra fresh agent per round, plus re-verification after any edit. Token use explains ~80% of variance in multi-agent performance (SCOPE.md §3.5), so `max_rounds` stays small.
- Known gap: a Bash write could still alter files between hash capture and verdict; the recompute catches it but costs a round.
- Without `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS`: the workflow carrier is the only one, which is why it is preferred.
- Pending from SCOPE.md §4: idle cost of live teammates and `/resume` behavior (see ADR-0008 §3b).
