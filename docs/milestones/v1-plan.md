# v1 plan (from 2026-12-07)

Supersedes the scope notes in `v1-next.md` (which stays as the record of what was found). Written after a full review of SCOPE.md, ADR-0009/0010/0011, `v1-next.md` and `docs/research/v1-quality-plan.md`.

## Decisions (Fernando, 2026-12-07)
- **Scope: v1 = A + C.** Quality (ADR-0010 condition 3) and publication. Governance (REGISTRY, CHANGELOG, FEEDBACK, fleet skill, usage metrics) and dogfooding the 7 patterns in arxiv-digest move to **v1.1**. This amends ADR-0010 (*"v1 as a whole also keeps the rest of SCOPE.md §1"*) and SCOPE.md §1/§8; the amendment is the first commit of phase 0.
- **P3, P4, P5:** their *Ceiling exit* stands for the W/OUT side, but the secondary axes were measured while WITH never launched the pattern (0/2, 0/2, 0/3). Re-measure **WITH only**, with the pattern launched by its slash command.
- **Publication:** own GitHub marketplace first, Anthropic's directory later.
- **Time:** no fixed date. The Console API credit is monthly (USD 100 per Max 5x billing cycle, no rollover), so spend is paced per cycle, not raced.

## Process rules (lessons from v1-gaps and v1-next)
1. **Every grader must be able to fail.** Before freezing, each grader gets one negative check (a trace or file that should fail it). verify- and review-mechanics both shipped graders that accepted any verdict.
2. **A condition closes only on `runs: 3`.**
3. **Validate the checker before reading evidence.** A grep that matched source code was read as a coerced verdict.
4. **Search the repo before changing config or design.** ADR-0008 already warned about `excludedCommands`.
5. **Read the source, not the summary.** The v1-gaps handoff misstated the scope.
6. **Decision rules are written before the run and applied as written.** If a rule turns out wrong, change it before the next run, never reread a result.
7. **Edits under `plugin/` in manual mode; eval runs only through `scripts/eval.sh`; `&&` between dependent shell steps.**
8. **Never tune a frozen case or the plugin against a WITH arm.** A plugin fix found during quality work is diagnosed on a separate dev task, then the quality case is re-run on its frozen commit.
9. **Pre-registered rules are committed to the repo before the run; a rule kept only in a session plan does not count.**

## Phase 0: housekeeping (no eval spend)
1. Amend ADR-0010 (scope A + C; status `proposed` → `accepted`) and SCOPE.md §1/§8 (governance and dogfooding → v1.1).
2. ADR-0009: models are pinned by `scripts/eval.sh` (`--model`, `--judge-model`), not in `case.yaml`; slash-prompt rule for quality cases (the W/OUT arm reads the command as text, Q2 probe).
3. `v1-next.md`: fix stale lines (eval.sh "uncommitted on master"; the Q2 outcome is outcome 4 of the pre-registered rule in v1-next.md, slash not yet viable for P2).
4. Review of `3326a0a`: ADR-0001 *Not guaranteed* (Bash can delete `.team/escalations/` without the sandbox); test the `UserPromptExpansion` vs `UserPromptSubmit` order for a typed `/build-verify` after an escalation.

## Phase 1: P1 quality (Builder + Verifier)
Case `quality-p1-reply-ranges` from the quality plan, prompt starting with `/multi-agent-patterns:build-verify`. Q1 (tests in the sandbox) is settled in its first calibration run (stdlib `eval_tests/` as the quality plan recommends).
- Calibrate: `--runs 1` with the empty plugin, so both arms are baseline samples and the round is the empty-plugin check; at most one hardening round; freeze with hash.
- **Pre-registered:** if WITH does not launch `multi-agent-patterns:verify` in the measuring runs, P1's quality result is "pattern not followed", reported as such, and the cause is diagnosed on a dev task (rule 8). The full rule set is in `v1-next.md`, *P1 pre-registered rules*.
- Measure `runs: 3` after Fernando approves the cost.
- Estimate (lead Sonnet, judge Opus): grader probes ~USD 0.6–0.8; calibration ~USD 0.9–1.3 per round; up to the freeze ~USD 1.5–4.2; measurement ~USD 3.2–4.9 with a cap of 8; total ~USD 4.7–9.1.

## Phase 2: P2 quality (Parallel Lanes)
1. **Viability probe first** (closes the Q2 follow-up): the slash prompt on a P2-size task (two services, several rules), WITH only, `--runs 1`, ~USD 1–2. Pre-registered: lanes launched → continue; not launched → the skill's single-agent check (or its text) blocks P2; fix it on a dev task, then probe again. D6 (the session rule) stays a v1.1 discovery fix unless the probe shows it matters.
2. Then the `quality-p2-exclude-keywords` cycle as in phase 1. Estimate ~USD 4–5.

## Phase 3: P7 (Super Team Loop)
1. Close the mechanics caveat: the `super-team-mechanics` prompt asks for `run_ctl status` at the end and the graders read the verify and review records (rule 1 applies). ~USD 2.
2. Quality case `quality-p7-digest-frequency` (the prompt already names the skill). Ask before measuring: P7 runs cost ~USD 3–5 each, so the measurement needs `--max-cost-usd` above 5 (a CAP_MAX change in `eval.sh`, by Fernando) or `--runs 2` first. Estimate ~USD 10–14.

## Phase 4: P3, P4, P5 secondary axes
WITH only (`--ablation none`), `runs: 3`, each existing quality case with its prompt prefixed by the pattern's slash command. That is a prompt change, so each becomes a new frozen variant (new hash in ADR-0009); the W/OUT ceiling results stay as they are. Report false positives, consistency and USD per result with the pattern actually running. Estimate ~USD 5–8 in total.

## Phase 5: publication (C)
1. `LICENSE` (Fernando picks the license), `plugin.json`: `homepage`, `repository`, `displayName`; version decision (bump per release, or omit and use the commit SHA).
2. `.claude-plugin/marketplace.json` at the repo root, one entry with `source: "./plugin"` and the same `name` as `plugin.json`; `claude plugin validate .` and `--strict ./plugin`.
3. Install from the local marketplace in a clean session and run one pattern end to end.
4. README rewrite: per pattern, what it guarantees, its measured result (gain, Ceiling exit or Δ ≤ 0, with cost), the agent-teams requirement and fallback, install commands.
5. Make the repository public (Fernando), tag the release (`claude plugin tag --push`).
6. Later: Anthropic's directory, after the pre-submission checklist and the component-support table (hooks and agent teams are Claude Code only).

## v1.1 (after publishing)
Governance (REGISTRY, CHANGELOG, FEEDBACK, fleet skill), usage metrics, dogfooding the 7 patterns in arxiv-digest, D6 fix, issue #15 measurement, fixture regeneration docs, CI eval with workload identity federation (GitHub Actions).

## Budget
Phases 1–4: about USD 25–40, within one or two monthly credit cycles. Each measuring run waits for Fernando's approval of its cost.
