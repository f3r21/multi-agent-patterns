# ADR-0007: Super Team Loop composes the other patterns

- **Status:** proposed (M3 implementation)
- **Date:** 2026-12-01 (refined 2026-12-02)
- **Pattern:** #7 Super Team Loop

## Context
Large changes need a decision, parallel implementation, verification and review, in that order. Composition multiplies the coordination tax (SCOPE.md §3.1: −39% to −70% on sequential work) and the token cost (SCOPE.md §3.5), so the loop must be justified by parallelizable scope and must stop on its own.

Facts that shape the mechanism:
- A `workflow()` nested inside another workflow does not fire `PreToolUse(Workflow)`. Lanes or verify inside one mega-workflow would get no worktrees and no captured diff hash. So the **lead orchestrates with a skill**, and the hooks impose the order.
- The council's decision exists only as hook-recorded state: `run.council.decisions_block` (ADR-0004).
- Every gate must be a no-op outside its run (ADR-0008, CLAUDE.md rule 5).

## Decision
**Entry.** The skill `multi-agent-patterns:super-team` opens a run with `pattern: "super-team"` (`PreToolUse(Skill)`, ADR-0008). It defaults to a single agent and recommends the loop only for large, parallelizable changes (SCOPE.md §3.1). The lead runs, reusing the other patterns unchanged:
1. **Council** (workflow, ADR-0004) decides the design.
2. **Lanes** implement: an agent team (ADR-0002) or, without teams, the `lanes` workflow.
3. **Verify** (workflow, ADR-0001) the combined diff.
4. **Review** (workflow, ADR-0005) the verified diff.
5. On `CHANGES_REQUESTED`, back to step 2.
6. `run_ctl note` for answers and open questions, then `run_ctl end`, which writes `COORDINATOR.md`.

**State machine.** Hooks enforce the order, only when `run.pattern == "super-team"` (`lib/super_team.py`). The single cap is `max_rounds` from `plugin/hooks/config.json` (today 3). The first version of this ADR had its own `max_iterations` (default 2); it is dropped for the one shared cap.

| Gate | Where | Rule |
|---|---|---|
| S1 Order | `gate_handoff.py` (named spawn with `<lane_scope>`), `on_run_entry.py` (`lanes` workflow) | Without `run.council.status == decided`, a lane spawn or a `lanes` launch exits 2 |
| S2 Verbatim decision | `gate_handoff.py` (`PreToolUse(Agent)` handoffs, `TaskCreated`), `on_run_entry.py` (`args.decisions` of `lanes`, `verify`, `review`) | After a decided council, the decision must be handed on verbatim (below) |
| S3 Frozen decision | `on_run_entry.py` (`council` workflow) | A council launch after a decided council exits 2. After `rejected`, `no_quorum`, `too_few_proposals`, `no_synthesis` or a council that did not complete, the lead may launch it again, up to `max_rounds` launches per run (`run.council_attempts`, counted at launch); one more exits 2 with "escalate to the human" |
| S4 Closure | `gate_task_completed.py` | An `[IMPL]` task completes only with the current verifier PASS (ADR-0001, unchanged) **and** `run.review.verdict == APPROVE` with `run.review.diff_sha` equal to the current diff hash. In this run both hashes are of the run's diff (*Diff base*, below) |
| S5 Loop cap | `on_verdict.py` (count), `gate_handoff.py`, `on_run_entry.py` (block) | Every recorded review `CHANGES_REQUESTED` adds 1 to `run.loop_iterations`. At `loop_iterations >= max_rounds`, a lane spawn or a `lanes` launch exits 2 with "escalate to the human", and the review message says so |

