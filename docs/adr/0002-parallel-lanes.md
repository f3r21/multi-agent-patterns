# ADR-0002: Parallel Lanes with hook-enforced file ownership

- **Status:** proposed (M2 implementation)
- **Date:** 2026-12-01
- **Pattern:** #2 Parallel Lanes

## Context
Splitting a task across agents pays off only when the task is parallelizable: Kim et al. (SCOPE.md §3.1) measure −39% to −70% on sequential tasks and up to +81% on parallelizable ones, and adding agents hurts once a single agent already exceeds ~45%. Shared files are the main hazard: in CooperBench two agents sharing a task reach about half the success of one agent, and a study of agent PRs on GitHub measures ~20% textual conflicts between PRs of the same agent and ~42% between different agents (SCOPE.md §3.2). The structure that mitigates this is disjoint file ownership.

## Decision
Two carriers with the same ownership rules. Both are entered through the `parallel-lanes` skill, which offers "single agent" first and recommends lanes only for parallelizable work.

1. **Agent team (primary).** Each lane is a teammate that owns a disjoint set of paths. The lead decomposes by context (SCOPE.md §3.4), declares each lane's files in a `<lane_scope>` block of the spawn prompt, and does not implement. A docs lane, if any, runs after the code lanes.
2. **Workflow `multi-agent-patterns:lanes` (fallback, M2).** Used when `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS` is off, and the only carrier that `claude plugin eval` can exercise. Each lane is one workflow agent working in its own git worktree. Inside a workflow `agent_type` is `workflow-subagent`, never the lane name, so the fallback ties ownership to **the worktree the hook made for the lane** instead of agent identity:
   - At launch, the hook creates one worktree per lane, detached at `base_sha`, at `.claude/worktrees/map-<base_sha[:12]>-<name>`. The workflow computes the same path from its args and gives it to the lane, which only edits files inside it and runs no git write command.
   - At the notification, the hook commits each lane's worktree, checks `git diff --name-only base_sha..commit` against that lane's scope, applies the accepted lanes to the main tree, and removes exactly the worktrees it created.
   - Lanes never share a tree, so collisions cannot happen while they work, and the per-lane check is exact whatever tool (Edit, Write or Bash) changed the files. No agent text decides what is applied: the hook knows which worktree is which lane because it created them, and the changes come from git.
   - **Why not Claude Code's `isolation: worktree`.** The first `lanes-mechanics` run (2026-12-01, v2.1.334) failed both lanes with "Cannot create agent worktree: worktree isolation is unavailable in this session (plugin evaluation harness)", so the eval harness cannot exercise it. Hook-made worktrees also start at `base_sha` instead of the default branch (SCOPE.md §5), keep every git write in hook code (CLAUDE.md rule 2), and spare the agents git writes into `.git/worktrees/`, which some sandboxed sessions make read-only.

