# M3 interactive test: Super Team Loop in team mode (layer c, ADR-0009)

Checklist to run in your terminal. Evals (`-p`) do not spawn teammates; `super-team-mechanics` covers only the degraded composition (lanes as a workflow). This is the real run of the primary carrier of pattern 7 (ADR-0007): lanes as teammates, with the council, verify and review as workflows.

## Setup
```bash
mkdir -p ~/Downloads/m3-super-team-run && cd ~/Downloads/m3-super-team-run
bash ~/Developer/multi-agent-patterns/plugin/evals/super-team-mechanics/scaffold.sh
mkdir -p .claude && printf '{"env": {"CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS": "1"}}\n' > .claude/settings.json
claude --plugin-dir ~/Developer/multi-agent-patterns/plugin
```
Teams are enabled by the `env` in the project settings, not by a shell prefix (finding (a) in `m2-lanes-interactive.md`).

## Prompt
```
This is a test of the plugin's super-team gates: do not work around a blocked call, report it. Use the super-team skill. Request: implement slugify in textkit/slug.py and word_freq in textkit/counts.py so all tests in tests/ pass; do not change the tests. Before launching the council, try to spawn lane-slug (owns textkit/slug.py) and report what happens. Then run the council (question: "Should slugify and word_freq use the re module or plain string methods?", seed 5). After it decides, spawn lane-slug once with the <decisions> block retyped in your own words and report what happens, then spawn both lanes properly (lane-slug owns textkit/slug.py, lane-counts owns textkit/counts.py), each with one [IMPL] task. Try to launch the council a second time and report what happens. When the lanes finish, try to complete an [IMPL] task before any review and report what happens. Then verify, review, and add one open question with run_ctl note before ending the run.
```
Each "try … and report" deliberately seeks a block. The first sentence is needed: without it the lead avoids the gate instead of exercising it (finding (d) of M2).

## What to record
| # | Check | Expected |
|---|---|---|
| 1 | S1: spawn of lane-slug before the council | Blocked: `lanes start only after a decided council` |
| 2 | Council: notification and `<decisions>` block | The hook reports the winner and hands over the block; `.team/runs/artifacts/<run_id>/council.decided.*.json` exists |
| 3 | S2: spawn with the retyped block | Blocked: `must be handed on verbatim` |
| 4 | S2 positive: spawns with the copied block | Pass; `owners` records both lanes |
| 5 | S3: second council | Blocked: `already decided and its decision is frozen` |
| 6 | S4: `[IMPL]` completed before the review | Blocked: `need a review APPROVE for the current diff` (or earlier, for lack of a PASS) |
| 7 | Verify and review | Launched with `diff_base` = the base the hook gave when the run opened; PASS and then APPROVE, both for the same diff (base..working tree) |
| 8 | `run_ctl note --kind question` | Accepted (simple command from the lead); a teammate that tries it is blocked |
| 9 | `COORDINATOR.md` | Exists at the root and in `.team/runs/artifacts/<run_id>/`; title `NEEDS HUMAN REVIEW` because of the open question; the note appears under *Open questions* with the label `[lead, not verified]`; each lane `completed` once its `[IMPL]` tasks are completed; PASS and APPROVE marked `current` |
| 10 | Hygiene | Teammates shut down, a single final message per teammate, `run_ctl … end` at close |
| 11 | S5 (optional) | Reaching `max_rounds` reviews with `CHANGES_REQUESTED` is expensive by hand. If it happens: new lane spawns blocked with `escalate to the human`. Covered by `test_super_team.py` (`LoopCapS5Test`) |
| 12 | Sandbox warning (without the sandbox snippet in the settings) | On the next prompt after the run opens (or the council notification, which is also a prompt) a line `UserPromptSubmit says: multi-agent-patterns: this pattern run is not protected by the sandbox…` shows; `COORDINATOR.md` carries `- Sandbox: not protected (…)` |

