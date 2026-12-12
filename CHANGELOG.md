# Changelog

All notable changes to the `multi-agent-patterns` plugin. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/). Each version here is the `version` in
`plugin/.claude-plugin/plugin.json`; CI requires an entry for every new version.

## [0.2.1] - 2026-12-12

### Fixed
- Parallel lanes and super-team end the run right after sending the shutdown requests. In the release smoke
  test the lead of both lanes cases waited for shutdown confirmations that never arrived in a background
  session, so the run stayed active after a verifier PASS.

## [0.2.0] - 2026-12-12

### Added
- User options in `/config`: `routing_hint` (the session-start line), `sandbox_check` (`warn` or `strict`),
  `max_rounds` and `ttl_hours`. The last two are frozen into each run when it starts.
- `hash_exclude` also skips non-source build caches of other ecosystems (`.venv/`, `.tox/`, `.gradle/`,
  `.next/`, `.turbo/`, `.nyc_output/`, `.dart_tool/`, `zig-cache/`, `*.class`, `*.o`).

## [0.1.1] - 2026-12-12

### Fixed
- Every pattern except the council is refused outside a git work tree. There the diff hash never changed,
  so a verifier PASS survived later edits.
- `.team/` carries its own `.gitignore`, so run state never shows in a project's `git status`.

### Added
- Plugin README, icon, display name, keywords, `engines` (Claude Code 2.1.333 or later) and listing links.
  macOS and Linux only.

## [0.1.0] - 2026-12-11

### Added
- First public release through the `f3r21-agents` marketplace: seven patterns (builder + verifier, parallel
  lanes, best of N, blind council, specialist reviewers, verbatim handoff, super-team loop), the recommender
  and its confirmation gate, and the hook enforcement layer.

[0.2.1]: https://github.com/f3r21/multi-agent-patterns/compare/multi-agent-patterns--v0.2.0...multi-agent-patterns--v0.2.1
[0.2.0]: https://github.com/f3r21/multi-agent-patterns/compare/multi-agent-patterns--v0.1.1...multi-agent-patterns--v0.2.0
[0.1.1]: https://github.com/f3r21/multi-agent-patterns/compare/multi-agent-patterns--v0.1.0...multi-agent-patterns--v0.1.1
[0.1.0]: https://github.com/f3r21/multi-agent-patterns/releases/tag/multi-agent-patterns--v0.1.0