## Enforcement
- **Ownership registered by a hook, not written by agents** (CLAUDE.md rule 2). `PreToolUse(Agent)` (`gate_handoff.py`, after the Pattern 6 check) reads the spawn's `name` and `<lane_scope>` and records `owners[name]` in the run state (ADR-0008 §5). A scope that overlaps another lane is rejected with exit 2 before the teammate starts. `<lane_scope>` holds one pattern per line; a leading `- ` is ignored.
- **Edit/Write gate.** `PreToolUse` on `Edit|Write|MultiEdit|NotebookEdit` compares the target path with `owners[agent_type]`; in agent teams `agent_type` carries the teammate name. Outside the scope → exit 2 with a message telling the lane to ask the lead.
- **Bash backstop.** Bash writes bypass the Edit/Write gate. `TaskCompleted` runs `git status --porcelain --untracked-files=all` and blocks if any changed file belongs to no lane, regardless of the tool that changed it.
- **Fallback (workflow) enforcement**, all in hooks, never in agent text:
  - `PreToolUse(Workflow)` rejects the launch (exit 2) unless the lane names are unique and path-safe, the scopes are pairwise disjoint, `args.base_sha` equals `HEAD`, and the main tree is clean (ignoring `.team/`, `.claude/` and `hash_exclude`). It then creates the lane worktrees, all or nothing; a lane path that already exists (another run with this base is open, or crashed) blocks the launch. It records `owners` and `pending_lanes = {tool_use_id, base_sha, worktrees: {lane: path}}`.
  - At the workflow's notification, the hook first commits each worktree, leaving out generated artifacts (`hash_exclude`: `__pycache__/`, `*.pyc`, test caches…), so a lane that ran its tests is not rejected for a bytecode file. Generated artifacts are also left out of the scope check and the applied patch.
  - It then checks that the main tree is **still** clean and `HEAD` is still `base_sha`. A lane could write into the main repo through a path outside its worktree. If one did, nothing is applied, each lane's patch is saved under `.team/runs/artifacts/<run_id>/`, the worktrees are removed anyway, and the lead is told "main tree modified during run".
  - A lane that wrote anything under `.team/` or `.claude/` inside its worktree is `invalid`, and its `control_paths` are listed in the result and the run state. The hook's commit leaves those paths out, so without this check they would be dropped silently (M2 sandbox spike, finding 5). The same check (`lib/worktrees.py`) serves Best of N.
  - Per lane: a lane that changed nothing is `unchanged`; a commit that does not descend from `base_sha` (the lane rewrote its history) is `invalid`; a lane with any file outside its scope is **rejected whole** and not applied. Accepted lanes are applied with `git apply`, which is atomic per lane; a lane that does not apply is recorded as a conflict and its patch is saved. Each lane's `summary` from the workflow result is kept for the lead, and decides nothing.
  - The hook removes exactly the worktrees it created, whatever the outcome (CLAUDE.md rule 7). If the notification never arrives (the launch was denied after the hook ran, or the session ended), the next launch in the run, `run_ctl end` and `SessionEnd` remove the worktrees still listed in `pending_lanes`.
- **Applied lanes are not verified lanes.** Applying lanes changes the diff hash, so any earlier PASS is stale. An `[IMPL]` task still needs a fresh Pattern 1 PASS (ADR-0001) for the combined diff. The skill and the hook's message both say so.
- The ownership gates (scope registration, the Edit/Write gate, the Bash backstop) are no-ops outside an active run (ADR-0008).

> **Amendment (2026-12-07).** This line used to say "All gates are no-ops outside an active run". Since ADR-0011 that is no longer true for two gates. `.team/` is protected in every session, because outside a run it holds what the user's prompt named. A `lanes` launch outside a run is refused unless the user's latest prompt names the pattern (confirmation gate). The ownership gates are unchanged.

## Guarantees
Each guarantee with the test that exercises it in the positive and in the negative (ADR-0010). Test files are in `plugin/hooks/tests/`. Team-mode tests use synthetic payloads in the real format; workflow tests use real git worktrees in a temporary repo, and `test_lanes_workflow.py` runs `lanes.js` under Node with a stubbed `agent()`.

**Team mode.**

| # | Guarantee | Positive | Negative |
|---|---|---|---|
| L1 | Ownership is registered by the hook from the spawn's `<lane_scope>` | `test_lanes.py`, `TeamOwnershipTest::test_spawn_registers_the_lane_scope`, `::test_respawn_of_the_same_lane_replaces_its_scope` | `::test_invalid_scope_is_rejected`, `::test_spawn_without_lane_scope_registers_nothing` |
| L2 | Overlapping scopes are rejected before the teammate starts | `::test_overlapping_scope_is_rejected_and_disjoint_one_registered` (the disjoint scope) | Same test (the overlapping scope exits 2) |
| L3 | A lane edits only inside its scope with Edit, Write, MultiEdit or NotebookEdit; the lead and teammates without a lane are not restricted | `::test_edit_gate_follows_ownership` (in scope, the lead, a non-lane teammate), `::test_multiedit_and_notebookedit_follow_ownership` (in scope); `test_control_files.py::EditWriteTest::test_teammate_without_a_registered_lane_is_not_restricted` | `::test_edit_gate_follows_ownership`, `::test_multiedit_and_notebookedit_follow_ownership` (out of scope exits 2) |
| L4 | A task completes only if every changed file belongs to some lane, whatever tool changed it | `::test_backstop_rejects_changed_files_outside_every_lane` (an owned file and a `.pyc` pass), `::test_backstop_is_off_without_lanes` | Same test: `stray.py` exits 2 |
| L5 | The ownership gates are off outside a run | `::test_no_run_no_ownership_gate` | L2 and L3 inside a run |
| L6 | A lane spawn carries the Pattern 6 blocks | `test_handoff.py`, `AgentSpawnTest::test_teammate_spawn_with_blocks_accepted` | `::test_named_teammate_spawn_without_blocks_rejected` |
| L6a | Once every lane has been sent its shutdown request, the run does not stay open: the lead's stop is refused once with the exact `run_ctl … end` command (amendment below) | `test_lanes_end.py`, `LanesEndTest::test_stop_is_refused_once_every_lane_was_sent_its_shutdown` | `::test_it_never_loops_and_ends_with_the_run`, `::test_other_messages_patterns_and_sessions_do_nothing`, `::test_build_verify_and_no_run_are_untouched` |

