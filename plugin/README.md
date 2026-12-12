# multi-agent-patterns

Seven research-backed multi-agent patterns for Claude Code, where each pattern's rules are enforced by
hooks and workflow code instead of only being written in prompts: a fresh verifier whose PASS is bound to
the diff, parallel lanes with hook-enforced file ownership, best of N judged by hidden cases, a blind
council vote that a hook recounts, specialist reviewers, verbatim handoffs, and a super-team loop that
composes them. A recommender suggests a pattern, or a single agent by default, and a pattern runs only
when you name it.

Full documentation, design records and measured results: <https://github.com/f3r21/multi-agent-patterns>.

## Install

```text
/plugin install multi-agent-patterns --marketplace f3r21/multi-agent-patterns
```

Or from your shell: `claude plugin marketplace add f3r21/multi-agent-patterns`, then
`claude plugin install multi-agent-patterns@f3r21-agents`.

## Requirements

- Claude Code 2.1.333 or later, on **macOS or Linux** (Windows is not supported).
- `git` and Python 3.8 or later as `python3` on `PATH`. The hooks use the Python standard library only.
- Every pattern except the council runs only inside a git repository, because its guarantees are bound to
  the git diff.
- Agent-team patterns (lanes with teammates, super team) also need `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1`.

## Commands

| Command | What it does |
|---|---|
| `/multi-agent-patterns:multi-agent-patterns` | Recommends a pattern or a single agent; launches nothing |
| `/multi-agent-patterns:build-verify` | Builds a change; "done" needs a fresh verifier's PASS for the current diff |
| `/multi-agent-patterns:verify` | One fresh verification of the current diff |
| `/multi-agent-patterns:review` | Security, simplicity and edge-case reviewers; each finding checked by a verifier |
| `/multi-agent-patterns:parallel-lanes`, `lanes` | Parallel lanes, one git worktree per lane, disjoint file ownership |
| `/multi-agent-patterns:best-of-n-pattern`, `best-of-n` | N candidates scored by hidden cases; only the winner is applied |
| `/multi-agent-patterns:council` | Blind ranked vote between 2 to 5 seats |
| `/multi-agent-patterns:super-team` | Council, lanes, verifier and review in a capped loop |

## What the plugin does on your machine

- **Hooks run on every session** (`SessionStart`, `SessionEnd`, `UserPromptSubmit`, `UserPromptExpansion`,
  `PreToolUse`, `PostToolUse`, `TaskCreated`, `TaskCompleted`). Outside an active pattern run every gate
  exits at once and blocks nothing. At session start one short line is added to the context, pointing the
  model at the recommender for multi-file, review or risky work (turn it off with `routing_hint`).
- **Commands it runs:** `git` (status, diff, rev-parse, worktree, commit inside its own worktrees) and `ps`
  (to find a forked session's parent). It reads your Claude Code settings files to check whether the
  sandbox protects the run's state.
- **Files it writes in your project:** `.team/` (run state, verdicts, history; it carries its own
  `.gitignore`), git worktrees under `.claude/worktrees/` while lanes or best of N run (removed afterwards),
  and nothing else: a super-team run's `COORDINATOR.md` report stays under `.team/runs/artifacts/<run_id>/`.
- **Network:** the hooks make no network calls and send no telemetry. Pattern agents are ordinary Claude Code
  subagents and use your Claude Code session.

## Options

Set these in `/config`: `routing_hint` (the session-start line, on by default), `sandbox_check` (`warn` or
`strict`), `max_rounds` (verify rounds before escalating, default 3) and `ttl_hours` (when a crashed run stops
counting, default 12). The last two are frozen into each run when it starts.

To remove the plugin, uninstall it and delete `.team/` from your projects.

## License

MIT
