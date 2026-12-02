# ADR-0003: Best of N with hook-frozen candidates and a discriminating evaluator

- **Status:** proposed (M2 implementation)
- **Date:** 2026-12-01
- **Pattern:** #3 Best of N + Evals

## Context
Sampling several independent attempts and keeping the best one works only when a reliable judge exists. The judge is the hard part: if every candidate passes the visible tests, selection is a coin flip (teams-lab T5, below). Token use explains ~80% of the variance in multi-agent performance (SCOPE.md §3.5), so N attempts must buy a real choice, not N copies of the same score. A verifier without explicit criteria approves everything (SCOPE.md §3.4), and an LLM judge prefers its own output unless it is blind (SCOPE.md §3.7).

Three facts from M2 part 1 shape the mechanism:
- `claude plugin eval` disables Claude Code's `isolation: 'worktree'` ("worktree isolation is unavailable in this session (plugin evaluation harness)", ADR-0002). Worktrees are therefore created, committed and removed by the plugin hook (`plugin/hooks/lib/worktrees.py`), as for lanes.
- `$TMPDIR` is not writable in the eval harness, so hidden or generated cases cannot live there.
- Agents never return a commit sha. What is applied comes from git, through commits the hook makes.

## Decision
Best of N is **two dynamic workflows with a hook checkpoint between them**. Candidates are frozen as commits before any evaluator starts, so evaluation can never change what is applied.

1. **`multi-agent-patterns:best-of-n` (Generate).**
   - Args: `{original_task, decisions, base_sha, seed, models?, extra_candidates?, hidden_tests?, test_command, case_command}`.
   - The workflow launches one agent per entry of `models` (default `["opus", "sonnet", "sonnet"]`; `fable` only when `args.models` asks for it). Every candidate gets the same verbatim prompt (ADR-0006). The only difference is the path of its worktree, `.claude/worktrees/map-<base_sha[:12]>-cand-<i>`, which the launch hook created detached at `base_sha`.
   - Candidates edit only inside their worktree and run no git write command, as lanes do.
   - `extra_candidates` are refs (used by evals to plant known-good and known-bad candidates). They are already commits, so they get no worktree in this phase. The hook resolves each one at launch and records its sha.
   - Without `hidden_tests`, a fresh **case-writer** runs in parallel with the candidates. It sees the task and the repository at `base_sha`, never a candidate. It returns its cases as structured output, one file per case `{name, content}`, with caps on count and size. It writes nothing.
2. **Checkpoint: the hook, at the Generate notification.**
   - Commits each candidate worktree (`commit_worktree`: `add -A` minus `hash_exclude`). That commit is the candidate, frozen.
   - Writes the cases into a scratch directory, `.claude/worktrees/map-<base_sha[:12]>-cases/`, a plain directory, not a worktree. The cases come from the case-writer's structured output or are copied from `hidden_tests`. The hook records a hash of the directory.
   - Creates one **evaluation copy** per valid candidate, `.claude/worktrees/map-<base_sha[:12]>-eval-<label>`, detached at the candidate's frozen sha. Live and planted candidates are treated the same from here on.
   - Removes the candidate worktrees, and tells the lead the exact args to launch the second workflow with.
3. **`multi-agent-patterns:best-of-n-select` (Evaluate + select).**
   - One fresh **evaluator** per candidate (plugin agent `bon-evaluator`). It sees one evaluation copy and an opaque label, never a model name, a candidate index or a ref.
   - It runs `test_command` (the visible tests) and `case_command` once per case (`{case}` is the case file), from its copy, and returns pass/fail per case with an output excerpt.
   - **Selection is workflow code:**
     - Green visible tests make a candidate eligible.
     - Its score is the number of cases passed.
     - The highest score among eligible candidates wins.
     - A tie at the top goes to a **blind judge** (plugin agent `bon-judge`). It reads the tied copies' diffs against `base_sha` under labels shuffled with `args.seed` (CLAUDE.md rule 8). If the judge returns nothing, fewest changed lines wins (counted by the hook), then the lowest label.
     - **The judge's model is fixed to `opus`** in the `bon-judge` agent definition. No arg changes it, so the lead cannot pick a judge to suit a candidate. Tradeoff: every candidate and the judge are Claude models (SCOPE.md §2), and a judge from the same family as a candidate may recognize that candidate's style even when it is blind to labels. The exposure is limited: the judge decides only ties between candidates with equal case results, and `decided_by: judge` makes those selections visible.
     - With no eligible candidate there is no winner and nothing is applied.