> **Amendment (2026-12-12).** Guarantee L6a and the `Stop` hook are new. In the release smoke test (`scripts/smoke.py`, js-lanes and go-lanes on `claude --bg`) both leads sent every lane its shutdown request, said they would end the run once the lanes confirmed, and stopped; the confirmations never woke them, and both runs stayed active. Telling the lead not to wait (skill text, 0.2.1) is a prompt rule, so the hooks now enforce it: `on_send_message.py` (`PostToolUse` on `SendMessage`) records each lane in `run.shutdown_sent`, and `on_stop.py` refuses the lead's stop once every lane is in it, with the end command (`lib/lanes_end.py`). It applies to `parallel-lanes` and `super-team` runs only, never to a teammate's own stop, and never twice in a row (`stop_hook_active`), so it cannot loop.

**Workflow fallback (`lanes`).**

| # | Guarantee | Positive | Negative |
|---|---|---|---|
| L7 | A launch needs unique path-safe names, a task per lane, valid disjoint scopes, `base_sha` = HEAD (full sha) and a clean main tree | `test_lanes.py`, `LanesWorkflowTest::test_valid_launch_creates_worktrees_at_base_and_records_them` | `::test_launch_refused_on_overlap_bad_base_dirty_tree_or_bad_names`, `::test_a_lane_without_a_task_is_refused` |
| L8 | The hook creates the worktrees at `base_sha`, all or nothing | `::test_valid_launch_creates_worktrees_at_base_and_records_them`; `test_trigger_gate.py::LanesGateTest::test_confirmed_launch_creates_them` | `::test_existing_lane_path_blocks_the_launch`; `LanesGateTest::test_unconfirmed_launch_creates_no_worktree` |
| L9 | Only this launch's notification, with status `completed`, applies anything | `::test_in_scope_lane_applied_out_of_scope_lane_rejected_and_worktrees_removed` | `::test_notification_for_another_launch_is_ignored`, `::test_failed_workflow_applies_nothing_and_still_cleans_up` |
| L10 | Scope is checked per lane from git; a lane with any file outside its scope is rejected whole | `::test_in_scope_lane_applied_out_of_scope_lane_rejected_and_worktrees_removed` (`lane-a`) | Same test (`lane-b` rejected, `outside` lists the file) |
| L11 | Generated artifacts are left out of the commit, the scope check and the patch | `::test_generated_artifacts_do_not_reject_a_lane_and_are_not_applied` | L10: a real file outside the scope still rejects the lane |
| L12 | A lane that writes `.team/`, `.claude/` or the root `COORDINATOR.md` in its worktree is `invalid`, with the paths named | `::test_in_scope_lane_applied_out_of_scope_lane_rejected_and_worktrees_removed` (clean lane applied) | `::test_control_paths_written_in_a_worktree_reject_the_lane_and_are_named`, `::test_a_lane_that_writes_coordinator_in_its_worktree_is_invalid` |
| L13 | A commit by the agent is fine; a rewritten history is `invalid` | `::test_agent_commits_are_fine_but_history_rewrites_are_rejected` (`lane-a` applied) | Same test (`lane-b` invalid) |
| L14 | What is applied comes from git, never from the agent's summary | `::test_in_scope_lane_applied_out_of_scope_lane_rejected_and_worktrees_removed` (a lane that changed files is applied) | `::test_lane_that_changed_nothing_is_unchanged` (its summary "did slugify" still gives `unchanged`) |
| L15 | If the main tree changed or HEAD moved during the run, nothing is applied and the patches are kept | `::test_in_scope_lane_applied_out_of_scope_lane_rejected_and_worktrees_removed` | `::test_main_tree_modified_during_run_applies_nothing_and_keeps_patches`, `::test_head_moved_during_run_applies_nothing` |
| L16 | `git apply` is atomic per lane; a conflict is recorded and its patch kept | Same positive as L15 | `::test_conflicting_lane_is_not_applied_and_its_patch_is_kept` |
| L17 | The hook removes exactly the worktrees it created, on every path | `::test_in_scope_lane_applied_out_of_scope_lane_rejected_and_worktrees_removed`, `::test_unreported_launch_is_cleaned_by_the_next_launch_run_ctl_end_and_session_end` | `::test_other_worktrees_are_left_alone` |
| L18 | Applied lanes make an earlier PASS stale | `::test_in_scope_lane_applied_out_of_scope_lane_rejected_and_worktrees_removed` (the message names `verify`) | `::test_applied_lanes_make_an_earlier_pass_stale` |
| L19 | `lanes.js` runs one agent per lane in the hook's worktree, with the task, decisions and scope verbatim | `test_lanes_workflow.py`, `LanesWorkflowTest::test_one_agent_per_lane_in_the_hook_worktree_with_verbatim_task_and_scope`, `::test_worktree_path_matches_the_hook`, `::test_long_summary_is_clipped` | `::test_refusals` |
| L20 | `lanes` runs only when launched by name | L8 positive | `test_workflow_entry.py::WorkflowEntryTest::test_a_script_path_copy_of_any_plugin_workflow_is_refused` (`lanes` subtest) |

