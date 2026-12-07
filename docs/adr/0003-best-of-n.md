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

## Guarantees
Each guarantee from *Enforcement* with the test that exercises it in the positive and in the negative (ADR-0010). Test files are in `plugin/hooks/tests/`. `test_best_of_n.py` runs the hooks on real git worktrees in a temporary repo, and its class is `BestOfNTest`. `test_best_of_n_workflow.py` runs both workflows under Node with a stubbed `agent()`.

| # | Guarantee | Positive | Negative |
|---|---|---|---|
| B1 | A `best-of-n` launch needs `original_task`, `base_sha` = HEAD, a clean main tree, an integer seed, `test_command`, a `case_command` with `{case}` and 2 to 6 candidates | `test_best_of_n.py::test_launch_creates_live_worktrees_at_base_and_records_planted_shas`, `::test_default_models_are_opus_sonnet_sonnet` | `::test_launch_refusals` ("no task", "bad base", "seed", "case command", "model", "too few", "too many"), `::test_launch_refusals_dirty_tree_foreign_ref_and_hidden_test_rules` (dirty tree); `test_best_of_n_workflow.py::GenerateWorkflowTest::test_refusals` |
| B2 | Every `extra_candidates` ref is a commit that descends from `base_sha`, differs from it, and appears once | `::test_launch_creates_live_worktrees_at_base_and_records_planted_shas` (planted shas recorded) | `::test_launch_refusals` ("not a ref", "ref is base", "same commit twice"), `::test_launch_refusals_dirty_tree_foreign_ref_and_hidden_test_rules` ("ref not descending from base") |
| B3 | `hidden_tests` are 1 to 16 untracked, gitignored, regular, size-capped files inside the repo, not in base, not under `.git/`, `.team/` or `.claude/`, with distinct file names | `::test_hidden_test_that_is_not_ignored_is_refused` (an ignored file passes), `::test_checkpoint_freezes_candidates_writes_cases_and_hands_out_exact_select_args` | `::test_launch_refusals` (tracked, symlink out, absolute, dotdot, under `.claude`, not regular, too big), `::test_hidden_test_that_is_not_ignored_is_refused`, `::test_hidden_file_in_base_is_refused`, `::test_launch_refusals_dirty_tree_foreign_ref_and_hidden_test_rules` (under `.team`, more than 16, duplicate file name) |
| B4 | The hook creates the candidate worktrees at `base_sha`, all or nothing; a leftover path blocks the launch | `::test_launch_creates_live_worktrees_at_base_and_records_planted_shas` | `::test_leftover_cases_dir_or_copy_from_another_run_blocks_the_launch` |
| B5 | What is applied is the frozen commit, never a working tree | `::test_winner_frozen_commit_is_applied_byte_for_byte_despite_generated_artifacts` | `::test_any_modified_copy_or_case_voids_the_selection` ("tracked": an edited copy changes nothing applied) |
| B6 | At the checkpoint, a candidate that wrote control paths, changed nothing or does not descend from `base_sha` is `invalid` and gets no copy | `::test_checkpoint_freezes_candidates_writes_cases_and_hands_out_exact_select_args` | `::test_invalid_live_candidates_get_no_copy`, `::test_live_candidate_that_does_not_descend_from_base_is_invalid` |
| B7 | If the main tree changed or HEAD moved before the checkpoint, the run stops: patches kept, nothing goes to selection, worktrees removed | `::test_checkpoint_freezes_candidates_writes_cases_and_hands_out_exact_select_args` | `::test_main_tree_modified_before_checkpoint_stops_everything`, `::test_head_moved_before_checkpoint_stops_everything` |
| B8 | Generated cases come only from the case-writer's structured output, all valid or none | `::test_generated_cases_come_from_structured_output`; `test_best_of_n_workflow.py::GenerateWorkflowTest::test_default_models_and_case_writer_without_hidden_tests` | `::test_bad_generated_cases_are_dropped_whole` |
| B9 | `best-of-n-select` runs only once per generate, with exactly the args the hook handed out | `::test_select_needs_a_pending_record_and_the_exact_args`, `::test_select_refuses_any_other_frozen_arg` (the exact args pass) | Same tests: no pending record, a second launch, and any changed `sha`, label, lines, cases, `cases_sha`, `original_task`, `decisions`, `seed`, `base_sha`, `cases_source`, `test_command`, `case_command` or an extra key; `SelectWorkflowTest::test_refusals` |
| B10 | Integrity at select: a modified copy, cases directory or main tree, or a moved HEAD, voids the whole selection; generated artifacts do not | `::test_winner_frozen_commit_is_applied_byte_for_byte_despite_generated_artifacts` (bytecode in every copy and in the cases) | `::test_any_modified_copy_or_case_voids_the_selection` (tracked, untracked, ignored, control, copy HEAD moved, case, main tree, main HEAD moved) |
| B11 | The hook re-scores from the per-case results and applies only a known label in the eligible max-score set | `::test_ineligible_top_scorer_and_ties`; `SelectWorkflowTest::test_cases_decide_without_the_judge_and_agree_with_the_hook`, `::test_ineligible_and_dead_evaluators` | `::test_winner_must_be_in_the_eligible_max_score_set` (a loser, an unknown label) |
| B12 | No eligible candidate means no winner and nothing applied | `::test_ineligible_top_scorer_and_ties` (an eligible winner is applied) | `::test_no_eligible_candidate_means_no_winner`; `SelectWorkflowTest::test_no_eligible_candidate_no_winner` |
| B13 | Generated cases failed by every candidate are suspect and not counted; a user case never is | `::test_generated_case_failed_by_all_is_suspect_but_a_user_case_is_not` (user case) | Same test (generated case); `SelectWorkflowTest::test_generated_case_failed_by_all_is_suspect_user_case_is_not` |
| B14 | The judge decides only a tie at the top; a dead judge falls back to the fewest changed lines | `SelectWorkflowTest::test_dead_judge_falls_back_to_fewest_lines`; `::test_ineligible_top_scorer_and_ties` (a tie decided by the judge) | `::test_winner_must_be_in_the_eligible_max_score_set` ("judge without a tie") |
| B15 | Blindness: seeded opaque labels in alphabetical order; no source or model in the select args or in any evaluator or judge prompt | `::test_labels_are_seeded_opaque_and_unique`; `SelectWorkflowTest::test_evaluator_and_judge_are_the_read_only_plugin_agents_and_prompts_are_blind`, `::test_shuffle_is_seeded` | `::test_checkpoint_freezes_candidates_writes_cases_and_hands_out_exact_select_args` ("sonnet" not in the args); `::test_labels_are_seeded_opaque_and_unique` (another seed or run gives other labels) |
| B16 | The evaluator and the judge are the plugin's read-only agents; the judge runs on Opus | `SelectWorkflowTest::test_evaluator_and_judge_are_the_read_only_plugin_agents_and_prompts_are_blind`; `test_agents.py::ReadOnlyAgentsTest::test_every_read_only_agent_denies_the_write_tools`, `::test_the_best_of_n_judge_runs_on_opus` | `test_agents.py::ReadOnlyAgentsTest::test_every_agent_in_the_plugin_is_checked` |
| B17 | No select, no winner: `run_ctl end`, `SessionEnd` or a relaunch marks the run `incomplete` and removes the copies | `::test_winner_frozen_commit_is_applied_byte_for_byte_despite_generated_artifacts` (status `applied` when select reports) | `::test_no_select_marks_the_run_incomplete_on_run_ctl_end_session_end_and_relaunch` |
| B18 | The hook removes exactly what it created, on every path | `::test_winner_frozen_commit_is_applied_byte_for_byte_despite_generated_artifacts` (one worktree left, no cases directory) | `::test_failed_generate_applies_nothing_and_cleans_up`, `::test_failed_select_applies_nothing_and_cleans_up`, and the worktree count in every void and rejected test |
| B19 | An applied winner makes an earlier PASS stale | `::test_winner_frozen_commit_is_applied_byte_for_byte_despite_generated_artifacts` (the message names `verify`) | `::test_applied_winner_makes_an_earlier_pass_stale` |
| B20 | The record and its artifact name carry the outcome, and the run reaches history | `::test_winner_frozen_commit_is_applied_byte_for_byte_despite_generated_artifacts`, `::test_run_reaches_history` | `::test_any_modified_copy_or_case_voids_the_selection` (`void.winner-none`), `::test_no_eligible_candidate_means_no_winner` (`none.winner-none`) |
| B21 | Both workflows run only when launched by name | B4 positive | `test_workflow_entry.py::WorkflowEntryTest::test_a_script_path_copy_of_any_plugin_workflow_is_refused` |