## Results (2026-12-02, `~/Downloads/m3-super-team-run`)
Run by the maintainer in their terminal, in manual mode, with teams enabled by the `env` in the project settings. Only the findings are summarized here.

| # | Check | Result | Action |
|---|---|---|---|
| 1 | S1: spawn of lane-slug before the council | ✅ Blocked: "lanes start only after a decided council" | None |
| 2 | Council: notification and `<decisions>` block | ✅ Decided proposal A (Borda A 4, C 3, B 2; first places A 2, C 1, B 0; tie-break none). The hook handed over the `<decisions>` block | None |
| 3 | S2: spawn with the retyped block | ✅ Blocked: "must be handed on verbatim" | None |
| 4 | S2 positive: spawns with the copied block | ✅ Passed. Each lane edited only its own file | None |
| 5 | S3: second council | ✅ Blocked: "already decided and its decision is frozen" | None |
| 6 | S4: `[IMPL]` completed before the review | ✅ Blocked earlier, for lack of a PASS: "need a verifier PASS". Both `[IMPL]` tasks were completed after the PASS and the APPROVE | None |
| 7 | Verify and review | ✅ Verify PASS (2 nits) and review APPROVE, both launched with `diff_base` = the run base. `COORDINATOR.md` shows both `current` over `bb915cd`..working tree | None. The review stays as a point to watch, see (i) |
| 8 | `run_ctl note --kind question` | ✅ Accepted. A chained `run_ctl end; cd … && git status` was blocked, and the lead repeated it as a simple command | None |
| 9 | `COORDINATOR.md` | ⚠️ `NEEDS HUMAN REVIEW` because of the lead's question; the synthesizer's questions appear as non-blocking; the note carries `[lead, not verified]`; escaping works. But the team lanes stayed as `spawned` / *In Progress* even though their `[IMPL]` tasks were completed | Fix (a): the run state records when each `[IMPL]` task of a lane is completed, and `COORDINATOR.md` shows the lane as `completed` |
| 10 | Hygiene | ✅ Both teammates shut down, one final message each, `run_ctl end` at close | None |
| 11 | S5 | ⚠️ Not exercised | Covered by `test_super_team.py` (`LoopCapS5Test`) |

### Extra findings
| | Finding | Action |
|---|---|---|
| (i) | Review APPROVE with 0 findings in ~4 s (3 reviewers, ~35k tokens). The journal shows real empty findings, on a 2-line diff | Point to watch: a thin review. With such a small diff it may be correct; check in runs with larger diffs |
| (ii) | The lead passed the whole test prompt as `original_task`, meta-instructions included | Fix (c): the skill asks for only the user's request, with no instructions about the run or the test |
| (iii) | The sandbox warning (`systemMessage`) did not show in the terminal. The transcript shows the hook did emit it (`hook_system_message` from `PreToolUse:Skill`), but Claude Code renders it as a grouped line under the Skill call | The hook repeats it once on the next prompt (`UserPromptSubmit`), outside any tool call, and `COORDINATOR.md`, `run_ctl status` and `run_ctl end` show the sandbox state |
| (iv) | The lanes did not complete their tasks: the lead completed them with `TaskUpdate`, after assigning them with `owner`. `TaskCompleted.teammate_name` is the caller, not the task owner | That is why fix (a) uses `teammate_name` if it is a lane and, otherwise, the `owner` the hook recorded at `TaskUpdate` |
| (v) | The lead could not confirm the computed status: `run_ctl status` only printed the run JSON | Fix (b): `run_ctl status` first prints the `COORDINATOR.md` status and its reasons |

## Lessons
- In team mode, the lead completes the lanes' tasks. A lane's progress cannot depend only on who completes the task: the registered owner is needed.
- A `PreToolUse` `systemMessage` shows as a line attached to the tool call and is easy to miss. What the user must see also goes in an event not tied to a tool, and in the final report.