4. **Apply: the hook, at the Select notification.** It checks the run's integrity (Enforcement), then applies `base_sha..<winner's frozen sha>` to the main tree and removes every copy and the cases directory.

**Why two workflows.** Evaluation must see a candidate's code before anything is applied. Inside one workflow, no hook event marks the moment between "candidates finished" and "evaluators started". A candidate worktree would then hold candidate and evaluator writes mixed together, with nothing to tell them apart, and the hook would commit both. Splitting at the workflow boundary gives the hook a deterministic checkpoint: the Generate notification arrives only after every candidate agent has finished.

**Why not let the hook run the tests.** That would be deterministic, but hooks run outside the Claude Code sandbox with the user's full access (ADR-0008). Running candidate code there would give every candidate unsandboxed execution. Evaluators are sandboxed agents.

**Cases.**
- A case is one file. A file with several tests passes only if all of them pass. The hook writes every case file, so the case ids come from the hook, never from an evaluator.
- `hidden_tests` is a list of repo-relative paths. Each must be untracked and gitignored, absent from `base_sha`, and outside `.team/` and `.claude/`. After `realpath` it must still be inside the repo, so a gitignored symlink to `~/.ssh` is rejected. It must be a regular file of at most 256 KiB, with at most 16 files. The hook never reads any other path the agent names. It copies these files into the scratch directory only at the checkpoint, after every candidate has finished.
- `cases_source` is `user` (from `hidden_tests`) or `generated` (from the case-writer).
- **Suspect cases.** A **generated** case that every evaluated candidate fails is more likely wrong than hard. It is reported in `suspect_cases` and left out of the score. A user case is never suspect.

**Metrics returned (CLAUDE.md rule 9).**
- `tie_rate`: pairs of candidates with equal scores over all pairs.
- `discriminating_cases`: cases with mixed results, counted after removing suspect cases. When it is 0, the result says "evaluator did not discriminate".
- `decided_by`: `cases`, `judge` or `none`.
- `suspect_cases`, `cases_source`, and each label's score.
- The label → `{source, sha}` mapping (`model:opus#0`, `ref:cand-good`, …) is kept by the hook in the run state. The workflows never see it.

## Enforcement
Everything below is hook or workflow code, never a prompt.

- **Launch of `best-of-n`** (`PreToolUse(Workflow)`, exit 2 on any failure):
  - `original_task` is present (also checked in the workflow).
  - `base_sha` is `HEAD` and the main tree is clean (ignoring `.team/`, `.claude/` and `hash_exclude`; `lib/worktrees.launch_problem`).
  - There are at least 2 candidates in total.
  - Every `extra_candidates` ref resolves to a commit that descends from `base_sha` and differs from it.
  - Every `hidden_tests` path meets the rules above.
  - Then the hook creates the live candidates' worktrees, all or nothing. A worktree path that already exists blocks the launch. It records `pending_best-of-n`.
- **What is applied is the frozen commit, never a working tree.** The hook commits each candidate at the checkpoint, before any evaluator exists, and applies `base_sha..sha` from git. An evaluator that edits its copy cannot change the applied code.
- **Candidate validity at the checkpoint** (reuses `lib/worktrees.py`):
  - A candidate that wrote under `.team/` or `.claude/` inside its worktree is `invalid` (`control_paths`, as in lanes). So is one whose commit does not descend from `base_sha`, and one that changed nothing.
  - Invalid candidates get no evaluation copy.
  - If the main tree is no longer clean or `HEAD` moved (`tree_problem`), the run stops: nothing goes on to selection, every candidate's patch is saved under `.team/runs/artifacts/<run_id>/`, and all worktrees are removed.
- **The second launch is checked against the hook's record.** `best-of-n-select` is refused (exit 2) without a `pending_best-of-n-select`, or when any arg differs from that record: `base_sha`, labels, shas, changed lines, case ids, cases hash, `original_task`, `decisions`, `seed`, `test_command` or `case_command`. The lead's copy of the args is never trusted.
- **Integrity at the Select notification.** The selection is void and **nothing is applied** if any of these fails:
  - Each evaluation copy's `HEAD` is still its frozen sha, and `git status --porcelain --untracked-files=all --ignored` shows nothing except `hash_exclude` artifacts (`__pycache__/` and the like, which running tests creates).
  - The cases directory still hashes to the recorded value, ignoring `hash_exclude`.
  - The main tree is clean and `HEAD` is `base_sha`.

  A modified copy may have changed a score in either direction, so one dirty copy voids the whole selection, not just that candidate. The patches are saved and everything is removed.
