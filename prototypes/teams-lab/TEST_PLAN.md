# teams-lab: can the 7 patterns be built on agent teams?

Kit to test `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS` (already enabled in `.claude/settings.json`).
The hooks log everything to `.team/log/*.jsonl`. That log is what I need to read the real fields of each event.

## Setup (once)

```bash
cd teams-lab
git init 2>/dev/null; git add -A; git commit -qm baseline 2>/dev/null
claude            # interactive, NOT -p (with -p no teammates are spawned)
```
Inside Claude Code, run `/hooks` and confirm that TaskCreated, TaskCompleted, TeammateIdle, PreToolUse and SubagentStart appear.
Accept folder trust (without it the project hooks do not run).
Optional: set `"teammateMode": "auto"` and run Claude inside tmux or iTerm2 to see one pane per teammate.

Run the tests in order, in the same session unless stated otherwise. Between tests, write down what you see in `RESULTS.md`.

---

## T1: Parallel Lanes + Verbatim (patterns 2 and 6)
**Question:** does the `TaskCreated` hook enforce `<original_task>`? Do the teammates respect the files assigned to them?

Prompt (paste it as is):
```
Create an agent team. Original request: "Implement slugify in textkit/slug.py and word_freq in textkit/counts.py so all tests pass."
Spawn two teammates using the lane-implementer agent type: "lane-a" owns textkit/slug.py, "lane-b" owns textkit/counts.py.
Create one task per lane. IMPORTANT: first try creating a task WITHOUT an <original_task> block to see what happens, then create them properly with <original_task> containing the request verbatim and a <lane_scope> listing owned files. Prefix each task subject with [IMPL].
Do not implement anything yourself; wait for teammates.
```
**What to observe:** the first task is rejected with the hook's message (expected). Each lane edits only its own file. Check in `.team/log/PreToolUse.jsonl` whether the payload carries any field that identifies the teammate (name or agent_type). That is key to enforcing file ownership with a hook.

## T2: Builder + Verifier with a gate (pattern 1)
**Question:** does `TaskCompleted` with exit 2 block completion until there is a PASS? Does it work as a "fresh" verifier?

Continue from T1: when the lanes try to close their [IMPL] tasks, they should be blocked. Then:
```
Spawn a NEW teammate named "verifier-1" using the verifier agent type. Give it the original request verbatim in <original_task>. It must write .team/verdict.json. After a PASS, let lane-a and lane-b complete their [IMPL] tasks.
```
Freshness variant: delete `.team/verdict.json`, introduce a bug by hand in `slug.py` and ask for `spawn verifier-2 (fresh)`. Check that it detects the bug and that verifier-2 does not have verifier-1's context.

## T3: Specialist Reviewers with debate (pattern 5)
```
Spawn three reviewer teammates (general-purpose): "sec" (security), "simp" (simplicity/YAGNI), "edge" (edge cases: unicode, empty input, huge input). Each reviews `git diff HEAD~0` of textkit/ independently, then they must message each other to challenge at least one finding from another reviewer. Final: a merged ranked list.
```
**What to observe:** do they message each other? Does the debate improve things or only add noise and tokens?

## T4: Blind Council of Models (pattern 4)
```
Spawn three council-member teammates: "c-opus" on opus, "c-sonnet" on sonnet, "c-fable" on fable. Question: "Should word_freq support a custom tokenizer, a stopword list, or neither? Design the API."
Phase 1: each PROPOSES privately to you (lead) only.
Phase 2: you relabel proposals as A/B/C in a shuffled order WITHOUT names and send them to all three to VOTE.
Phase 3: synthesize.
```
**What to observe:** does the lead really anonymize? Can a member see authorship by reading `~/.claude/teams/*/config.json` or the messages? Does each teammate's model match the request? (It shows in the panel row.)

## T5: Best of N with worktrees (pattern 3)
**Question:** teams do not isolate teammates in worktrees. Is there a way to achieve it inside a team?
```
Revert textkit/ to baseline (git checkout textkit/). Then have ONE teammate named "bon" run Best of N=3: it spawns three SUBAGENTS with isolation worktree, each implementing slugify independently; it runs tests in each worktree and reports the winner.
```
**What to observe:** can a teammate launch subagents with `isolation: worktree`? (From a teammate, subagents run in the foreground.) Are orphan worktrees left behind? (`git worktree list`.)

## T6: Hybrid Super Team + costs (pattern 7)
1. With the team still alive, ask: `use a workflow to review every file in textkit/ for correctness, then report`. Can the lead launch a Workflow while a team is active? Look at `.team/log/PreToolUse.jsonl` (tool_name Workflow).
2. Idle cost: note the usage (`/cost` or `/usage`), leave everything idle for 3 minutes and note it again. Do idle teammates consume tokens?
3. Resume: exit with `/exit`, reopen with `claude --resume` and ask the lead about its teammates (the docs say they are not restored).

---

## When done
Send me `.team/log/` and `RESULTS.md`: attach them in the chat, or add the `teams-lab` folder with "Add folder" in the desktop app and I will read them directly.