End to end: `lanes-mechanics` (ADR-0009). Its graders are positive only: `workflow-launched` and `run-opened` (L7, L8, L20), `result-arrived` bound to the launch's `tool_use_id` (L9), `tests-pass-in-tool-output` (both lanes applied: L10, L16), `worktrees-removed` (L17). Team mode is covered by the layer (c) checklist (`docs/research/m2-lanes-interactive.md`).

**Not guaranteed.**
- **Attribution of Bash writes in team mode.** A Bash write by lane A into lane B's file passes the Edit/Write gate and the backstop (see *Consequences*). Off-scope Bash writes are caught only at `TaskCompleted`.
- **Lanes writing into each other's worktrees** in the workflow fallback. A lane can reach another lane's worktree by absolute path; only writes into the main tree are detected (L15).
- **No git writes by lane agents.** The `lanes.js` prompt asks for it; code detects history rewrites (L13) and allows commits.
- **Lane agents have no tool restriction** (no `agentType`): enforcement is the git-level check at merge time.
- **The lead does not implement, and a docs lane runs last.** Skill text only.
- **A precise overlap check.** It is conservative: two globs whose literal prefixes nest are rejected even when disjoint.

## MAST failure modes addressed
- FM-1.2 Disobey role specification: a lane cannot edit outside its role's files.
- FM-2.3 Task derailment: off-scope work is blocked at the tool call and again at completion.
- FM-2.4 Information withholding: the block message routes the need to the lead instead of a silent edit.

## Evidence
teams-lab (`docs/research/teams-lab-results.md`):
- T1: each lane edited only its file; the lead implemented nothing.
- T1b: `PreToolUse` carries `agent_type` = teammate name; the off-scope Edit was blocked. With Bash, the lane refrained on its own judgment, not because of the hook, which is why the `git status` backstop exists.
- T4b: ownership blocked `tests/test_counts.py` twice. In total 3 real blocks and 0 attempts to evade them.

