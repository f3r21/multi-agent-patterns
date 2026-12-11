# teams-lab results (2026-12-01, Claude Code v2.1.333, Opus 5.5 lead)

| Test | Did it work? | Notes |
|---|---|---|
| T1 Lanes + Verbatim | ✅ | `TaskCreated` rejected the task without `<original_task>`. Each lane edited only its own file. The lead implemented nothing |
| T1b Ownership hook | ✅ Edit / ⚠️ Bash | `PreToolUse` carries `agent_type` = teammate name. The Edit was blocked. With Bash, the lane refused on the model's own judgment, not because of the hook → a `git status` backstop was added at `TaskCompleted` |
| T2 Builder+Verifier gate | ✅ | The lanes stayed blocked until the PASS. The verifier wrote the verdict (probably via Bash) |
| T3 Reviewers debate | ✅ with noise | The debate corrected a biased benchmark and discarded false positives. Lots of noise from shutdown messages. The lead's context went from 68k to 88k |
| T4 Blind council | ⚠️ | Authorship map: A=c-fable, B=c-opus, C=c-sonnet. Only c-fable ranked itself first. B wins with or without the self-vote. Weak blindness (the lead kept recognizable details) → move to a workflow |
| T4b The 3 gates | ✅ | Ownership blocked `tests/test_counts.py` 2 times. The lead launched the verifier before closing |
| T4c Stale verdict | ✅ | `Stale verdict: 6c8a083c5c3a → a33bbd4f2f41`. A fresh verifier unblocked the close |
| T5 Best of N worktrees | ✅ / ⚠️ | A teammate can launch worktree subagents. 3 different implementations, all 5/5 (non-discriminating tests). 3 orphaned worktrees that had to be deleted by hand |
| T6 Workflow + idle + resume | ✅ / pending | The workflow ran with the team alive (6 agents, ~40s) and found the NFC bug that T3 missed. `/exit` only sent the session to the background: 13 teammates were still alive. Neither the idle cost nor `/resume` was measured cleanly |

5h window usage: 92% → 78% remaining over the whole session (~56 min).

Incident: 3 real lines of `PreToolUse.jsonl` were deleted by mistake (see `prototypes/teams-lab/logs/NOTE-pretooluse-recovered.md`).
