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
- All gates are no-ops outside an active run (ADR-0008).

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
- Team mode is covered by hook unit tests with synthetic payloads in the real format (`prototypes/teams-lab/logs/`) and by an interactive tmux harness or dogfooding in M4 (ADR-0009).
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