## Validation
- In `-p` mode (and the Agent SDK) teammates are not spawned; a named subagent runs as a plain subagent. `claude plugin eval` therefore covers only the fallback, never the team mode.
- Team mode is covered by hook unit tests with synthetic payloads in the real format (`prototypes/teams-lab/logs/`) and by an interactive tmux harness or dogfooding in v1.1 (ADR-0009).
- **Layer (c) checklist run (2026-12-02, `docs/research/m2-lanes-interactive.md`).** Owners were registered from the spawns; an off-scope Edit and an unowned Write (`notes.md`) were both blocked at `PreToolUse`, so the `TaskCompleted` backstop was not needed; there were 0 Bash attempts; both teammates shut down with one final message each. `[IMPL]` without a fresh `/verify` was not exercised (the lead verified first) and stays covered by hook tests. Agent teams were enabled only through the project settings' `env` key: a `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1` shell prefix did not reach the daemon-launched session (ADR-0008 §7).
- **Fallback ownership (decided in M2):** without teams, `agent_type` is the subagent type (e.g. `general-purpose`, `workflow-subagent`), not a lane name, so the Edit/Write gate cannot tell lanes apart. The workflow carrier therefore checks ownership per lane worktree at merge time (Decision 2). It is covered by hook unit tests with real git worktrees in temporary repos (`test_lanes.py`), a Node test of `lanes.js` with a stubbed `agent()`, and the `lanes-mechanics` eval.
- **The eval harness allows hook-made worktrees.** Its generated sandbox settings (kept temp dir of the first `lanes-mechanics` run) allow writes under the workspace and deny only `.eval-artifacts` inside it, so the workspace's `.git/` and `.claude/worktrees/` are writable. Hooks run outside the sandbox anyway ("The sandbox covers shell commands only. Claude's file tools, MCP servers, and hooks [run outside it]", code.claude.com/docs/en/sandboxing). The first run already showed the launch hook running git in the harness. `TMPDIR` is not writable there, which is why Apple's git prints `xcrun` cache warnings to stderr.
- **Protected paths (resolved).** `.claude/` is a protected directory for the file tools (denied in `dontAsk`, the eval's mode), with a documented exception for "Claude's own git worktrees under `.claude/worktrees/`". It was not documented whether the exception covers hook-made worktrees. The second `lanes-mechanics` run settled it: both lanes edited their files inside `.claude/worktrees/map-*` in `dontAsk`, and both were applied. The fallback plan, a repo-root directory of their own, was not needed.
- **Orphaned `isolation: worktree` worktrees, again.** In the M2 sandbox spike (`docs/research/m2-sandbox-spike.md`), the worktree agent that committed left its worktree and branch behind, while the one with no changes was removed automatically. That is the same as teams-lab T5, and it is why the hook creates and removes the lane worktrees itself.

## Consequences
- Cost: one teammate per lane plus the lead; only worth it for parallelizable work (SCOPE.md §3.1).
- Known gap: between a Bash write and `TaskCompleted`, an off-scope change exists in the tree; the backstop catches it late, not early.
- **Known gap (team mode): the backstop cannot attribute a change.** In a shared tree, `git status` does not say which lane changed a file. The backstop rejects any changed file that belongs to **no** lane, but a Bash write by lane A into a file owned by lane B looks like B's work. The Edit/Write gate blocks that route; Bash is only caught by review. The workflow carrier does not have this gap, because each lane's changes are its own commit.
- Ownership patterns are repo-relative paths: an exact file, a directory ending in `/` (everything below it), or an `fnmatch` glob, where `*` also matches `/`. Two scopes overlap when a pattern matches the other (or is a prefix of it), or when one tracked file matches both. The check is conservative: it may reject two globs that a human would call disjoint.
- Without `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS`: degrade to the workflow form above (M2).
- The workflow form needs a committed base: the lead commits or stashes first. Lanes see `base_sha`, not uncommitted work.
- Known gap (workflow mode): a lane could write into **another lane's** worktree. Its change is then committed as that lane's and checked against that lane's scope, like the team-mode attribution gap above. A write into the main tree is caught (nothing is applied).
- Pending from SCOPE.md §4: idle cost of live teammates and `/resume` (ADR-0008 §3b).