- **The winner is re-checked.** The hook recomputes eligibility and scores from the per-case results in the workflow result (suspect cases excluded). It applies the winner only if it is a known label in the eligible max-score set, the same way `on_verdict.py` re-applies the verdict rules of verify and review.
- **Read-only evaluator and judge.** Both are plugin agents with `tools: Read, Grep, Glob, Bash` and `disallowedTools: Edit, Write, MultiEdit, NotebookEdit`, like `verifier`. This removes the easy way to edit a copy. It does **not** close the modify-and-restore gap below, because Bash can still write.
- **Blindness.** The hook assigns labels: `c` + 6 hex of `sha256(seed:run_id:index)`, listed in alphabetical order, never in candidate order. Evaluator and judge prompts carry only labels and copy paths.
- **No select, no winner.** If the Select notification never arrives, `run_ctl end`, `SessionEnd` or the next `best-of-n` launch removes the copies and the cases directory, and marks the run's `best_of_n.status` as `incomplete`.
- **Cleanup (CLAUDE.md rule 7).** The hook removes exactly the worktrees, copies and scratch directory it created, on every path, including failure and void.
- **Applied is not verified.** Applying the winner changes the diff hash, so any earlier PASS is stale. An `[IMPL]` task still needs a fresh Pattern 1 PASS (ADR-0001). The hook's message says so.
- **Record.** `run.best_of_n` holds the mapping, scores, metrics, `cases_source`, `suspect_cases`, `winner_source`, `decided_by` and `status`, and it reaches the run history (ADR-0008 §1). The hook also writes `.team/runs/artifacts/<run_id>/best-of-n.<decided_by>.winner-<source>.json` with the same record. Its name lets an eval grader read the outcome: a `files` grader sees only the paths created, not their contents (code.claude.com/docs/en/plugin-evals).
- All gates are no-ops outside an active run (ADR-0008).

## MAST failure modes addressed
- FM-3.2 No or incomplete verification: hidden or generated cases go beyond the visible tests.
- FM-3.3 Incorrect verification:
  - a non-discriminating evaluator is reported (`discriminating_cases == 0`, `tie_rate`), not trusted;
  - generated cases that fail everyone are flagged as suspect, not counted;
  - the judge is blind to model and index (SCOPE.md §3.7), and it only breaks ties between candidates with equal case results.
- FM-1.1 Disobey task specification: every candidate receives the verbatim task and decisions (ADR-0006).

## Evidence
- teams-lab T5 (`docs/research/teams-lab-results.md`): a teammate can launch worktree subagents. It produced 3 different implementations, all 5/5 on the visible tests, so the tests did not discriminate. 3 orphan worktrees had to be deleted by hand.
- M2 sandbox spike (`docs/research/m2-sandbox-spike.md`), findings 5 and 6: a worktree agent wrote `.team/` inside its own worktree, and `isolation: 'worktree'` left the worktree of the agent that committed behind. Hence the `control_paths` check and hook-made worktrees.
- `lanes-mechanics` (ADR-0002): the eval harness disables `isolation: 'worktree'`, and hook-made worktrees under `.claude/worktrees/` work in `dontAsk`.
- **`best-of-n-mechanics`, first run (2026-12-02T03:33Z, v2.1.334, `--ablation none --runs 3`, `results/pattern-3-mechanics.json`).**
  - **Result:** all 8 graders passed in all 3 runs, at USD 1.37 in total (0.41–0.54 per run). Both workflows launched and reported, a winner was applied in every run, `cand-bad` never won, the tests passed and no worktree was left. The `lanes-mechanics` regression after this change passed all 6 graders.
  - **How each run was decided** (`scripts/eval_axes.py`): `decided_by` was `judge` in 3/3 runs, read from the harness's workflow events in the trace. The live sonnet candidate tied `cand-good` on both hidden cases each time, and the blind judge (`bon-judge`, which ran on opus as its definition sets) picked the live candidate each time: `winner_sources` = `model:sonnet#0` ×3, and `runs_winner_cand_good` = 0/3. The evaluators ran on sonnet, as `bon-evaluator` sets.
  - **Why 0/3 is not judge bias.** The judge's reasons were concrete and consistent across the 3 runs: `cand-good` folds accents with `encode("ascii", "ignore")`, which silently drops letters NFKD does not decompose and other non-ASCII characters. Reproduced: `"Søren"` → `"sren"`, `"Straße"` → `"strae"`, `"foo—bar"` → `"foobar"` (the request says runs of other characters become one hyphen). The sonnet candidates transliterated them instead. The planted "good" candidate is weaker than a live one on cases the hidden tests do not cover, which is the judge's job. The judge cannot see who wrote a candidate, but it can still recognize its style (*Decision*), so self-preference is not ruled out in general. Here, though, its stated reasons point to real defects.
  - **Reading the agreement figure.** `runs_winner_cand_good` only means something next to `decided_by`. When the cases decide, it measures the evaluator. When the judge decides between candidates with equal scores, it measures the judge's choice among them, and a planted candidate is not automatically the best of those.