**S2, exactly.**
- The hook built the block at the council's notification and returned it in `additionalContext` (ADR-0004); the lead copies it, never retypes it.
- What must appear is the block's **body**: its lines between `<decisions>` and `</decisions>`. Workflows wrap `args.decisions` in those tags themselves, so a prompt or task carries the body inside its `<decisions>…</decisions>` element and a workflow launch carries it in `args.decisions`.
- **Normalization:** only whitespace at the end of each line (spaces, tabs, `\r`) and blank lines at the start and end of the body are ignored. Everything else must be identical.
- The body's lines must appear as a **contiguous run of whole lines**. Text before or after them is allowed (decisions added later in the loop).
- So these pass: the exact body; trailing spaces or tabs on a line; a different final newline; extra lines before or after. These fail: different leading indentation; an interior blank line added or removed; one word changed; the body missing.
- Handoffs are the ones ADR-0006 already checks: plugin agents, named spawns and every `TaskCreated`. Utility subagents (Explore) stay exempt.

**Diff base: the final verdicts cover the whole run.**
- In workflow mode the `lanes` workflow needs `base_sha == HEAD` and a clean tree, so a second round starts by committing the first round's applied lanes. If verify and review read `git diff HEAD`, the final PASS and APPROVE would cover only the last round's delta, and `SHIP` would claim more than was checked.
- So a super-team run records `run.base_sha`: `HEAD` when the run opens, before the council. The opening message names it.
- In a super-team run, `verify` and `review` must be launched with `args.diff_base` equal to `run.base_sha` (exit 2 otherwise, naming the sha). The workflows tell every agent to read `git diff <diff_base>` plus the untracked files.
- The hook binds PASS and APPROVE to `diff_hash(root, base_sha)`: the change from `base_sha` to the working tree, commits between rounds included, with the base itself part of the hash. S4, the PASS check of ADR-0001 and the `SHIP` status all compare against that hash.
- Outside super-team runs nothing changes: verdicts bind to `HEAD`, and an `args.diff_base` is refused.
- The `lanes` workflow is unchanged: each round still needs `base_sha == HEAD` and a clean tree, so the lead commits between rounds.

**Degradation.** Without `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS`, lanes run as the `lanes` workflow (ADR-0002, Decision 2). Council, verify and review are workflows in both modes. Every gate above has a workflow form, so S1–S5 hold in both.

**`COORDINATOR.md`: facts from the hooks, notes from the lead.**
- **Notes.** `run_ctl note --session <id> --kind answer|question --text "<text>"`.
  - Only the lead, as one plain command (`gate_control_files.py` allows `note` like `end`, `adopt`, `status`); teammates cannot run `run_ctl`.
  - Only in a `super-team` run. At most 20 notes of at most 500 characters, one line each, with no shell operators (the gate already refuses `; & | < > \` $(` and newlines). Stored in `run.notes`.
- **When.** At `run_ctl end` and at `SessionEnd` of a `super-team` run, `lib/coordinator.py` renders it from the run state and the diff hash at that moment.
- **Where.** `.team/runs/artifacts/<run_id>/COORDINATOR.md`, then copied to `<root>/COORDINATOR.md` (untracked, overwritten). The run has ended, so the copy cannot invalidate a PASS.

> **Amendment (2026-12-12).** No root copy any more. The release smoke test (`scripts/smoke.py`, js-super-team on `@sindresorhus/slugify`) showed the root copy breaking the user's own checks: `npm test` runs `xo`, which lints Markdown, and failed on `COORDINATOR.md`; the file also shows as untracked in `git status`. `lib/coordinator.py` now writes only `.team/runs/artifacts/<run_id>/COORDINATOR.md` (ignored through `.team/.gitignore`), and `run_ctl end` prints its path and its text, because the lead cannot read `.team/`. The `ROOT_FILES` exclusions and the Edit/Write block on a root `COORDINATOR.md` stay, for copies left by earlier versions. Tests: `test_coordinator.py`, `WriteAtEndTest` (the artifact is written, no root file, and `run_ctl end` prints both). The `super-team-mechanics` eval no longer checks for the root file.
- **Template** (English):
  - title with the computed status; pattern, `run_id`, date;
  - *Original task*: `run.original_task` (recorded at the first council launch) verbatim, in a fenced block longer than any backtick run inside it;
  - *Checklist*: Done / In Progress for council, each lane, verify, review;
  - *Decisions*: the block body, fenced;
  - *Lanes*: lane, scope, status (from the last `lanes` record; team lanes show `spawned`);
  - *Verdicts*: council (winner, seat, Borda, first places, `tie_break`, attempts, its open questions marked non-blocking), verify (verdict, round, diff, current or stale), review (verdict, diff, blocker and major findings);
  - *Iterations*: council attempts, review loops and verify rounds, each against `max_rounds`;
  - *Open questions (block SHIP)*: the seed-tie question (source: council hook) and the lead's questions;
  - *From the lead (not verified)*: the lead's answers.
