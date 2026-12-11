# M1 interactive test (2026-12-01, Claude Code v2.1.333)

First real run of the plugin (`claude --plugin-dir ./plugin`) on the textkit fixture. Flow: `build-verify` → `/verify` → edit → `TaskCompleted`. The maintainer ran it in their terminal; this file only summarizes the findings.

| Finding | Result | Action |
|---|---|---|
| Stale verdict | ✅ An edit after the PASS blocked `TaskCompleted` with `Stale verdict` | None |
| Verdict discarded because of `__pycache__` | ❌ False negative. The verifier ran the tests and Python wrote untracked `__pycache__/*.pyc` (the fixture had no `.gitignore`). `diff_hash` changed and the hook discarded the verdict with "the code changed during verification" | `hash_exclude` in `plugin/hooks/config.json`, applied to untracked files and to the `git diff` pathspec; regression tests in `test_diff_hash.py`; the textkit scaffold creates a `.gitignore` with `__pycache__/` (ADR-0001) |
| The lead edited with `sed -i` via Bash | ⚠️ Pattern 1 does not restrict how the builder edits, so the edit was not blocked. The diff hash did detect it | None in M1. Confirms that integrity depends on the hash, not on which tool made the change |
| `run_id` = `session_id` across back-to-back runs | ⚠️ A second run in the same session reused the `run_id` and overwrote the previous run's state (the verdict and the iterations are lost) | Pending in ADR-0008 (*Hardening for M2*) |

## Lessons
- Running the tests is part of verifying, so everything the tests generate has to stay out of the hash. Ignoring all untracked files does not work either: a new file from the builder has to count.
- A fixture without `.gitignore` is a real case, because user repos do not always have one. That is why the exclusion lives in the plugin and does not depend on `.gitignore`.
