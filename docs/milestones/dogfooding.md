# Dogfooding protocol (pre-registered)

Written 2026-12-11, before any dogfooding run. Decided with Fernando the same day: real use comes first,
every eligible task is run as a pair against a single-agent baseline, historical tasks are replayed for volume,
and the results may change the when-to-use guide, the recommender's defaults, and whether a pattern is opt-in.
No pattern is deleted on these results. Any change to this file after the first pair is recorded as a dated
amendment, and pairs run before it keep the rules they were run under.

## Why pairs

A judgment of "what would have slipped through" made after seeing a pattern's output has no counterfactual, and
self-assessment of AI help is unreliable: in METR's 2025 randomized trial, experienced developers believed AI
made them about 20% faster when it made them 19% slower
([METR](https://metr.org/blog/2025-07-10-early-2025-ai-experienced-os-dev-study/)). So each task is done twice,
with and without the pattern, and the two results are compared blind.

## Eligible tasks

A task is eligible when, before starting, Fernando judges it hard or underspecified: it spans several files or
modules, has an unclear spec or decisions the agent must make, or has failed once with a single agent. Small,
clear tasks are not eligible (TeamBench §3.4: teams lose on the easier quintiles). Fernando reports more than five
eligible tasks a week, so real use is the main source.

## Arms

| Arm | Setup |
|---|---|
| PATTERN | Its own full clone of the repo at the base commit, plugin enabled, the pattern invoked by its slash command, chosen before the run |
| SOLO | Its own full clone at the same base commit; same model, effort and task text, without the slash command; the plugin turned off for that session with `--settings '{"enabledPlugins":{"multi-agent-patterns@f3r21-agents":false}}'` |

Both arms start from the same commit and run at the same time, as background sessions (`claude --bg`, with
worktree isolation off: the clone is the isolation). Neither arm sees the other's work, and Fernando's own checkout
is not touched. Each arm works on a branch named `dogfood/<pair>/a` or `/b`; which arm is A is a seeded shuffle, so
branch and session names do not reveal the arm. Full clones, not worktrees: the plugin's hooks resolve a linked
worktree to its main checkout, so a pattern run in a worktree would hash and gate the wrong tree.

> **Note (2026-12-11, before the first pair).** The arms first ran in the real checkout (PATTERN) and a worktree
> (SOLO), in two terminals. Changed the same day, with Fernando, to one clone per arm, background sessions, and
> blind branches pushed to GitHub; no pair had been run.

Pattern 5 is compared to native `/code-review` instead of SOLO: both review the same diff. Pattern 6 (verbatim
handoff) has no standalone entry point; it is assessed from the handoff gate's events inside P1, P2 and P7 pairs
(each block: was the dropped constraint real?).

## Assignment

Fernando picks the pattern for each task from the recommender's suggestion or his own judgment, before running,
and records the reason in one line. Quota: at least 5 pairs each for P1, P2, P3, P4, P5 and P7. When a pattern is
behind its quota and the task fits it, it takes priority.

## Replay (complement)

Up to 2 replay pairs per pattern, from Fernando's own repositories:
- A commit qualifies if it fixed a bug or added a feature, touches at least two files, and has tests in the
  commit or can be checked by tests written before the run.
- The task text is written from the commit message or its issue before either arm runs.
- Both arms start at the commit's parent. The commit's own tests are held out from both arms and decide pass/fail.

## What is recorded per pair

Automatic (from `.team/runs/history/`, the session transcripts and git): pattern, base commit, verdicts and
findings, tokens, wall time, files changed, test results of both arms.

By Fernando, blind: the two results are shown as A and B in a seeded random order. Each arm's work is squashed
into one commit with the task as its message (the plugin's `.team/` run state left out), both branches are pushed to
the repository's origin, and he compares them with GitHub's compare view. Before unblinding he records:
1. Is each one correct? (tests plus his own check)
2. Which is better: A, B or tie, and why in one line.
3. For P1 and P5: each verifier or reviewer finding marked real or false.

> **Amendment (2026-12-12), harness version 2.** After the first real pair (`2026-12-11-472053c`, P1), seven
> logistics problems in `scripts/dogfood.py` were fixed (issues #9 to #15). None changes a pattern, the SOLO
> baseline, the assignment or the decision rules, and every change applies to both arms alike. `pair.json` records
> `harness: 2`; a pair without it ran under version 1.
> - Both arms get the same answer to the repository's `.mcp.json` servers (approved by default, `start --mcp deny`
>   to refuse them), so neither waits on an approval prompt (#9).
> - Both code arms' task ends with the same harness note: finish without waiting for input, stay on the current
>   branch, and leave checks the environment cannot run (e.g. GPU tests) to the harness's test command (#10).
>   This is new text in both arms' input, so P1 pairs before and after it are told apart by `harness`.
> - `blind` records each arm's tokens, model calls, sessions, sub-agents, wall time (from the session transcripts)
>   and the plugin's run records (verify rounds, verdict); they are shown only after `judge` (#11).
> - `start --branch` names the pull request's branch; `close` renames the winning branch to it (#12).
> - `judge` also takes optional reason tags (`--tag robustness=A`, fixed vocabulary), ideas from the losing arm
>   (`--salvage`), and per-criterion marks for the task's numbered criteria, printed as a checklist by `blind`
>   (`--criteria A=1101 B=1111`) (#13, #14, #15). `report` adds the median token ratio and the tag counts.

> **Amendment (2026-12-12), plugin 0.1.1.** Approved by Fernando during the P1 freeze. Two plugin fixes from the
> release audit change pattern entry, not any pattern's prompts or logic: a pattern other than council is refused
> outside a git work tree (where the diff hash never changed, ADR-0008 amendment of the same date), and the hooks
> write `.team/.gitignore`. Every pair runs in a git clone, so neither changes what a PATTERN arm sees or does;
> P1 pairs before and after 0.1.1 count together.
>
> **Amendment (2026-12-12), plugin 0.2.0.** User options (`/config`) for `max_rounds`, `ttl_hours`, `sandbox_check`
> and the session rule, and more `hash_exclude` defaults for non-Python build caches. Pairs keep every default
> (`max_rounds` 3, `ttl_hours` 12, rule on), so neither arm changes and P1 pairs keep counting together.

> **Amendment (2026-12-12), after pair `2026-12-12-d7469e6`.** Approved by Fernando. Three logistics changes in
> `scripts/dogfood.py`; none changes what either arm sees (`harness` stays 2), the assignment or the decision rules.
> - Blinding: `claude logs`, attaching to an arm, or reading its transcript or `.team/` shows which arm ran the
>   pattern. They are off limits until `judge`; `start` and `blind` print the rule. `claude agents`' status list is
>   fine.
> - Item 3 above (each verifier finding marked real or false) needs the findings, which belong to the PATTERN arm,
>   so it happens after `judge`: `dogfood.py findings PAIR` lists them from the run records and
>   `--real N ... --false N ...` marks them (`--real-count/--false-count` for a pair recorded before this
>   amendment). `report` adds the counts and how many real ones sat in a PASS verdict, which changed no code and so
>   cannot show in the blind judgment.
> - `start --checkable-here y|n` records whether the task's acceptance can be checked where the arms run (both P1
>   pairs so far needed a GPU or a window server the arms lacked). Such tasks are not excluded, which would bias the
>   task choice; `report` lists their outcomes separately, as a subgroup of the counted pairs.

> **Amendment (2026-12-13), after pair `2026-12-12-1e8cc04`: mechanical score before the verdict.** Approved by
> Fernando. Applies to pairs started from this date (`pair.json` records `scoring: 1`); earlier pairs keep the
> judgment they had. Nothing changes what either arm sees (`harness` stays 2), and the win and loss definitions below
> stay as they are. In that pair, as in the one before, both arms were correct and every difference came from
> builder variation; the verdict was settled by mutation testing that Fernando ran by hand. This makes that step
> explicit and the same for every pair.
> - `dogfood.py score PAIR` runs after `blind` and before `judge`, on each arm's squashed commit (so new files are
>   part of the diff), and shows A and B only, so the pair stays blind. Steps in order: **gates** (the pair's
>   `--test-cmd`), **oracle**, **mutation** testing on the diff with each arm's own tests, **diff** size (the smaller
>   leads only when at least 10% smaller). The first step that separates the arms names the leader.
> - The oracle is written from the task text only and frozen before `blind` (`start --oracle DIR --oracle-cmd`, or
>   `dogfood.py oracle PAIR DIR` while the arms run), so it cannot be fitted to either result. A thin per-arm adapter
>   may be passed to `score --adapter A=DIR`; its size is recorded. How the oracle itself was checked (for example,
>   a wrong formula that it must fail) goes in `score --oracle-check`.
> - Mutation testing uses `cargo mutants --in-diff` for Cargo projects, or `start --mutation-cmd` (run with `$BASE`
>   set, leaving `mutants.out/` or printing `{"caught": N, "missed": [...]}`). Mutants missed by both arms, matched
>   without line numbers (usually moved code), are reported apart and left out of the comparison.
> - `judge` on a scored pair needs the score, `--followed-score y|n` and `--margin near|clear`. `report` counts near
>   ties and how often the verdict followed the score, per pattern.
> - Noted for after P1's five pairs, not applied now: a verifier that writes spec-derived tests before reading the
>   builder's code, runs mutation testing on the diff and reports each survivor, and backs numeric-limit claims with
>   a computed number. If it then wins only through mutation testing, the third arm under "Not in this round"
>   (SOLO plus one instruction) is the comparison that would tell.

Then the pair is unblinded and the record closed. The winning branch becomes the real pull request; the other
branch and both clones are deleted (on a tie, Fernando keeps one or neither). A pair whose PATTERN arm broke because of a plugin bug is logged
as a bug (opened as an issue), fixed, and not counted; the task may be run again.

The per-pair log lives outside this public repository (task texts come from private repos). Only the aggregate
table is committed at the end.

## Window and stopping

The window closes three weeks after the first pair, or when every pattern has its quota, whichever comes first.
Nobody computes per-pattern totals before the window closes; per-pair judgments are recorded and left alone.

## Decision rules (per pattern, at the close)

A **win** is a pair where the PATTERN result was preferred blind, or was correct when SOLO's was not. A **loss** is the
reverse. With fewer than 5 counted pairs, the pattern gets no decision ("insufficient data").

| Result | Change |
|---|---|
| wins − losses ≥ 2, including at least one pair where SOLO was incorrect | The recommender suggests the pattern for the task kinds where it won; the guide says so |
| wins ≤ losses | The pattern becomes opt-in: the recommender never suggests it; its slash command still works |
| otherwise | Guide only ("no clear difference"); recommender unchanged |

For P5 against `/code-review`: if P5's real findings that `/code-review` missed are not more than the reverse,
P5 becomes opt-in and the guide points to `/code-review`.

With 5 pairs these are defaults, not claims of effect: each decision is reversible and the guide reports the raw
counts.

## Not in this round

- A third arm, SOLO plus a one-line "test before you finish" instruction (arXiv 2611.33893 found it recovers most
  of the multi-agent gain). Worth a later round if P1 wins.
- Cost as a decision input: recorded, not used (Fernando's priority is quality).

## Tooling (built after this file is approved)

`scripts/dogfood.py`: `start` (two clones, blind branches, both background sessions launched), `blind` (squash,
push, compare links, A/B export), `judge` (records the blind answers, prints the winner's `gh pr create`), `close`
(deletes the losing branch and the clones), `report` (aggregate table at the close).