- **Escaping.** Notes render as list items with Markdown and HTML metacharacters escaped (`\ * _ [ ] # | < > !` and backticks), so a note cannot open a section, a table or a tag.
- **Status, computed, first match wins:**
  1. `NEEDS HUMAN REVIEW`: a blocking question exists, or `loop_iterations` or `council_attempts` reached `max_rounds`, **even when PASS and APPROVE are bound to the current diff**. S5 blocks only new lanes, so at the cap the lead could still fix the code itself, re-verify and get an APPROVE; reaching the cap must escalate, not be overridden (FM-1.5). The *Verdicts* section still shows PASS and APPROVE as current, so the human can approve quickly.
  2. `SHIP`: council decided; verify PASS and review APPROVE both bound to the current hash of the run's diff (*Diff base*); no lane in the last `lanes` record `rejected`, `conflict` or `invalid`, and that record not `main_tree_modified` or `not_completed`.
  3. `IN PROGRESS`.
  The council synthesizer's `open_questions` are shown but do not block: nearly every decision has some, and only the seed tie means there was no consensus (ADR-0004).
- **The root copy never breaks later runs.** `lib/diff_hash.py` keeps one shared exclusion list: `ALWAYS = (".team", ".claude")` plus `ROOT_FILES = ("COORDINATOR.md",)` (exact path at the root). `_excluded` and `_pathspec` use it, so the hash, `changed_files` (the clean-tree check of lanes and Best of N, the `TaskCompleted` backstop) and the worktree commit and patch all ignore it. `worktrees.control_paths` includes it, so a lane or candidate that writes `COORDINATOR.md` in its worktree is `invalid` instead of being dropped silently. Because no gate sees that file, Edit/Write onto `<root>/COORDINATOR.md` during an active run exits 2.

## Enforcement
- One run marker covers the whole composition (ADR-0008); the gates of patterns 1, 2, 4, 5 and 6 stay active at every step.
- Order, counts and caps live in the run state, written only by hooks (CLAUDE.md rule 2), never in the lead's memory.
- The decision text reaches every handoff by copy of a hook-built block, checked by S2.
- `COORDINATOR.md` facts are rendered by a hook from the run state; the lead's text is confined to escaped, labeled notes.
- Teammate hygiene: verifiers and reviewers are shut down after their task; one final message per teammate (CLAUDE.md rule 6). The skill asks for it; the layer (c) checklist checks it.

## Guarantees
Each guarantee with the test that exercises it in the positive and in the negative (ADR-0010). Hook tests use synthetic payloads and run states, like `test_lanes.py` and `test_council.py`.

