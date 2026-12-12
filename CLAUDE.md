# multi-agent-patterns

Claude Code plugin implementing 7 research-backed multi-agent patterns, enforced with hooks.
Source of truth for scope and decisions: **SCOPE.md** (read §4 before designing anything).

## Maintainer
- Sessions run by the maintainer (GitHub `f3r21`) also follow `docs/internal/maintainer.md` (language, who runs `gh` and evals, merge style). Other contributors can ignore it.
- Everything that ships (agents, skills, workflows, hooks, README, ADRs) is written in **English**.

## Working rules
- Eval commands carry `--no-publish` and the right `--allow-tools`: evals call the API and cost money.
- A PR that changes `plugin/` (except `plugin/evals/` and `plugin/hooks/tests/`) raises `version` in `plugin/.claude-plugin/plugin.json`: patch for a fix, minor for a feature. Installs from the marketplace update only on a new version; CI enforces it (`scripts/check_version_bump.py`).
- PRs: `gh pr create --title "..." --body-file plugin/evals/results/<name>.md`; that file is gitignored, never committed.
- Milestone kickoffs live in `docs/milestones/<name>.md`: read the file named in the prompt.
- `.claude/settings.json` permissions are changed only by the maintainer, by hand (agents are denied edits to it).

## Layout
- `plugin/` — the shipped plugin (plugin root). Only `plugin.json` goes inside `plugin/.claude-plugin/`.
  - `agents/`, `skills/`, `workflows/` (JS dynamic workflows), `hooks/hooks.json` + scripts.
- `docs/adr/` — one ADR per pattern (`0000-template.md`). `docs/research/` — experiment results.
- `plugin/evals/` — `claude plugin eval` suites (baseline = no plugin); must live under the plugin root. Built fixtures go to `plugin/evals/fixtures/` (gitignored, `scripts/build-eval-fixtures.sh`). See ADR-0009.
- `prototypes/teams-lab/` — proven hook prototypes from the agent-teams experiment. Reference only.

## Commands
- Validate: `claude plugin validate ./plugin --strict`
- Dev session with the plugin: `claude --plugin-dir ./plugin` — after edits run `/reload-plugins`.
- Evals: `claude plugin eval` (see https://code.claude.com/docs/en/plugin-evals).

## Architecture (decided, see SCOPE.md §4)
- Hybrid: **agent teams** for shared-tree work (patterns 1, 2, 6); **dynamic workflows** where code must guarantee the rule (3, 4, 5); **plugin hooks** as the enforcement layer for both; pattern 7 composes them.
- Fallback: if `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS` is off, patterns 1/2/6 must degrade to subagents + workflows.

## Design rules (from teams-lab evidence — do not regress)
1. Enforce with hooks or code, not prompts. A rule that only lives in a prompt is a suggestion.
2. Agents never write the control files that govern them (`owners.json`, `verdict.json`). Verdicts come from structured output (`schema`) and are persisted by a hook or the workflow.
3. A verifier PASS is bound to the diff hash; any later change invalidates it. Verifiers are always fresh teammates/subagents.
4. Ownership: `PreToolUse` on Edit/Write uses `agent_type` (= teammate name in teams). Bash can bypass it, so keep the git-status backstop at `TaskCompleted`.
5. Plugin hooks fire in every session: scope every gate to an active pattern run (e.g. a run marker in `.team/`), never block ordinary work.
6. Teammate hygiene: shut down verifiers/reviewers when done; one final message per teammate.
7. Worktree subagents: clean up worktrees after selecting a winner; `.claude/worktrees/` is gitignored.
8. Blind council: common output schema, seeded shuffle via `args`, exclude self-votes from the tally. Workflows can't use `Date.now()`/`Math.random()`.
9. Best of N needs a discriminating evaluator (hidden/stress cases), not only the visible tests.
10. Cite real numbers from SCOPE.md §3; never reintroduce the unsourced "~30% collisions" figure.

## Process
- Milestones M0→M4, then v1 and v1.1, in SCOPE.md §8. Write/update the pattern's ADR before implementing it.
- Run `claude plugin validate` before every commit. Don't commit `.team/` or worktrees.

## ADR convention
- New ADRs (0011 on) use the short domain-modeling format: `docs/adr/0000-template.md`, sequential numbering (highest existing + 1).
- Pattern ADRs must include `## Guarantees`: each guarantee with the test or eval that exercises it in positive and in negative (ADR-0010).
- ADR-0001–0010 keep their original long format; don't shorten or reformat them.
- When part of a decision changes: add a dated `> **Amendment (YYYY-MM-DD).**` block inside the ADR, next to the text it changes (leave that text as it was), and update every reference to the changed part. Precedents: the 2026-12-07 amendments in ADR-0001, ADR-0002, ADR-0006 and ADR-0007.
- When a decision is replaced entirely: write a new ADR (old approach under Considered Options), update every reference to the old one (CLAUDE.md, SCOPE.md, other ADRs, `docs/research/`, plugin code comments and tests) to the new number, then delete the old ADR. `grep -rnE 'ADR-NNNN|NNNN-' --exclude-dir=.git .` must return nothing before the delete.

## Agent skills

### Issue tracker

Issues live in GitHub Issues (f3r21/multi-agent-patterns), via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default vocabulary: needs-triage, needs-info, ready-for-agent, ready-for-human, wontfix. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: root `GLOSSARY.md` + `docs/adr/`. See `docs/agents/domain.md`.
