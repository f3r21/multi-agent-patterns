# Follow-up: the session rule delays direct launches of parallel lanes

Found by the M4 trigger eval, `docs/research/m4-trigger-eval.md`, *Finding*. It is not fixed in M4 PR 1: the skill, the rule and the thresholds were frozen at `b7f3f8c` for the held-out measurement.

## Problem
When the user names a pattern, the model should load that pattern's skill directly. With the session rule on, it sometimes explores the repo first. Every miss had `Bash` as its first call.

| Prompt | Split | With the rule, Sonnet | With the rule, Opus | Without the rule |
|---|---|---|---|---|
| D6 "Hazlo con carriles paralelos…" | held-out | 0/3 | 1/3 | 3/3 on both models |
| D1 "Use parallel lanes…" | dev | 2/3 | 2/3 | 3/3 on both models |

- The other direct prompts (verify, review, best-of-n, council) passed 3/3 in both arms.
- Likely cause: the rule says what to do before multi-file work, but not what to do when the user has already named a pattern. The lanes prompts are the most multi-file of all.

## Proposed change
Add to `RULE` in `plugin/hooks/on_session_start.py` that if the user names a pattern, the model loads that pattern's skill directly, without the recommender and without exploring first.
- The rule must stay at about 300 characters at most. It is 282 now, so the wording has to be tightened.

## Done when
1. `RULE` says it, and `test_session.SessionRuleTest` checks the length and the new clause.
2. **A new measurement is run.** Any change to the rule invalidates the frozen calibration (`CALIBRATION_SHA256` in `scripts/trigger_eval.py`).
   - The new figures do not replace the M4 results. The prompts stay frozen; only the skill, the rule and the thresholds may change.
   - The new rule must keep the M4 gate on held-out: each indirect prompt ≥ 0.5, near-miss false recommendations ≤ 10%.
   - It must also bring direct lanes back to the `skill-only` level: D1 and D6 at 3/3 on both models.
   - Run it under ADR-0010 (*calibrate → freeze → measure*). Recalibrate on dev, then freeze it as a new calibration with a new `CALIBRATION_SHA256` and a new entry in the Calibration log, then measure held-out.
3. ADR-0010 (*Status*, row 2) and ADR-0011 (*Consequences*) are updated with the new numbers.
