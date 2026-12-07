# Next after v1-gaps (seed for the next kickoff)

Written 2026-12-07, after PR #16 merged (`0e969f7`). Not started. Each item says where it came from.

## Evidence gaps found after the merge

- **Conditions closed on one run.** The eval docs say one run of a non-deterministic agent tells little and a change should be confirmed at the default three runs; ADR-0009 already sets `runs: 3` for cases. Yet four mechanics cases are `runs: 1`: `verify-mechanics`, `super-team-mechanics`, `lanes-mechanics`, `review-mechanics`. ADR-0010 marks condition 1 met for P1 on one run of `verify-mechanics`.
  - Proposal: a condition of ADR-0010 is closed only on `runs: 3`. Re-run `verify-mechanics` at `--runs 3` on its frozen commit (about USD 0.75), then the other three as they are touched.
- **Models are not pinned.** ADR-0009 says model and effort are pinned in `execution`, but no `case.yaml` sets a model. Scores move when the harness default moves.
  - Proposal: pin `--model` and `--judge-model` on every run (enforced by `scripts/eval.sh`), or pin them in each case's `execution`, and amend ADR-0009 to say which.

## Automation (levels agreed on 2026-12-07)

- **`scripts/eval.sh`** (uncommitted on master): the only path for Claude Code to run evals. Requires `--max-cost-usd` ≤ USD 5, `--model` and `--judge-model`; checks a branch budget in `.eval-budget` (cap ×2, because `--max-cost-usd` is checked only before each run starts); charges `costUsd` from the new `aggregate-result.json`; logs to `.eval-budget.log`. USD is the list-price estimate, not Max 5x plan usage.
- **Settings change, for Fernando to apply** (settings are edit-protected):
  - allow `Bash(scripts/eval.sh *)`;
  - keep deny `Bash(claude plugin eval*)`;
  - deny `Edit(scripts/eval.sh)` and `Edit(.eval-budget*)` (Edit rules cover all file-editing tools).
- **Dogfooding as a detector, not a judge.** Run the plugin's own review (P5) on each branch before the PR. Same-family judges can favour their own output, so it does not replace Fernando's gates: budget, freeze, merge. Prefer deterministic graders; when a judge is needed, use a different `--judge-model`.

## Open from v1-gaps

- **Q2 + D6.** Quality prompts must name the pattern (ADR-0011 gate), which amends ADR-0009. Naming lanes in P2 hits the D6 regression (0/3 Sonnet). Check first whether invoking the skill as a slash command avoids both the gate and D6; if not, fixing D6 is a prerequisite for measuring P2.
- **Quality budget.** About USD 29–49 for P1, P2 and P7. Start with P1 W/OUT calibration at `--runs 1`.
- **Review of `b992b91`:**
  - ADR-0001 "Not guaranteed" should say that without the sandbox, Bash can delete `.team/escalations/` (same limit as the run records).
  - A `/build-verify` typed by the user right after an escalation: check whether `UserPromptExpansion` fires before the `UserPromptSubmit` that clears the flag; if so, the user's own command is refused. Add a test either way.

## Not blocking v1 (SCOPE B, C, D)

Governance (REGISTRY, CHANGELOG, FEEDBACK, fleet skill), usage metrics, dogfooding in arxiv-digest; LICENSE, icon, README, marketplace; fixture regeneration docs, `/bug` for the auto-mode block, the thin M3 review, `excludedCommands`. Scope decision still open: v1 = A + C (+ D6) or A + B + C.