- **`best-of-n-quality`: Ceiling exit after one round of hardening (ADR-0010).** Only the W/OUT arm was used to calibrate.
  - *Round 0* (2026-12-02T03:40Z, v2.1.334, `--runs 1`, `results/pattern-3-calibrate.json`): seconds, units h/m/s. W/OUT scored 1.0 (6/6 graders), at USD 0.13.
  - *Round 1* (2026-12-02T04:01Z, v2.1.334, `--runs 1`, `results/pattern-3-calibrate-r1.json`): milliseconds; `ms` beside `m` and `s`; fractions only on the last part; exact whole milliseconds, the easy-to-miss rule. W/OUT scored 1.0 again (7/7 graders, including `exact-milliseconds`), at USD 0.15.
  - In both rounds the WITH arm also scored 1.0 (Δ = 0) and never launched the workflow, which matches the discovery finding of ADR-0009. It decided nothing.
  - **Secondary axes, from the runs we have:**
    - *Cost:* one agent solves the hardened task for about USD 0.15. One `best-of-n-mechanics` run cost USD 0.41–0.54 with only 1 live and 2 planted candidates, so the default of 3 live candidates costs more.
    - *Consistency:* the winner was never `cand-bad` (3/3). `decided_by` was `judge` in 3/3, with concrete reasons that held across runs.
    - *False positives:* not applicable; the pattern selects, it does not report findings.
  - **Conclusion.** For tasks of this size, a single agent already meets every explicit requirement, so Best of N shows no measured gain in quality. Its value is its **guarantees**: candidates frozen before evaluation, an applied commit that evaluation cannot change, a blind selection decided by the cases, and every worktree cleaned up. Those come at a measured cost. The case is **not frozen**. Quality will be measured again only when a task exists where the single agent is below the ceiling, or once the M4 trigger exists.

## Consequences
- **Cost:** N full implementations, plus N evaluators, plus a judge only on ties: roughly N× one attempt, plus the evaluation. Only worth it with a discriminating evaluator.
- **Two launches.** The lead must launch `best-of-n-select` with the args the hook gives it. A missing second launch leaves the run `incomplete` with nothing applied, and the `bon-mechanics` eval grades the second launch.
- **Residual risk: hidden cases readable from the main checkout.** `hidden_tests` are gitignored, so they are not in any candidate worktree, but a candidate can still read them through an absolute path into the main checkout. The cases directory exists only after every candidate has finished, so it cannot leak.
- **Residual risk: modify and restore.** An evaluator could change its copy, run the cases, and restore the copy before it finishes. The applied code is unaffected, because it is the frozen commit, but that candidate's score would be wrong, and no later check can see it. The read-only agent definitions remove the easy path, and the sandbox limits writes to the workspace.
- **Residual risk: unblinding through the run state.** The label → source mapping lives in `.team/runs/<session_id>.json`. The sandbox's `denyWrite` blocks writes there but not reads (spike T1: the read check printed `READABLE`), so the judge or an evaluator could read the mapping through Bash and learn which candidate is `opus`. That brings back the self-preference bias that blindness is meant to prevent (SCOPE.md §3.7). It is unlikely, because nothing in their prompts points there, but no control blocks it. A `denyRead` on `.team` would, but it was not tested (spike T7), so this ADR does not rely on it.
- **Residual risk: evaluator reports are agent output.** Pass/fail per case comes from the evaluator's structured output, like the verifier's verdict (ADR-0001). A case missing from a report counts as failed.
- A copy with any non-excluded artifact voids the run. A test runner that writes other files (for example `*.egg-info`) needs those patterns added to `hash_exclude`.
- Does not depend on agent teams. It works unchanged when `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS` is off, and `claude plugin eval` covers it fully (ADR-0009).
- When composed in Pattern 7, merging the winner back must respect any active lane ownership (ADR-0002).
