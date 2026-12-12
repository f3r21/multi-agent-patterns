# multi-agent-patterns

[![tests](https://github.com/f3r21/multi-agent-patterns/actions/workflows/tests.yml/badge.svg)](https://github.com/f3r21/multi-agent-patterns/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

A [Claude Code](https://code.claude.com) plugin with seven research-backed multi-agent patterns, where
each pattern's rules are **enforced by hooks and code, not just written in prompts**.

> **Status: pre-alpha (v0.3.0), v1 paused.** All seven patterns are implemented and their mechanics
> pass end-to-end evals, but **no pattern has shown a measured quality gain over a single agent yet**.
> See [Status and results](#status-and-results) for the numbers.

## Why hooks, not prompts

A rule that only lives in a prompt is a suggestion. In an early experiment with Claude Code agent
teams ([teams-lab results](docs/research/teams-lab-results.md)), prompt-only rules failed in specific ways:

- A blind vote between models was only as blind as the lead's paraphrase; it kept recognizable details.
- A lane told to stay in its files did so with Bash only on the model's own judgment, not because anything stopped it.
- Worktrees from parallel attempts were left orphaned and had to be deleted by hand.

So this plugin moves every rule it can into hooks and workflow code:

| Rule | How it is enforced |
|---|---|
| A change counts as done only after a **fresh** verifier says PASS | `TaskCompleted` gate; the PASS is **bound to the diff hash**, so any later edit invalidates it |
| Parallel lanes own **disjoint files** | `PreToolUse` gate on Edit/Write by teammate name, plus a `git status` backstop at `TaskCompleted` (Bash can bypass the first) |
| Agents never write the files that govern them | Verdicts come from structured output (`schema`) and are persisted by a hook; agent writes to the run state are blocked |
| The council vote is **blind** | Workflow code: common output schema, seeded shuffle, self-votes excluded; a hook re-counts the ballots before recording the decision |
| Handoffs keep the **original task and decisions verbatim** | `PreToolUse` / `TaskCreated` gate rejects a handoff without `<original_task>` and `<decisions>` |
| Hooks never get in the way of ordinary work | Every gate is a no-op unless the session has an active pattern run, which has a TTL |

The full table of hook events is in [plugin/hooks/README.md](plugin/hooks/README.md).

## The seven patterns

| # | Pattern | Mechanism | Decision record |
|---|---|---|---|
| 1 | Builder + Verifier | Fresh read-only verifier each round; PASS bound to the diff hash | [ADR-0001](docs/adr/0001-builder-verifier.md) |
| 2 | Parallel Lanes | Agent team (or lanes workflow with one git worktree per lane) with hook-enforced file ownership | [ADR-0002](docs/adr/0002-parallel-lanes.md) |
| 3 | Best of N | N candidates in worktrees, scored by hidden/generated cases; only the winner's frozen commit is applied | [ADR-0003](docs/adr/0003-best-of-n.md) |
| 4 | Blind Council | 2–5 seats with different models and stances; anonymous ranked vote (Borda), recounted by a hook | [ADR-0004](docs/adr/0004-blind-council.md) |
| 5 | Specialist Reviewers | Security, simplicity and edge-case reviewers; a fresh verifier checks each finding | [ADR-0005](docs/adr/0005-specialist-reviewers.md) |
| 6 | Verbatim Handoff | `<original_task>` + `<decisions>` required in every handoff | [ADR-0006](docs/adr/0006-verbatim-decisions.md) |
| 7 | Super Team Loop | Council → lanes → verifier → review, looped up to a cap; writes `COORDINATOR.md` | [ADR-0007](docs/adr/0007-super-team-loop.md) |

A recommender skill (`multi-agent-patterns`) suggests a pattern, or **single agent by default**, and a
confirmation gate makes sure a pattern only runs when the user asks for it ([ADR-0011](docs/adr/0011-trigger-and-confirmation-gate.md)).
The research behind the design (coordination cost, file collisions, MAST failure modes, self-preference
in LLM judges) is summarized in [SCOPE.md §3](SCOPE.md#3-state-of-the-art-that-shapes-the-design).

### Architecture

- **Agent teams** for work that shares the working tree (patterns 1, 2, 6).
- **Dynamic workflows** (JavaScript, [`plugin/workflows/`](plugin/workflows)) where code must guarantee the rule (patterns 3, 4, 5).
- **Plugin hooks** (Python, stdlib only, [`plugin/hooks/`](plugin/hooks)) as the enforcement layer for both; pattern 7 composes them.
- If agent teams are off, patterns 1, 2 and 6 fall back to subagents and workflows.

## Quickstart

Requirements: Claude Code 2.1.333 or later, git, Python 3.8+ on macOS or Linux (Windows is not supported). Every pattern except the
council runs only inside a git repository, because its guarantees are bound to the git diff. Run state goes to
`.team/` in your project, which ignores itself through its own `.gitignore`. Node is only
needed to run the workflow unit tests.

Install from this repository's marketplace:

```bash
claude plugin marketplace add f3r21/multi-agent-patterns
claude plugin install multi-agent-patterns@f3r21-agents
```

Or, in a session: `/plugin install multi-agent-patterns --marketplace f3r21/multi-agent-patterns`.

To work on the plugin itself, load it from a clone instead:

```bash
git clone https://github.com/f3r21/multi-agent-patterns.git
claude plugin validate ./multi-agent-patterns/plugin --strict
cd /path/to/your/project
claude --plugin-dir /path/to/multi-agent-patterns/plugin
```

Then, inside the session:

```text
/multi-agent-patterns:build-verify Fix the failing test in tests/test_slug.py without editing the tests
/multi-agent-patterns:review
```

The first builds the change and gates "done" on a fresh verifier's PASS for the current diff; the second
reviews your uncommitted changes. Agent-team patterns (lanes with teammates, super team) also need
`CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1`, for example in the `env` block of your project's
`.claude/settings.json`.

## Status and results

v1 has a written exit criterion per pattern ([ADR-0010](docs/adr/0010-v1-exit-criterion.md)): mechanics,
guarantees tested in positive and negative, quality against a no-plugin baseline, and discovery. All numbers
below come from that ADR; eval result files are kept locally and are not in the repo.

| Criterion | Where it stands |
|---|---|
| 1. Mechanics | Met for every pattern: each pattern's `mechanics` eval passed all its graders (patterns 1, 2, 3, 4, 5, 7 in 3/3 runs); pattern 6 is covered by hook tests, with the documented reason |
| 2. Guarantees | Met for every pattern: each ADR lists its guarantees, each tested in positive and in negative |
| 3. Quality | **No measured gain.** Patterns 3, 4 and 5: the baseline stayed at the ceiling (score 1.0) after one round of hardening the task (*Ceiling exit*). Pattern 1: frozen case, 3 runs per arm, 1.00 ± 0 with the plugin vs 1.00 ± 0 without, so Δ = 0, at **7.4×** the agent cost per satisfied rule (USD 0.062 vs 0.008). Patterns 2 and 7: not measured |
| 4. Discovery | Met: with the recommender's session rule, the right pattern was recommended for 15/15 indirect prompts on each model (Sonnet, Opus), 0/15 without it; one direct-prompt regression for lanes is open |

What this means: today the plugin's value is its **guarantees** (fresh verification, diff-bound verdicts,
file ownership, blind selection, verbatim handoffs) and their measured cost, **not** better output. On the
tasks measured so far, a single agent did as well. v1 is paused while the quality criterion for the
remaining patterns is decided ([docs/milestones/v1-next.md](docs/milestones/v1-next.md)).

## Tests

Deterministic tests (no LLM calls), run in CI on Linux and macOS for every push and pull request:

```bash
python3 -m unittest discover -s plugin/hooks/tests   # hook and workflow tests (workflow tests skip without node)
python3 -m unittest discover -s scripts/tests        # eval tooling tests
```

The hook tests run each hook script as a subprocess against a throwaway git repo with synthetic
payloads in the real Claude Code format ([plugin/hooks/tests/README.md](plugin/hooks/tests/README.md)).

## Evals

The end-to-end evals use [`claude plugin eval`](https://code.claude.com/docs/en/plugin-evals): each case in
[`plugin/evals/`](plugin/evals) runs Claude Code with and without the plugin and grades the trace. They call
the API and **cost money**. How cases are calibrated, frozen and measured is in [ADR-0009](docs/adr/0009-eval-harness.md).

```bash
claude plugin eval plugin/evals/verify-mechanics --scaffold --no-publish \
  --allow-tools Bash Workflow Skill Read Grep Glob --max-cost-usd 2
```

Five cases (`quality-p1-reply-ranges` and its two grader probes, `review-arxiv`, `review-arxiv-guided`) need a
frozen snapshot of a private testbed project (`scripts/build-eval-fixtures.sh`); the others build their own
synthetic repo and run from a fresh clone. [`plugin/evals/README.md`](plugin/evals/README.md) lists every case.

Before a release, `scripts/smoke.py` runs every pattern once from the installed plugin in open-source repositories
that are not Python (a JavaScript and a Go project, pinned commits) and checks what each run left behind: the run
record, `.team/` kept out of `git status`, worktrees removed, the project's tests. It launches background sessions
that call the API, so it is run by hand (`smoke.py start`, then `smoke.py check`).

`scripts/eval.sh` is the maintainer's wrapper: it pins models, enforces a per-branch budget and requires a
clean committed tree. It reads its API key from the macOS Keychain, so it is macOS-specific.

## Repository layout

```text
plugin/            the shipped plugin: agents/, skills/, workflows/, hooks/, evals/
.claude-plugin/    marketplace.json: this repository is also the f3r21-agents marketplace
docs/adr/          one decision record per pattern, plus harness and release decisions
docs/research/     experiment write-ups (teams-lab, spikes, trigger eval)
docs/milestones/   milestone plans and the v1 pause notes
prototypes/        hook prototypes and spikes from the early experiments (reference only)
scripts/           eval tooling and its tests
SCOPE.md           goals, evidence, architecture and roadmap
```

Some eval prompts and test strings are in Spanish on purpose: the recommender is tested on English and
Spanish prompts, and those held-out prompts are frozen.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md), the [changelog](CHANGELOG.md) and the [security policy](SECURITY.md).
User options (`/config`) and what the plugin writes in your project are listed in [plugin/README.md](plugin/README.md).

## License

[MIT](LICENSE)
