# Next after v1-gaps (seed for the next kickoff)

Written 2026-12-07, after PR #16 merged (`0e969f7`). Not started. Each item says where it came from.

## Evidence gaps found after the merge

- **Conditions closed on one run.** The eval docs say one run of a non-deterministic agent tells little and a change should be confirmed at the default three runs; ADR-0009 already sets `runs: 3` for cases. Yet four mechanics cases are `runs: 1`: `verify-mechanics`, `super-team-mechanics`, `lanes-mechanics`, `review-mechanics`. ADR-0010 marks condition 1 met for P1 on one run of `verify-mechanics`.
  - Proposal: a condition of ADR-0010 is closed only on `runs: 3`. Re-run `verify-mechanics` at `--runs 3` on its frozen commit (about USD 0.75), then the other three as they are touched.
  - **Done (2026-12-07):** the four cases are `runs: 3` (`c26bae9`) and each passed 3/3 (ADR-0010, *Status on 2026-12-07*). The rule is v1-plan process rule 2.
- **Models are not pinned.** ADR-0009 says model and effort are pinned in `execution`, but no `case.yaml` sets a model. Scores move when the harness default moves.
  - Proposal: pin `--model` and `--judge-model` on every run (enforced by `scripts/eval.sh`), or pin them in each case's `execution`, and amend ADR-0009 to say which.
  - **Done (2026-12-07):** `scripts/eval.sh` requires both flags (`d82d742`); ADR-0009 amendment under *Cases*.
- **P7 verdicts are self-reported.** ADR-0010 closes P7 condition 1 with a caveat: the PASS and APPROVE come from the lead's reply, not from the run record. This can be closed without a plugin change: super-team is not ephemeral, so the lead has `run_ctl status`. The `super-team-mechanics` prompt asks for it at the end, and the graders read the verify and review records in the trace, as `verify-mechanics` does. The caveat stays until then.

## Automation (levels agreed on 2026-12-07)

- **`scripts/eval.sh`** (committed: `d82d742`, `0dd0e1a`, `b838aee`): the only path for Claude Code to run evals. Requires `--max-cost-usd` ≤ USD 5, `--model` and `--judge-model`; checks a branch budget in `.eval-budget` (cap ×2, because `--max-cost-usd` is checked only before each run starts); charges `costUsd` from the new `aggregate-result.json`; logs to `.eval-budget.log`. USD is the list-price estimate, not Max 5x plan usage.
- **Settings change, for Fernando to apply** (settings are edit-protected):
  - allow `Bash(scripts/eval.sh *)`;
  - keep deny `Bash(claude plugin eval*)`;
  - deny `Edit(scripts/eval.sh)` and `Edit(.eval-budget*)` (Edit rules cover all file-editing tools).
- **`scripts/eval.sh` requires a clean repo and a target inside `plugin/evals/`** (`b838aee`): no uncommitted or untracked files anywhere, not only under `plugin/`. The script runs outside the sandbox (`excludedCommands`), and ADR-0008's spike showed that an excluded command can reopen every path, so whatever runs unsandboxed is committed first, under `plugin/evals/`.
- **Working rule: edits under `plugin/` are made in manual mode.** In auto mode the classifier gives no verdict for Edit under `plugin/` and the edit fails (2026-12-07, every attempt); in manual mode the same Edit works under the `Edit(plugin/**)` permission.
- **Dogfooding as a detector, not a judge.** Run the plugin's own review (P5) on each branch before the PR. Same-family judges can favour their own output, so it does not replace Fernando's gates: budget, freeze, merge. Prefer deterministic graders; when a judge is needed, use a different `--judge-model`.

## Open from v1-gaps

- **Q2 + D6.** Quality prompts must name the pattern (ADR-0011 gate), which amends ADR-0009. Naming lanes in P2 hits the D6 regression (0/3 Sonnet). Check first whether invoking the skill as a slash command avoids both the gate and D6; if not, fixing D6 is a prerequisite for measuring P2. **Answered** by the probe below: outcome 4.
  - **Pre-registered rule (2026-12-07, written before the run).** It was kept in the session plan and not committed before the run (hence v1-plan process rule 9). The outcomes:
    1. WITH launches lanes with no gate refusal, and W/OUT does the task → slash is viable for P2.
    2. W/OUT errors or does nothing → slash cannot measure Δ; the pattern is named in prose, and D6 stays a prerequisite.
    3. WITH does not expand the command under `-p` (no run opened) → same as 2, and it is recorded as a harness fact in ADR-0009.
    4. WITH expands the command and opens the run, but does not launch `multi-agent-patterns:lanes` → not D6: the skill is not followed; slash is not viable for P2 until the cause is known.

    Observed: outcome 4.
  - **Probe result (2026-12-07, `q2-slash-lanes`, ADR-0009 *Evidence*):** under `claude -p` the typed command expands and opens the run with no gate refusal, and the no-plugin arm treats the unknown command as text, so Δ stays measurable. But WITH did not launch `multi-agent-patterns:lanes`: it did the work alone. Under the agreed decision rule, slash is **not viable for P2** until the reason is known. D6 is not the reason, because the skill was loaded.
  - **Separate follow-up: the skill was not followed into lanes.** The skill's own "Default to a single agent" check rejected lanes for two one-line functions. To find out: does the same slash prompt launch lanes on a task of P2 size (two services, several rules each)? If not, the check (or the skill text) is what blocks P2, not the trigger.
- **Quality budget.** About USD 29–49 for P1, P2 and P7. Start with P1 W/OUT calibration at `--runs 1`.
- **Review of `b992b91`:**
  - ADR-0001 "Not guaranteed" should say that without the sandbox, Bash can delete `.team/escalations/` (same limit as the run records).
  - A `/build-verify` typed by the user right after an escalation: check whether `UserPromptExpansion` fires before the `UserPromptSubmit` that clears the flag; if so, the user's own command is refused. Add a test either way.

## Not blocking v1 (SCOPE B, C, D)

Governance (REGISTRY, CHANGELOG, FEEDBACK, fleet skill), usage metrics, dogfooding in arxiv-digest; LICENSE, icon, README, marketplace; fixture regeneration docs, `/bug` for the auto-mode block, the thin M3 review, `excludedCommands`. Scope decision ~~still open: v1 = A + C (+ D6) or A + B + C~~ taken on 2026-12-07: v1 = A + C, governance and dogfooding in v1.1, D6 a v1.1 fix unless the P2 probe shows it matters (`v1-plan.md`, ADR-0010 amendment).
