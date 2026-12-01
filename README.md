# multi-agent-patterns

A Claude Code plugin with seven research-backed multi-agent patterns — Builder + Verifier, Parallel Lanes, Best of N, Blind Council, Specialist Reviewers, Verbatim Handoff and the Super Team Loop — **enforced with hooks, not just prompts**.

> Status: pre-alpha (M0). See [SCOPE.md](SCOPE.md) for goals, evidence and roadmap.

## Try it (development)

```bash
claude plugin validate ./plugin
claude --plugin-dir ./plugin
```

Agent-team based patterns need `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1` (set in `.claude/settings.json` of the project where you run them).