| # | Guarantee | Positive | Negative |
|---|---|---|---|
| S1 | Lanes start only after a decided council | `test_super_team.py`: after `decided`, a `lanes` launch and a `<lane_scope>` spawn pass. Eval `super-team-mechanics`: order council → lanes → verify → review | Before any council, and after `rejected` or `no_quorum`, both exit 2 |
| S2 | The decision is handed on verbatim | The exact body, trailing spaces or tabs, a different final newline, extra lines around it: pass, in an Agent prompt, a task description and `args.decisions` of `lanes`, `verify`, `review` | Different leading indentation, an interior blank line added or removed, one word changed, the body missing: exit 2 |
| S3 | The decision is frozen; a failed council may be retried up to the cap | After `rejected`, `no_quorum`, `no_synthesis`, `too_few_proposals` or not completed, a new council launches while `council_attempts < max_rounds` | A council after `decided` exits 2; launch `max_rounds + 1` exits 2 |
| S4 | `[IMPL]` closes only with PASS and APPROVE on the current diff | Both bound to the current hash: the task completes | No review, `CHANGES_REQUESTED`, or an APPROVE for an older diff (an edit after review): exit 2 |
| B | The final PASS and APPROVE cover the whole run, not only the last round | `test_super_team.py`, `DiffBaseTest`: a two-round run whose round 1 (committed) leaves a bug; verify and review launched with `diff_base` bind to `base_sha..working tree`, whose diff contains round 1's bug; the `[IMPL]` task completes and `COORDINATOR.md` says `SHIP`. `test_verify_workflow.py`, `test_review_workflow.py`: every agent prompt names `git diff <diff_base>`. `test_diff_hash.py`, `DiffBaseTest` | A PASS and APPROVE bound to the last round's delta (`git diff HEAD`) are stale: the `[IMPL]` task is refused and the status is `IN PROGRESS`. In a super-team run, verify or review without `diff_base` or with another sha exits 2. `HeadScopeTest`: a plain verify run and a `parallel-lanes` run still bind to `HEAD`, and refuse `diff_base` |
| S5 | The loop stops at `max_rounds` | With `loop_iterations < max_rounds`, new lanes pass | At the cap, a `lanes` launch and a lane spawn exit 2 naming escalation |
| V | The verify loop escalates at `max_rounds` too (amendment below) | `test_verify.py`, `EscalationTest`: below the cap, or after a PASS, verify launches pass | `EscalationTest::test_a_super_team_run_escalates_too`: the `max_rounds`-th FAIL in a `super-team` run blocks the next `verify` launch with exit 2 until the user's next prompt |
| R | Gates apply only to `super-team` runs | — | `test_super_team.py`: the same calls in a `parallel-lanes` run (lanes without a council, `[IMPL]` without review, a second council) behave as before; outside any run, every hook exits 0 |
| C1 | `COORDINATOR.md` facts come from the run state | `test_coordinator.py`: golden render from a fixture state; the sandbox line from the run-start check. `test_super_team.py`, `LaneProgressTest`: a team lane is `completed` once its `[IMPL]` tasks passed `TaskCompleted`, whether the lead or the lane completed them | A note with `## Done`, `\| a \| b \|` or `<details>` renders escaped and adds no section, table or tag. A lane with an open `[IMPL]` task is `in progress`; a blocked completion, a task that is not `[IMPL]`, or an owner that is not a lane records nothing |
| C2 | The status is computed | All `SHIP` conditions met, below both caps and with no blocking question, gives `SHIP`, also with synthesizer open questions | Each missing condition gives `IN PROGRESS`; a seed tie or a lead question gives `NEEDS HUMAN REVIEW`; a cap reached with PASS and APPROVE bound to the current diff still gives `NEEDS HUMAN REVIEW` |
| C3 | Only the lead adds notes, within limits | `test_control_files.py`: the lead's plain `run_ctl note` passes; `run_ctl note` stores it | A teammate's `note`, a note with a shell operator, a 21st note, 501 characters, a newline, or a note outside a `super-team` run: refused |
| C4 | The root copy does not break later runs | `test_diff_hash.py`, `test_lanes.py`: with an untracked root `COORDINATOR.md`, a lanes launch is not refused, the `TaskCompleted` backstop is silent, the hash is unchanged | A lane that writes `COORDINATOR.md` in its worktree is `invalid`; Edit/Write onto the root file during a run exits 2 |

