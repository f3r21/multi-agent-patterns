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
- A finding without a verifier confirmation is dropped in code.
- Reviewers are read-only (no Edit/Write).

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
- Cost: one finder per dimension plus one verifier per finding; cap findings per dimension to bound it.
- Debate mode costs lead context and requires agent teams; without `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS` only the workflow mode exists.
- Workflow mode is fully covered by `claude plugin eval` (ADR-0009).
- Teammate hygiene in debate mode: shut down reviewers when done, one final message each (CLAUDE.md rule 6).
