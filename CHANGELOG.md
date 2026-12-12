# Changelog

All notable changes to the `multi-agent-patterns` plugin. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/). Each version here is the `version` in
`plugin/.claude-plugin/plugin.json`; CI requires an entry for every new version.

## [0.3.0] - 2026-12-12

Fixes from the release smoke test (`scripts/smoke.py`: 12 cases, every pattern on a JavaScript and a Go repo).

### Changed
- A super-team run's `COORDINATOR.md` stays under `.team/runs/artifacts/<run_id>/`; nothing is written at the
  project root any more. A root copy showed in `git status` and failed the project's own lint (`xo`).
  `run_ctl end` prints the report's path and text.
- Council proposals are labelled `P1`, `P2`, `P3`… instead of `A`, `B`, `C`, which were read as the
  question's own options. The `<decisions>` line names the winner's title.
- Every council seat votes, including one that could not propose, and a seat whose agent fails gets one
  fresh retry. Before, a lost seat left 2 proposals, which always tied and were decided by the seed.
- The council decision may be up to 1600 characters (was 1200; the prompt still asks for about 900), and the
  synthesizer writes dissent and open questions as plain text, one point per line. In the smoke test three of
  five decisions went over 1200, and every synthesizer's first attempt broke its JSON at the list fields.
- Review findings are stored with repo-relative paths, and findings that point at the same file within 3
  lines are grouped (counted, never dropped).

### Fixed
- Parallel lanes and super-team no longer leave the run open after the lanes are shut down: once every lane
  has been sent its shutdown request, a `Stop` hook refuses the lead's stop once and gives it the end
  command. The skills also say not to wait for the shutdown confirmations, which a background session may
  never receive.
- A review or council run that ends on its own now says so, instead of leaving the lead to look for a way
  to end it.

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

[0.3.0]: https://github.com/f3r21/multi-agent-patterns/compare/multi-agent-patterns--v0.2.0...multi-agent-patterns--v0.3.0
[0.2.0]: https://github.com/f3r21/multi-agent-patterns/compare/multi-agent-patterns--v0.1.1...multi-agent-patterns--v0.2.0
[0.1.1]: https://github.com/f3r21/multi-agent-patterns/compare/multi-agent-patterns--v0.1.0...multi-agent-patterns--v0.1.1
[0.1.0]: https://github.com/f3r21/multi-agent-patterns/releases/tag/multi-agent-patterns--v0.1.0