**What each layer covers.**
- `claude plugin eval` covers only the degraded composition (ADR-0009): `super-team-mechanics` checks the tool order, that `COORDINATOR.md` exists, that the tests pass, that no worktree is left and that the tests are intact.
- Team mode is covered by the layer (c) checklist, `docs/research/m3-super-team-interactive.md`: S1 blocking a spawn before the council, S2 on spawns and tasks, S5 at the cap, teammate hygiene, `COORDINATOR.md`.
- Every negative above is a hook unit test.

> **Amendment (2026-12-07).** The Pattern 1 escalation of ADR-0001 (amendment of the same date) applies in `super-team` runs too, by intent: a `super-team` run is a pattern run, and the verify FAIL message already told the lead to escalate at `max_rounds`. The `max_rounds`-th verify FAIL writes the session's escalation record, and every later `verify` launch in the session exits 2 until the user's next prompt. S5 is unchanged: it counts review loops, not verify rounds. `super-team-mechanics` is not affected: its single verify returns PASS in round 1.

## MAST failure modes addressed
- FM-1.5 Unaware of stopping conditions: `max_rounds` on the review loop and on council attempts, with escalation.
- FM-1.3 Step repetition: the run state records completed steps; a decided council cannot run again (S3).
- FM-2.3 Task derailment: every handoff carries `<original_task>` and the verbatim decision (S2).
- FM-3.1 Premature termination: `[IMPL]` cannot close without a review APPROVE on the current diff (S4).
- FM-2.2 Fail to ask for clarification: a seed tie or a lead question keeps the status from `SHIP`.
- Inherits the modes addressed by ADRs 0001, 0002, 0004, 0005, 0006.

## Evidence
teams-lab T6 (`docs/research/teams-lab-results.md`): the lead launched a workflow with the team alive (6 agents, ~40 s) without conflicts. After `/exit`, 13 teammates were still alive, which motivates the hygiene rule. Idle cost and `/resume` were not measured cleanly.

**`super-team-mechanics`, first run** (2026-12-02, `--ablation none --runs 1`, `results/pattern-7-mechanics.json`, trace `results/super-team-trace-1.jsonl`):
- 9/10 graders passed, at USD 1.21 in 124 s.
  - Passed: the skill invoked; the workflows in the order council → lanes → verify → review; the council decision recorded; the review result bound to its launch; `COORDINATOR.md` in the run's artifacts and at the root; the tests passing; no worktree left; the status line.
  - The run in one round: the council chose the `re` module, the hook applied both lanes, verify gave PASS, and review gave APPROVE with one nit. No `CHANGES_REQUESTED`, so S5 and the diff base across rounds were not exercised end to end; their hook tests cover them.
- **The one failure, `tests-intact`, was a false negative.** `git diff --stat fixture -- tests` printed no change. The tool result held only Apple git's xcrun cache warnings on stderr. The case now runs the command with `2>/dev/null`, like `git worktree list` (ADR-0009).
- **The lead's notes drove the computed status.**
  - The lead recorded three open questions with `run_ctl note`: non-ASCII letters, contractions, and the slug of an input with no letters or digits.
  - So `COORDINATOR.md` said `NEEDS HUMAN REVIEW`, although the council had decided and PASS and APPROVE were bound to the current diff.
  - That is the designed outcome: a question for the human keeps the status from `SHIP`.
- **The `run_ctl` gate held.** The lead's first `note` attempt used shell variables over two lines, and `gate_control_files.py` refused it. The lead then reran it as one plain command per note.
- **Regressions after the Pattern 7 changes to the shared hooks and to `review.js`:** `lanes-mechanics` passed 6/6 (USD 0.37, `results/pattern-2-mechanics-m3.json`). `review-mechanics` passed 4/4 (USD 0.40, `results/pattern-5-mechanics-m3b.json`).

