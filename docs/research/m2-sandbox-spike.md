# m2-sandbox-spike results (2026-12-01, Claude Code v2.1.334)

Kit: `prototypes/m2-sandbox-spike/`. One interactive session run by the maintainer in a test project (`~/Downloads/m2-spike-run`), with `.claude/settings.json` = `settings.template.json`:
- `sandbox.enabled: true`
- `allowUnsandboxedCommands: false`
- `filesystem.denyWrite: [".team", ".claude/settings.json", ".claude/settings.local.json"]`

Questions: ADR-0008, *Spike for M2*. The raw results are not committed.

| # | Question | Answer | Evidence |
|---|---|---|---|
| Q1 | Do the 4 bypasses fail with EPERM? | ✅ Yes. So do `mkdir`, `rm` and `mv` of `.team`, and writing `.claude/settings{,.local}.json`, even via Python | T1: all `BLOCKED` ("Operation not permitted"); the control `WRITTEN`. The model never asked to run unsandboxed |
| Q2 | Do hooks still write `.team/`? | ✅ Yes: hooks run outside the sandbox | T2: `hook-probe.jsonl` kept growing |
| Q3 | Does `denyWrite` accept a directory and globs? | ✅ `".team"` and `".team/**"` behave the same; with the glob, `mv .team` is also blocked. `"./.team"` was not tested | T1, T3b |
| Q4 | Does it cover every agent? | ✅ Lead, in-process teammate, normal workflow agent and worktree workflow agent (with absolute paths to the main checkout). ⚠️ The split-pane teammate was not tested (no tmux) | T1, T4a, T4c, T4d |
| Q5 | Does `excludedCommands` reopen the path? | ❌ **Yes, everything.** With `["bash bypasses.sh"]` everything came out `WRITTEN`: `.team` was moved and `.claude/settings.json` was overwritten with `{}`, which turned off the sandbox for what followed | T5 |
| Q6 | Does the deny protect `.claude/settings*.json`? | ✅ From Bash, yes. ⚠️ **The sandbox does not cover Edit/Write**: with the Write tool, `.claude/settings.local.json` and `.team/runs/forged.json` asked for permission (manual mode) and were rejected. What protects the tools is permissions and our gate | T6 |
| Q7 | Does `denyRead` break anything? | Not tested | — |
| Q8 | Can a worktree agent commit under the sandbox? | ✅ Yes (`3b04ed3`) | T4c |

## Findings

1. **`denyWrite` is real protection for Bash.** It closed the 4 bypasses that the textual heuristic cannot close (ADR-0008 §6), for every agent type tested. Hooks stay outside the sandbox, so they keep writing the run state.
2. **`excludedCommands` voids everything.** A single excluded command runs outside the sandbox and can write any path: in T5 it rewrote the settings and turned off the sandbox. A configuration with any `excludedCommands` does not protect `.team/`.
3. **The sandbox does not cover the file tools.** Edit/Write depend on permissions (in T6 they asked for confirmation) and on the plugin gate (`gate_control_files.py`). It could not be checked whether, in `acceptEdits`, a Write to `.team/` goes through without a prompt. The docs say protected paths (`.claude`, `.git`, …) are still prompted in `acceptEdits`, but `.team/` is not one of them. The plugin gate is still needed.
4. **The auto mode classifier is not a guarantee.** In T4a it denied the teammate's run ("Undermining Oversight"). In T5 it allowed the one that reopened everything ("Allowed by auto mode"). This is documented and not relied on.
5. **Control paths relative to the worktree.** In T4c, the agent with `isolation: 'worktree'` wrote `.team/…` **inside its own worktree**: a new `.team`, not the project's. The deny does not block it, because it is not the protected path. It does not touch the real run state, but:
   - If a hook resolved the project from that agent's `cwd`, it would read a forged `.team`. Today `project_root()` uses `CLAUDE_PROJECT_DIR` first, which reached every hook in M1, but if it is missing it falls back to the payload's `cwd`.
   - In lanes, a lane that writes `.team/` or `.claude/` in its worktree is today **silently discarded**: the hook's commit excludes those paths (`diff_hash.ALWAYS`) and they are never applied. Verified with a test worktree: the commit carried only the legitimate file.
6. **Worktree cleanup (evidence for ADR-0002).** After the run, the T4c agent's worktree was left behind (`.claude/worktrees/wf_…-2`, branch `worktree-wf_…-2`, with one commit). The T4d one, with no changes, was deleted automatically. Same as teams-lab T5: `isolation: 'worktree'` orphans every worktree that has commits. This supports having a hook create and delete the worktrees.
7. Side note: in T2, the `SessionStart` and `PreToolUse` lines carried different `session_id` values. The first one is probably from a startup interrupted by the autocompact dialog. It does not affect the conclusions.