**Eval mapping.** `best-of-n-mechanics` (ADR-0009) runs with `--ablation none` and plants a good and a bad candidate. Its graders map to the table:

| Grader | Guarantees | Direction |
|---|---|---|
| `generate-result-arrived` | B1, B4 (the launch was accepted and reported) | positive |
| `select-launched`, `select-result-arrived` | B9 (the hook accepted the select args), B17 (select ran) | positive |
| `winner-applied` (artifact `best-of-n.(cases\|judge).winner-*`) | B5, B11, B20 | positive |
| `winner-not-cand-bad` | B11: the planted `cand-bad` passes the visible tests and fails the accents case, so a winner chosen by anything other than the cases would show up | negative |
| `tests-pass-in-tool-output` | B5 (the applied commit passes the visible tests) | positive |
| `worktrees-removed` | B18 | positive |
| `winner-source-line` | none: written by the agent | — |

No eval reaches:
- a void selection (B10);
- invalid candidates (B6);
- the stop at the checkpoint (B7);
- changed select args (B9 negative);
- the case-writer and suspect cases (B8, B13), because the case passes `hidden_tests`;
- blindness (B15);
- the judge's model (B16);
- an `incomplete` run (B17 negative).

Those are covered only by the hook and workflow tests above. **`best-of-n-quality` exercises no guarantee.** Its graders judge the final code only, and its WITH arm never launched the workflow (*Evidence*).

**Not guaranteed** (the residual risks in *Consequences*):
- An evaluator can modify a copy and restore it before it finishes. Bash can write, and B10 sees only the end state.
- `hidden_tests` can be read through an absolute path into the main checkout.
- The judge or an evaluator can unblind itself by reading `.team/runs/*.json`; there is no `denyRead`.
- Per-case pass or fail is agent output. B11 re-scores it but cannot re-run it.
- The judge may recognize a candidate's style despite the blind labels.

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