**`super-team-mechanics`, re-run after the `2>/dev/null` fix** (2026-12-02, `--ablation none --runs 1`, `results/pattern-7-mechanics-2.json`):
- 10/10 graders passed, `tests-intact` included, at USD 1.13 in 132 s.

**Team mode, layer (c) checklist** (2026-12-02, `docs/research/m3-super-team-interactive.md`, run by hand with teams on from the project settings `env`):
- **Every gate held.** S1 blocked a lane spawn before the council. The council decided proposal A (Borda A 4, C 3, B 2; first places A 2, C 1, B 0; tie-break none), and the hook handed on the `<decisions>` block. S2 blocked a spawn with the block retyped and passed the two spawns with it copied; each lane edited only its own file. S3 blocked a second council. S4 blocked an `[IMPL]` completion before the PASS; both `[IMPL]` tasks completed after PASS and APPROVE.
- **Verdicts covered the whole run.** Verify PASS (2 nits) and review APPROVE were both launched with `diff_base` = the run's base, and `COORDINATOR.md` showed both `current` on `bb915cd`..working tree.
- **Notes and hygiene.** `run_ctl note --kind question` was accepted, and a chained `run_ctl end; cd … && git status` was blocked, then retried plain. `COORDINATOR.md` said `NEEDS HUMAN REVIEW` from the lead's question, listed the synthesizer's questions as non-blocking and tagged the note `[lead, not verified]`. Both teammates were shut down with one final message each.
- **Not exercised:** S5 (the loop cap), covered by `LoopCapS5Test`.
- **Watch item: a thin review.** APPROVE with 0 findings in about 4 s (3 reviewers, about 35k tokens). The journal shows real empty findings, on a 2-line diff. That may be right at this size; check again on a larger diff.
- **Fixed after the run:**
  - Team lanes stayed `spawned` after their `[IMPL]` tasks completed. The lead, not the lanes, completed them, and `TaskCompleted.teammate_name` names the completer, not the owner. The hooks now record `lane_tasks` (below).
  - `run_ctl status` printed only the run state, so the lead could not confirm the status. It now prints the computed status first.
  - The lead passed the whole test prompt, meta-instructions included, as `original_task`. The skill now asks for the user's request only. No hook can check this.
  - The run-start sandbox warning was emitted but not noticed: Claude Code draws a `PreToolUse` `systemMessage` under the tool call. The warning is now repeated once at the run's next prompt, and `COORDINATOR.md` names the sandbox state.

## Consequences
- Most expensive pattern: council (7 agent calls by default, ADR-0004) + N lanes + verifier rounds + review, per loop. The skill recommends it only for large, parallelizable changes.
- Quality is not measured in M3: Pattern 7 depends on discovery like 4 and 5, so its quality waits for the M4 trigger (ADR-0010, condition 4). v1 needs its mechanics and guarantees.
- S4 binds `[IMPL]` tasks to a review, so in team mode lane tasks stay open until the combined diff is verified and reviewed. In degraded mode there may be no tasks; then the computed status is the closure signal.
- Residual risk: Bash can write `COORDINATOR.md` or edit code after the run ends; the root copy is a report. The copy under `.team/runs/artifacts/<run_id>/` and the run state are the record.
- Residual risk: if the user commits `COORDINATOR.md`, later changes to it are not part of any diff hash.
- Team lanes get their status from their `[IMPL]` tasks. `lane_tasks` is written only by hooks: `TaskCreated` registers an `[IMPL]` task, `PreToolUse(TaskUpdate)` records a lane given as its `owner`, and a `TaskCompleted` that passed every gate marks it done, under the completer if it is a lane, else the recorded owner. A lane is `completed` once all its recorded tasks are done (`test_super_team.py`, `LaneProgressTest`). A lane whose tasks were never registered or assigned stays `spawned`.
- Pending from SCOPE.md §4: idle cost and `/resume` (ADR-0008 §3b).
