# ADR-0011: Recommend patterns from a session rule, launch them only on the user's word

In M1–M3 the model launched 0 plugin workflows when the prompt did not name the pattern (ADR-0010, condition 4). The Pattern 4 council of 2026-12-02 (pattern run `69c9232e-7e44-4fa8-bb3f-38cc56a68c4f-2`, `docs/research/m4-trigger-sota.md`, *Council decision*) chose **option C plus a recommender skill**:
- **Session rule.** `on_session_start.py` injects a ~300-character routing rule on `startup`, `clear` and `compact`.
- **Recommender skill.** The skill `multi-agent-patterns` only recommends, defaults to a single agent, and prints one line, `PATTERN: <name> | why: … | cost: …`, followed by the exact phrase that confirms the launch.
- **Confirmation gate.** `on_run_entry.py` refuses a plugin pattern launch unless the user's latest prompt names that pattern.

Option B (a tuned description) is added only if C fails the trigger gate.

## Decision details
- **What "names the pattern" means** (`plugin/hooks/lib/trigger.py`). The pattern's name in English or Spanish, or its command `multi-agent-patterns:<x>`. The match ignores case and accents and treats hyphens, spaces and `+` alike. `council` and `lanes` are pattern names, and `consejo de modelos` names the council. A bare verb or word is not a name: `review`, `verify` and `consejo` ("dame un consejo") never confirm.
- **Where the latest prompt lives.** `on_verdict.py` (UserPromptSubmit) records the names it matched, never the prompt text, as `prompt_named` in the session's own `.team/runs/<session_id>.json`. Outside a run that file is an `idle` record: not live, never archived to history, and replaced by the next `start`. A `<task-notification>` never overwrites it. A project where no prompt names a pattern never gets a `.team/` directory.
- **What the gate covers.** `PreToolUse` on `Workflow` or `Skill` for every plugin pattern: the six workflows and the four pattern skills (`build-verify`, `parallel-lanes`, `best-of-n-pattern`, `super-team`). Without the skills, the model could open a run through a skill and launch inside it unconfirmed.
- **Exceptions.**
  - (A) Inside an active pattern run nothing is gated, so super-team can go from council to lanes to verify, and `best-of-n-select` can follow generate.
  - (B) Workflows that do not belong to the plugin are never gated.
  - A typed plugin command (`UserPromptExpansion`) is the user's word and is never gated.
- **What opens no run.** The recommender skill and the `fleet` skill.
- **Where the user sees the recommendation.** In the skill's answer, not only in a `systemMessage`, which Desktop and VS Code do not render (#78266).
- **Control files outside a run.** `gate_control_files.py` protects `.team/` in every session, because a self-written `prompt_named` would be a self-confirmation (CLAUDE.md rule 2): Write, Edit and Bash into `.team/` are refused outside a run too (G8). Bash can still bypass the textual check (ADR-0008 §2.6). The real protection is the sandbox `denyWrite` on `.team`.