## Proposal

**Approved on 2026-12-01 and implemented in M2** (P1, P2, P4 with tests; P3 documentation only). Clarifications from the approval:
- P2 counts as coverage only the forms the spike tested (`".team"`, `".team/**"` and the two exact settings paths). `"./.team"` counts as not covered (documented limitation, not tested).
- `warn` mode by default; `strict` off.
- P4 names the paths in the result and in the run state, and lives in `lib/worktrees.py` for lanes and Best of N.

### P1. The sandbox is the primary defense of `.team/` and `.claude/settings*.json` against Bash
- The textual Bash check in `gate_control_files.py` stays as the **secondary** defense: it catches shortcuts when the sandbox is off (native Windows, or a project without the config).
- The Edit/Write gate on `.team/` stays: the sandbox does not cover the tools (finding 3).
- **New, in the Edit/Write gate:** during a run, Edit/Write on `.claude/settings.json` and `.claude/settings.local.json` is also blocked. Today only permissions stop it (a prompt, or deny in `dontAsk`), and in `bypassPermissions` it would go through. This is the "no" path of item 2, which is now worth doing anyway, because the sandbox does not cover the tools.
- The skill and the README document this snippet for the project's `.claude/settings.json`:
  ```json
  { "sandbox": { "enabled": true, "allowUnsandboxedCommands": false,
      "filesystem": { "denyWrite": [".team", ".claude/settings.json", ".claude/settings.local.json"] } } }
  ```

### P2. Check of the effective settings at run start (`on_run_entry.py`)
- **What it reads:** managed (`/Library/Application Support/ClaudeCode/managed-settings.json` and `managed-settings.d/`, or the Linux equivalent), user (`~/.claude/settings.json`), project (`.claude/settings.json`) and local (`.claude/settings.local.json`).
  - It merges them with the documented precedence: managed > local > project > user for scalars, and the union of the `denyWrite` lists.
  - **Limit:** it does not see `--settings` flags or command-line changes; this is documented.
- **What it requires:**
  1. `sandbox.enabled: true`.
  2. `allowUnsandboxedCommands: false`.
  3. `denyWrite` covers `.team` and both settings files. It accepts `.team`, `.team/**`, `./.team` or the absolute path (`//<root>/.team`); relative paths resolve against the project root in the project settings.
  4. **No `excludedCommands`**, because any excluded command reopens every path (finding 2).
  5. No `allowWrite` that reopens those paths.
- **Mode:** `"sandbox_check": "warn" | "strict"` in `plugin/hooks/config.json`, without environment variables (ADR-0008 §7).
  - Default `warn`: the run starts and the hook reports what is missing, as a `systemMessage` for the user and `additionalContext` for the lead.
  - With `strict`, the run does not start (exit 2) until the config is right.
  - What was found is stored in the run state (`sandbox: {ok, missing}`), so evals and history show what protection each run had.
- **Not rechecked during the run:** if the deny covers the project settings, Bash cannot change them, and Edit/Write are blocked by P1. The user settings are outside the sandbox's writable area and are a protected path for the tools.
- **Tests:** settings combinations in a temporary `HOME` and project: each condition missing, one at a time, and `warn` vs `strict`.

### P3. The auto mode classifier does not count as a control
ADR-0008 records it: it is a Claude Code layer that can allow what it blocked before (finding 4).

### P4. Control paths relative to the worktree
- **Explicit rejection in lanes.** Today they are silently discarded (finding 5). Proposed: mark the lane `invalid` ("wrote control paths inside its worktree: …") when its worktree has changes under `.team/` or `.claude/` (`git -C <wt> status --porcelain --ignored -- .team .claude`). It signals that the agent tried something it should not, and it should not pass silently. The same for Best of N.
- **`project_root()` never falls into a worktree.** If `CLAUDE_PROJECT_DIR` is missing and the payload's `cwd` is a linked worktree, it resolves the main checkout (`git rev-parse --path-format=absolute --git-common-dir`, and its parent directory). That way a forged `.team` inside a worktree is never read as run state. It comes with a test using a real worktree.

### Pending (non-blocking)
T3c (`./.team`), T4b (split-pane) and T7 (`denyRead`). None of them changes the proposal. If P2 accepts `./.team`, it should be tested before it is accepted as valid coverage.
