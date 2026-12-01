# ADR-0004: Blind Council as a workflow

- **Status:** proposed
- **Date:** 2026-12-01
- **Pattern:** #4 Council of Models

## Context
A council collects independent proposals for a design decision and picks one by vote. LLM judges prefer their own output when they can recognize it; under blind evaluation that self-preference disappears (SCOPE.md §3.7). Blindness therefore has to be guaranteed, not requested. Per SCOPE.md §2 the council is Claude-only: diversity comes from mixing models (opus / sonnet / fable), `effort`, and each seat's stance.

## Decision
A **dynamic workflow** in three phases:
1. **Propose:** each seat returns a proposal under one common `schema` (same fields, length cap), so style differences do not leak identity.
2. **Vote blind:** proposals get neutral labels (A, B, C…) in an order shuffled with a seed passed via `args` (`Math.random()` and `Date.now()` are unavailable in workflows; SCOPE.md §5). Each seat ranks all proposals.
3. **Synthesize:** a synthesizer receives the tally and the winning proposal.

Default is the light mode of 3 calls per phase (SCOPE.md §2, moderate token budget).

## Enforcement
- Anonymization, shuffling and the tally are workflow code; no agent relays or paraphrases proposals (the failure seen in T4).
- **Self-votes are excluded from the tally** in code: the workflow knows the label → seat mapping and drops each seat's vote for its own proposal (CLAUDE.md rule 8).
- The common output schema strips free-form preambles and signatures.

## MAST failure modes addressed
- FM-2.5 Ignored other agent's input: every seat must rank every proposal.
- FM-3.3 Incorrect verification: self-preference bias is removed by blindness and self-vote exclusion.
- FM-2.2 Fail to ask for clarification: the synthesizer reports dissent and open questions instead of hiding them.

## Evidence
teams-lab T4 (`docs/research/teams-lab-results.md`): in the team version, blindness depended on the lead and was weak — it relabeled proposals but kept recognizable details. Only c-fable ranked itself first; proposal B won with or without self-votes. Conclusion: move the council to a workflow.

## Consequences
- Cost: ~3 calls per phase in light mode; more seats raise cost linearly.
- Residual leak: a seat may still recognize its own idea by content. Self-vote exclusion neutralizes that for the tally.
- Does not depend on agent teams; fully covered by `claude plugin eval` (ADR-0009).