## Guarantees
| # | Guarantee | Positive | Negative |
|---|---|---|---|
| G1 | The recommender never launches a pattern | Invoking `multi-agent-patterns:multi-agent-patterns` opens no run and passes the gate (`test_trigger_gate.RecommenderTest`) | A pattern `Workflow` right after the recommender, without the user's word, is refused (`test_trigger_gate.RecommenderTest`) |
| G2 | A plugin pattern launch without the user's confirmation is refused outside an active run | Confirmed launch passes; inside an active run (A) and a non-plugin workflow (B) pass (`test_trigger_gate.GateTest`) | Unconfirmed `Workflow` and pattern `Skill` are refused before any side effect: no run (`test_trigger_gate.GateTest`), no worktree (`test_trigger_gate.LanesGateTest`) |
| G3 | The session rule is injected on `startup`, `clear` and `compact` (since 2026-12-12, unless the user turns the `routing_hint` option off: `test_options.RoutingHintTest`) | Each of the three sources emits the rule (`test_session.SessionRuleTest`) | `resume` and `fork` do not; the fork warning is unchanged (`test_session.SessionRuleTest`, `test_session`) |
| G4 | Only the user's own prompt confirms | A prompt naming the pattern is recorded (`test_trigger.NotePromptTest`) | A `<task-notification>` naming it does not overwrite `prompt_named` (`test_trigger.NotePromptTest`) |
| G5 | A bare verb does not confirm | Every alias in EN/ES and every command maps to its pattern, `lanes` and `consejo de modelos` included (`test_trigger.NamedPatternsTest`) | `review`, `revisa`, `verify`, `verifica`, `consejo` alone map to nothing (`test_trigger.NamedPatternsTest`) |
| G6 | The phrase the skill hands the user confirms exactly that pattern | Every `To run it, reply:` phrase in the SKILL.md maps to its pattern (`test_trigger_gate.SkillPhraseTest`) | No phrase maps to a second pattern (`test_trigger_gate.SkillPhraseTest`) |
| G7 | The trigger eval counts the model's Skill call, never the hook | A stream whose first tool call is the recommender scores as fired (`scripts/tests/test_trigger_eval.py`, `ParseStreamTest`) | A stream with only hook output and no Skill call scores as not fired (`scripts/tests/test_trigger_eval.py`, `ParseStreamTest`) |
| G8 | The agent cannot write `.team/` outside a run either | The plugin's hooks still write the session record (`test_control_files.EditWriteTest.test_hooks_still_write_the_record`) | Write, Edit and Bash into `.team/` outside a run are refused (`test_control_files.EditWriteTest`) |

**Status on 2026-12-03:** all eight guarantees are tested in positive and in negative.
- ✓ **G3**: `test_session.SessionRuleTest`, new in M4 PR 1.
- ✓ **G6**: `test_trigger_gate.SkillPhraseTest`, new in M4 PR 1.
- ✓ **G7**: `scripts/tests/test_trigger_eval.py` `ParseStreamTest`, new in M4 PR 1 and run in CI.
- G1, G2, G4, G5 and G8 were already tested before this PR.

## Considered Options
From the council (`docs/research/m4-trigger-sota.md` §5):
- **A. Description only.** In the TDS study, a tuned description moved indirect prompts only from 15% to 20%.
- **B. Per-prompt heuristic suggester.** Kept as the one hardening round if C fails.
- **D. Forced-eval on every prompt.** Rejected for its token and attention cost on every prompt.
- **E. LLM classifier in the hook.** Rejected: it adds a model call to a control path, plus latency and cost on every prompt.

## Consequences
- Ephemeral runs open a window. Once a confirmed `verify` opens an ephemeral run, another pattern launched before that run ends passes through exception A.
- The trigger is measured as decided (`docs/research/m4-trigger-eval.md`):
  - 30 prompts (6 direct, 10 indirect, 10 near-miss, 4 unrelated), 3 runs, Sonnet 5.5 and Opus 5.5.
  - Held-out prompts are frozen before calibration, and the first tool call is scored in code.
  - Gate: each indirect prompt ≥0.5, near-miss false recommendations ≤10%.
  - Comparison: skill alone against skill + C, then B, then the Ceiling exit (ADR-0010).
- Measured on 2026-12-03 (`docs/research/m4-trigger-eval.md`, *Results*), with the calibration frozen at `b7f3f8c`, on the held-out half:
  - `skill+rule` passes the gate on both models: indirect 15/15 on Sonnet and on Opus, near-miss false recommendations 0.
  - `skill-only` never fires (indirect 0/15). So C is needed, and B was not used.
- The session rule delays direct launches of parallel lanes. With the rule, D6 loaded `parallel-lanes` in 0/3 runs on Sonnet and 1/3 on Opus, against 3/3 without it, and D1 behaved the same way on dev. The follow-up is `docs/milestones/m4-direct-launch-regression.md`.
