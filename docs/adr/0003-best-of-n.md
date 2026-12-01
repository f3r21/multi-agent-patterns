# ADR-0003: Best of N with isolated worktrees and a discriminating evaluator

- **Status:** proposed
- **Date:** 2026-12-01
- **Pattern:** #3 Best of N + Evals

## Context
Sampling several independent attempts and keeping the best one is effective when a reliable judge exists. The judge is the hard part: if every candidate passes the visible tests, selection is a coin flip. Token use explains ~80% of variance in multi-agent performance (SCOPE.md §3.5), so N attempts must buy a real choice, not N copies of the same score.

## Decision
A **dynamic workflow** that launches N subagents (default N=3) with `isolation: worktree`, each implementing the task independently from the same base. A deterministic evaluator scores each worktree on the visible tests **plus hidden and stress cases** the candidates never saw. Selection happens in workflow code; the winner is merged, the rest are discarded.

Note: `isolation: worktree` starts from the default branch, not the parent's `HEAD` (SCOPE.md §5). The workflow passes the base commit explicitly and each candidate checks it out first.

## Enforcement
- Selection is code (highest hidden-case score; tie → fewest changed lines → lowest index), not an agent's opinion.
- Candidates are anonymized to the evaluator: it sees worktree ids, not prompts or authorship.
- A hook (or the workflow's last step) removes every candidate worktree after the winner is chosen (CLAUDE.md rule 7). `.claude/worktrees/` stays gitignored.
- If all candidates tie on hidden cases too, the workflow reports a tie instead of inventing a winner.

## MAST failure modes addressed
- FM-3.2 No or incomplete verification: hidden and stress cases go beyond the visible tests.
- FM-3.3 Incorrect verification: a non-discriminating evaluator is detected (all-tie report) instead of trusted.
- FM-1.1 Disobey task specification: all candidates receive the verbatim task (ADR-0006).

## Evidence
teams-lab T5 (`docs/research/teams-lab-results.md`): a teammate can launch worktree subagents. It produced 3 different implementations, all 5/5 on visible tests, so the tests did not discriminate. 3 orphan worktrees had to be deleted by hand.

## Consequences
- Cost: N full implementations plus evaluation; roughly N× a single attempt.
- The quality of the pattern is bounded by the hidden cases; each use must provide or generate them (CLAUDE.md rule 9).
- Does not depend on agent teams; works unchanged when `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS` is off, and is fully covered by `claude plugin eval` (ADR-0009).
- Merge-back of the winner must respect any active lane ownership (ADR-0002) when composed in Pattern 7.
