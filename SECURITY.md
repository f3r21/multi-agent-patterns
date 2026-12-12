# Security policy

## Supported versions

Only the latest released version of the plugin receives fixes. Update with
`claude plugin update multi-agent-patterns@f3r21-agents`.

## Reporting a vulnerability

Please report it privately through GitHub:
[Report a vulnerability](https://github.com/f3r21/multi-agent-patterns/security/advisories/new). Do not open a
public issue. Include the version, the steps to reproduce and the impact. You will get an answer within 7 days.

## What the plugin does on your machine

Its hooks run in every Claude Code session, are plain Python (standard library only) and make no network
calls. They run `git` and `ps`, read your Claude Code settings files, and write run state to `.team/` in your
project, plus git worktrees under `.claude/worktrees/` while some patterns run. The full list is in
[plugin/README.md](plugin/README.md).

The hooks enforce pattern rules against a cooperating model; they are not a security boundary. An agent with
Bash can write files a hook does not see. The real protection for a run's control files is Claude Code's
sandbox (`sandbox.filesystem.denyWrite`); the plugin warns at run start when it is missing
([ADR-0008](docs/adr/0008-run-scoped-hooks.md)).
