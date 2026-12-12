# Maintainer preferences

These rules apply only to sessions run by the maintainer, Fernando Ramírez Arredondo (GitHub `f3r21`).
A contributor's session ignores this file and follows `CLAUDE.md`.

## Language
- Talk to Fernando in **Spanish**. Everything that ships (agents, skills, workflows, hooks, README, ADRs) is
  written in **English**.

## Who runs what
- Fernando runs `gh` and the evals himself. Every eval command you hand him carries `--no-publish` and the
  right `--allow-tools`.
- `.claude/settings.json` permissions are changed only by Fernando, by hand (agents are denied edits to it).
- Merge pull requests with `--merge`, never squash: docs cite commit SHAs.
- No assistant attribution lines (`Co-Authored-By`, `Claude-Session`, "Generated with Claude Code",
  "Requested by") in commits, pull requests or issues of this repository.

## Context
- The maintainer's own projects are the testbed (`arxiv-digest`, later others). Real-use results are judged
  under the pre-registered protocol in `docs/milestones/dogfooding.md`.
