# ADR-0008: Scope plugin hooks to an active pattern run

- **Status:** proposed
- **Date:** 2026-12-01
- **Pattern:** cross-cutting (enforcement layer for #1, #2, #6, #7)

## Context
Plugin hooks load in every session that has the plugin enabled. The gates proven in teams-lab (`prototypes/teams-lab/hooks/`) would block ordinary work if promoted as they are: `TaskCreated` would reject every task without `<original_task>`, and `TaskCompleted` would demand a verifier PASS for any `[IMPL]` task. CLAUDE.md rule 5 requires every gate to be scoped to an active pattern run. SCOPE.md §9 also asks how a hook knows which lane an agent belongs to.

Facts from the real payloads in `prototypes/teams-lab/logs/` (one session, Claude Code v2.1.333):
- Every event carries `session_id`, and it is **the same** for the lead, the teammates (`lane-a`, `verifier-4`, …) and workflow subagents (`agent_type: workflow-subagent`).
- `agent_type` is absent for the lead and carries the **teammate name** for teammates.
- `TaskCreated` has no creator field; `TaskCompleted` and `TeammateIdle` carry `teammate_name` and `team_name`.
- `PreToolUse(Agent)` carries the spawn's `name`, `subagent_type` and full `prompt`.
- No `Skill` tool call was logged (the lab matcher did not include it).

Facts from the M1 spike (`docs/research/m1-spike-results.md`, same version):
- A model-invoked skill fires `PreToolUse` with `tool_name: "Skill"` and `tool_input.skill` = the **namespaced** name (`<plugin>:<skill>`). A typed slash command does **not** go through `Skill`. It fires `UserPromptExpansion` with `command_name` (namespaced), `command_source: "plugin"`, `expansion_type: "slash_command"` and `command_args`.
- After `kill -9` no `SessionEnd` fires. The session is resumed, automatically by the daemon in the spike, with `SessionStart` `source: "resume"` and the **same** `session_id`.
- Shortly after startup the daemon forked the shell-launched session. A `SessionStart` with `source: "fork"` and a **new** `session_id` arrived with no parent-session field, and all later work used the forked id.
  - The parent is still recoverable: the fork process ran with `--fork-session --resume <projects>/<cwd>/<parent-id>.jsonl`, and the parent's transcript is the most recent other transcript for the same `cwd`.
  - The parent's `SessionEnd` (`reason: "other"`) arrived only after the fork had been killed and resumed.
- Shell env vars reached the shell-launched parent's hooks but not the daemon-launched fork's. `CLAUDE_PROJECT_DIR` and `CLAUDE_PLUGIN_ROOT` reached both.

## Decision
1. **Run key = `session_id`.** A session's current run lives in `.team/runs/<session_id>.json`:
   `{run_id, pattern, status: active|ended, started_at, owners: {}, pending_verify, verdict, iterations}`. `.team/` is gitignored.

   > **Amendment (2026-12-12).** "`.team/` is gitignored" held only in this repository and in projects that ignore it themselves; in any other project `.team/` showed as untracked, and `git add -A` (by the user or an agent) would commit the run state. The hooks now write `.team/.gitignore` (`*`) whenever they create `.team/` (`run_state.team_dir`), and never touch the project's own `.gitignore`. Pattern runs also need a git work tree: outside one, `diff_hash()` hashed nothing and returned the same value before and after any edit, so a verifier PASS survived later changes (ADR-0001). `on_run_entry.py` now refuses, with exit 2, every pattern but `council` (which hashes no diff and creates no worktree) when the project root is not inside a git work tree. Tests: `test_git_required.py`.
   - **Each run has its own `run_id`** = `<session_id>-<n>` (M2). When a session starts a new run, its previous run, which is no longer live, moves to `.team/runs/history/<run_id>@<session_id>.json` (a run still marked `active` but past its TTL is archived as `expired`). Consecutive runs in one session therefore never overwrite each other's verdict, review or iterations, and every gate still finds the live run by `session_id`.
2. **Start is deterministic and written by a hook** (CLAUDE.md rule 2). Two entry points, both needed (M1 spike Q1):
   - `PreToolUse` with matcher `Skill|Workflow`, when `tool_input.skill` or `tool_input.name` starts with `multi-agent-patterns:`.
   - `UserPromptExpansion` when `command_source` is `plugin` and `command_name` starts with `multi-agent-patterns:` (typed slash command; it never reaches `Skill`).

   Both call `run_ctl start`. No agent writes the marker.
   - **A plugin workflow is gated only when launched by name.** A `Workflow` call that resumes one (`resumeFromRunId`), or runs a copy of its script through `scriptPath` or `script`, carries no `tool_input.name`, so it would skip this entry point and the result hook. In run `wf_45c234f9-11e` that is how a resumed council returned a decision that no hook re-counted (ADR-0004, *Evidence*). `on_run_entry.py` therefore refuses, with exit 2 and "relaunch it by name", any such call whose script carries the `meta` name and description of a `plugin/workflows/*.js`, and any call by name with `resumeFromRunId`. This holds with or without an active run: a pattern script is never ordinary work. Any other workflow passes untouched. A copy with an edited description also passes: the check guards against drift, not tampering, like the Bash check in item 6.
   - **Confirmation gate (ADR-0011).** Outside an active run, a pattern `Workflow` or pattern `Skill` is refused unless the user's latest prompt names that pattern. The names it matched live as `prompt_named` in the session's file, which outside a run is an `idle` record: not live, never archived, replaced by the next `start`. Only `on_verdict.py` writes it.
3. **End:** a closing step of the pattern skill/workflow sets `status: ended`. `SessionEnd` also does when it fires, but it does **not** fire on a crash or kill, so the TTL is the real backstop. A marker older than a TTL (default 12 h) is ignored, so a crashed run fails open for ordinary work.
   - **3b. Resume and fork.**
     - A crash followed by resume keeps `session_id` (`SessionStart` `source: "resume"`), so the run survives with no action.
     - A fork (`source: "fork"`) gets a new `session_id` and its payload carries no parent id. Without action, a fork mid-run orphans the run and **every gate silently fails open**.
     - Mitigation: a `SessionStart` hook with source `fork` (and, defensively, `resume`) resolves the parent `session_id`:
       1. Preferred: the `--resume <…>/<parent-id>.jsonl` argument of the forked `claude` process.
       2. Fallback: the most recent transcript in the `transcript_path` directory (same `cwd`) other than the fork's own.

       If `.team/runs/<parent-id>.json` is `active`, the hook warns (stderr / `additionalContext`) and offers `run_ctl adopt <run_id>`. Adoption re-keys the run to the fork's `session_id` and marks the parent's entry `adopted_by`. The hook never re-links on its own.
     - If neither source resolves a parent, it falls back to listing `active` markers with the same `cwd`.
     - Not yet observed: a fork after a run has started, and `--continue`.
4. **Common guard.** Every gate starts with `run = active_run(payload)`. No active run for this `session_id` → exit 0 immediately. Inside a run, an unparseable payload or state file → exit 2 (fail closed).
5. **Ownership without an agent-written `owners.json`** (answers SCOPE.md §9 Q1). `PreToolUse(Agent)` reads `name` and the `<lane_scope>` block of the spawn prompt and records `owners[name]`. If the new scope overlaps an existing lane, exit 2, so disjointness is validated before the lane starts. The Edit/Write gate then looks up `owners[agent_type]`.
6. **Control files are protected.** In every session, not only during a run (ADR-0011: outside a run `.team/` holds the record of what the user's prompt named, and a self-written one would pass the confirmation gate), `PreToolUse` on Edit/Write blocks `.team/**` for every agent, the lead included. `PreToolUse(Bash)` blocks any command that mentions `.team` for **every** agent, the lead included: in single-agent mode the lead is the builder and could otherwise `echo` its own PASS. The other protected files (the settings files, the root `COORDINATOR.md`) and lane ownership stay scoped to a run.
   - The only exception is the lead running `run_ctl.py` with `end`, `adopt` or `status`, as one plain invocation with no shell operators (`;`, `&`, `|`, `>`, `<`, `` ` ``, `$(`).
   - Teammates (any payload with `agent_type`) may not run `run_ctl` at all, so a lane cannot end the run that gates it.
   - `run_ctl` has no subcommand that writes a verdict. Only `on_verdict.py` persists verdicts.
   - **The Bash check is textual and only a heuristic.** It is defence in depth against shortcuts, not against an adversarial agent. It matches the literal string `.team`, so any command that builds the path indirectly passes. Verified bypasses with an active run, all exit 0, kept as documented tests in `plugin/hooks/tests/test_control_files.py`:
     - `python3 -c "open('.'+'team/runs/S1.json','w')"`
     - `D=.te; cp … ${D}am/runs/S1.json`
     - `cd .t*m/runs && cp …`
     - `tee "$(echo LnRlYW0= | base64 -d)/runs/…"`

     No textual rule can close this gap, because a shell can compute any path. Verdict integrity therefore cannot rest on `.team/` being unreachable from Bash. What it rests on today: the diff-hash recheck (ADR-0001), and the journal cross-check at `TaskCompleted` (ADR-0001), which reads a file outside the project tree. The real protection for `.team/` is an OS-level deny (see *Hardening for M2*).
7. **No configuration through environment variables.**
   - Hooks get every path from the payload (`cwd`, `session_id`, `transcript_path`), `CLAUDE_PROJECT_DIR` or `CLAUDE_PLUGIN_ROOT`.
   - A variable exported in the user's shell does not reach hooks in daemon-launched sessions.
   - It does not reach Claude Code itself there either: in the M2 lanes checklist (`docs/research/m2-lanes-interactive.md`, finding (a)), `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1` as a shell prefix did not enable agent teams. The project settings' `env` key did. Setup instructions therefore use `env` in `.claude/settings.json`, never a shell prefix.
   - Any tunable value (TTL, `max_rounds`) lives in a plugin file or in the run state.
8. **Implementation notes (M1).**
   - **One script per event.** Hooks that match the same event run concurrently, so a single script per event keeps the order deterministic (for example, start the run, then record `pending_verify`). Every read-modify-write of a run file holds an `flock` and writes atomically (temp file + `os.replace`).
   - **`run_id` stays stable after an adopt**, which re-keys only the file. Before writing, adopt archives any past run of the fork's session. Since an adopted run then exists under two sessions (the parent's `adopted` entry and the fork's), history file names carry the session. Runs from M1 (`run_id` = `session_id`) are archived under that id and count as run 0.
   - **How the lead learns its `session_id`.** Bash does not expose the session id. The start hook and the fork hook inject the exact `run_ctl … --session <id>` command through `additionalContext`.
   - **Ownership is deferred to M2** (ADR-0002). M1 keeps `owners: {}` in the state, and the Edit/Write gate only protects `.team/**`.
   - **Tunables** (`ttl_hours`, `max_rounds`) live in `plugin/hooks/config.json`.

     > **Amendment (2026-12-12).** `config.json` lives in the installed copy, which every update replaces, so users could not tune it. `ttl_hours`, `max_rounds`, `sandbox_check` and `routing_hint` (the `SessionStart` rule, ADR-0011) are now `userConfig` options in `plugin.json`, set in `/config` and read by the hooks as `CLAUDE_PLUGIN_OPTION_<KEY>`; `config.json` keeps the defaults, and an unset or invalid value keeps them. `run_ctl.py` runs through Bash without those variables, so `ttl_hours` and `max_rounds` are frozen into each run at start (`run.settings`) and every reader uses `run_state.run_setting(run, key)`. `hash_exclude` stays in `config.json`; its defaults now also cover non-source build caches of other ecosystems (`.venv/`, `.tox/`, `.gradle/`, `.next/`, `.turbo/`, `.nyc_output/`, `.dart_tool/`, `zig-cache/`, `*.class`, `*.o`). Tests: `test_options.py`.
9. **Layout for M1:** `plugin/hooks/hooks.json`, `plugin/hooks/config.json`, `plugin/hooks/lib/run_state.py` (`guarded_run`, `start`, `update`, `end`, `adopt`, atomic writes), `plugin/hooks/lib/diff_hash.py`, `plugin/hooks/run_ctl.py`, and one script per event (see `plugin/hooks/README.md`). The gates are ported from `prototypes/teams-lab/hooks/`: `gate_handoff.py` (from `gate_task_created.py`) and `gate_task_completed.py`. `gate_ownership.py` waits for M2. Unit tests use synthetic payloads in the real format (ADR-0009, layer b).

## Hardening for M2 (known gaps)
- ~~**Back-to-back runs in one session share `run_id` and overwrite each other**~~ (observed in the M1 interactive test and in the pattern 5 mechanics eval, where a relaunched `/review` opened a new ephemeral run over the ended one). **Resolved in M2:** each run gets `<session_id>-<n>`, and `start` moves the previous run to `history/` (Decision §1). Tests: `plugin/hooks/tests/test_run_history.py`.
- **`.claude/` is outside the diff hash.** `diff_hash` ignores `.claude/`, so editing `.claude/settings*.json` during a run could disable hooks (`disableAllHooks`, or override them) without changing the hash. M2 should block Edit/Write and Bash writes to `.claude/settings*.json` during a run, or include those files in the hash. *M2 spike:* the sandbox deny blocks the Bash route. The Edit/Write route needs the gate (proposal above).
- **OS-level deny for `.team/` (proposed real protection; spike in M2).** The Claude Code Bash sandbox can deny writes to a path inside the project, which closes the textual gap of §6. The documentation (code.claude.com/docs/en/sandboxing, /settings, /permissions, /plugins/manifest-reference, /workflows, read 2026-12-01) says:
  - **The setting.** `sandbox.filesystem.denyWrite` blocks sandboxed commands from writing to specific paths. Writes inside the working directory are otherwise allowed. In project settings, relative paths resolve to the project root.
  - **Edit deny rules are not enough.** Permission rules such as `Edit(.team/**)` do not cover "a Python or Node script that opens files itself". Only the sandbox enforces at the OS level.
  - **Hooks keep write access.** "Command hooks … run with your full access", outside the sandbox, so the hooks can still write `.team/`.
  - **Every agent is covered.** Subagents use "the same sandbox configuration", and workflow agents get "the same permission checks and sandboxing as any other tool call". For in-process teammates, the docs say only that they run under the lead's allow/deny rules. Split-pane teammates are not documented.
  - **The escape hatch can be closed.** The model may retry a denied command with `dangerouslyDisableSandbox` unless `allowUnsandboxedCommands: false` is set. `excludedCommands` runs outside the sandbox, and the docs do not say that setting disables it.
  - **Limits.** The sandbox is off by default. It runs on macOS, Linux and WSL2, not on native Windows.
  - **A plugin cannot ship these settings.** The manifest has no settings, sandbox or permissions key, so the config has to live in the project's `.claude/settings.json`, or in managed settings.
  - Supporting evidence: the sandbox of the session that built M1 already denies writes inside the working directory (`denyWithinAllow` on `.claude/settings.json`).

  **Spike for M2.** In a project with `sandbox.enabled: true`, `allowUnsandboxedCommands: false` and `sandbox.filesystem.denyWrite: [".team"]`:
  1. Rerun the four bypasses from §6. Each should fail with EPERM.
  2. Confirm that the hooks still write `.team/runs/`.
  3. Confirm that `denyWrite` takes a directory, and whether it accepts globs.
  4. Check the same with in-process teammates, split-pane teammates and workflow agents.
  5. Check whether `excludedCommands` can reopen the path.

  If the spike holds, `on_run_entry.py` reads the effective project settings at start. It warns, or refuses in a strict mode, when the deny is missing. The `build-verify` skill documents the settings snippet.

  **Spike result (M2, v2.1.334, `docs/research/m2-sandbox-spike.md`): it holds for Bash.**
  - The four bypasses, `mkdir`/`rm`/`mv` of `.team` and writes to `.claude/settings{,.local}.json` (Python included) all failed with EPERM, for the lead, an in-process teammate, a workflow agent and a worktree agent writing absolute paths. Hooks kept writing `.team/`. `".team"` and `".team/**"` behave the same.
  - Three limits:
    - **Any `excludedCommands` entry reopens every path.** In the spike it overwrote `.claude/settings.json` and turned the sandbox off.
    - **The sandbox does not cover Edit/Write.** Those calls only went through permissions (prompted) and the plugin gate.
    - **The auto-mode classifier blocked a probe once and allowed a worse one later**, so it is not a control.
  - Not tested: split-pane teammates, `./.team`, `denyRead`.
  - **Implemented in M2 (approved 2026-12-01):**
    - The sandbox becomes the primary defence of `.team/` and `.claude/settings*.json` against Bash. The textual check stays as a secondary one. The Edit/Write gate also blocks `.claude/settings*.json` during a run.
    - `on_run_entry.py` checks the effective settings at start: sandbox on, unsandboxed retries off, the deny covering `.team` and both settings files, no `excludedCommands`. It warns by default and refuses in a `strict` mode set in `config.json`.
    - Control paths written inside a lane's worktree reject that lane instead of being dropped silently.
    - `project_root()` never resolves to a linked worktree.
  - **Coverage forms.** Only the forms the spike tested count: `".team"` or `".team/**"`, and the exact paths `.claude/settings.json` and `.claude/settings.local.json`, in the project or local settings. `"./.team"`, absolute paths, other globs and user-scope entries are reported as not covering. This is a known limitation, not a finding that they fail.
  - **Mode.** `"sandbox_check": "warn"` by default in `plugin/hooks/config.json`, so evals and existing users are not blocked. The warning is a `systemMessage` for the user, never `additionalContext`, so it does not steer the agent. With `"strict"`, an unprotected run does not start. Each run records `sandbox: {ok, missing, mode}`.
  - **The auto-mode classifier is not a control.** In the spike it blocked a teammate's probe as "Undermining Oversight", then allowed the `excludedCommands` probe that rewrote the settings. Nothing in this plugin relies on it.
- **The journal check does not bind the diff.** `TaskCompleted` confirms that the stored PASS is the latest verifier result in the workflow journal (ADR-0001), which is outside the project tree. A Bash-forged PASS with no verifier run behind it fails. Two gaps remain:
  - The journal does not record the diff, so an agent that edits after a real PASS and also forges `diff_sha` in `.team/` still passes.
  - Without the sandbox, `~/.claude/projects/` is writable too.

  M2 option: have the `PreToolUse(Workflow)` hook inject `diff_sha` into the workflow `args` (`updatedInput`, support for the Workflow tool to be confirmed), so that the verifier's result in the journal carries it.
- **Pre-run forgery.** Outside a run, no gate protects `.team/`, so an agent could plant `.team/runs/<session_id>.json` before the run starts. This needs the session id, which is exposed only after `start`. `start` refuses when an active marker already exists, which makes the forgery visible instead of silent.

## Enforcement
This ADR is the enforcement layer itself. What agents can write: their own files inside their lane. What they cannot: `.team/runs/*` (hook-only), their verdict (hook-persisted), their ownership (derived from the spawn).

## MAST failure modes addressed
- FM-1.2 Disobey role specification: role boundaries (lane scope, read-only verifier) are enforced at the tool call.
- FM-3.2 No or incomplete verification: completion gates cannot be skipped inside a run.
- Indirectly all modes covered by ADRs 0001, 0002 and 0006, which depend on these gates being active exactly when a run is.

## Evidence
- teams-lab payloads (above) show the shared `session_id` and the `agent_type` = teammate-name mapping.
- T1/T1b/T2/T4b/T4c show the gates work once active; the open question was only scoping.

## M1 spike (done, `docs/research/m1-spike-results.md`)
- Skill: yes, via `tool_input.skill` (namespaced); typed commands go through `UserPromptExpansion` instead → Decision §2.
- Killed session + resume: same `session_id`, no `SessionEnd`. Forks get a new id; the parent is not in the payload but is recoverable → Decision §3, §3b.
- Background workflow result: `UserPromptSubmit` with `<task-notification>` → ADR-0001.

## Consequences
- Ordinary sessions pay only a file-existence check per hook call.
- A run that starts without the plugin's skill/workflow (e.g. a hand-built team) has no gates. That is by design: patterns are opt-in.
- In fallback mode (no agent teams), `agent_type` is a subagent type, not a lane name, so ownership needs the workflow form decided in M2 (ADR-0002).
- Consecutive runs in one session are supported, each with its own `run_id` and a history entry. Two **simultaneous** runs in one session are not: `start` refuses while one is active.
