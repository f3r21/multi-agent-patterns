# Contributing

Thanks for helping. This plugin's value is its guarantees, so changes are held to the rules that keep them:
a rule lives in a hook or in workflow code, never only in a prompt, and every guarantee is tested in positive
and in negative.

## Before you start

- Read [SCOPE.md](SCOPE.md) §4 and the decision record of the pattern you touch, in [docs/adr/](docs/adr).
  A change to a pattern's behaviour starts with an amendment to its ADR (see the ADR convention in
  [CLAUDE.md](CLAUDE.md)).
- For anything larger than a fix, open an issue first so we can agree on the approach.

## Development

Requirements: macOS or Linux, git, Python 3.9 or later, Node 20 (only for the workflow tests), and
Claude Code 2.1.333 or later.

```bash
claude plugin validate ./plugin --strict
python3 -m unittest discover -s plugin/hooks/tests
python3 -m unittest discover -s scripts/tests
claude --plugin-dir ./plugin        # a session with your working copy; /reload-plugins after edits
```

The hook tests need no API key. The end-to-end evals (`claude plugin eval`, [ADR-0009](docs/adr/0009-eval-harness.md))
call the API and cost money; always pass `--no-publish`.

## Before a release

Install the new version from the marketplace and run `python3 scripts/smoke.py start`, then
`python3 scripts/smoke.py check` once the background sessions finish. It runs each pattern in a JavaScript and a
Go repository and writes `~/smoke/report.md`. It calls the API, runs those projects' installs and tests on your
machine, and pushes nothing.

## Pull requests

- Keep one change per pull request, with tests for each guarantee it adds or changes.
- A change under `plugin/` (except `plugin/evals/` and `plugin/hooks/tests/`) raises `version` in
  `plugin/.claude-plugin/plugin.json` (patch for a fix, minor for a feature) and adds its entry to
  [CHANGELOG.md](CHANGELOG.md). CI checks both.
- Everything that ships (agents, skills, workflows, hooks, docs) is written in English.
- CI must pass: unit tests on Linux and macOS, and `claude plugin validate --strict`.

## Reporting problems

Bugs and ideas go to [GitHub Issues](https://github.com/f3r21/multi-agent-patterns/issues). Security issues
follow [SECURITY.md](SECURITY.md) instead. By taking part you agree to the
[Code of Conduct](CODE_OF_CONDUCT.md).
