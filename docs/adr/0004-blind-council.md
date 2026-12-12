# ADR-0004: Blind Council as a workflow

- **Status:** proposed (M3 implementation)
- **Date:** 2026-12-01 (refined 2026-12-02)
- **Pattern:** #4 Council of Models

## Context
A council collects independent proposals for a design decision and picks one by vote. LLM judges prefer their own output when they can recognize it; under blind evaluation that self-preference disappears (SCOPE.md §3.7). Blindness therefore has to be guaranteed, not requested. Per SCOPE.md §2 the council is Claude-only: diversity comes from mixing models (opus / sonnet / fable), `effort`, and each seat's stance. The plan is Max 5x, so the default council is light.

Facts that shape the mechanism:
- A workflow's `agent()` takes `model` and `effort` per call, so one workflow can seat different models and efforts.
- Workflows have no `Math.random()` or `Date.now()` (SCOPE.md §5): every shuffle is seeded from `args.seed`.
- The task notification cuts `<result>` at about 8000 characters (ADR-0009), so the result is clipped and full proposals stay in the workflow record.
- The hook already re-checks what a workflow reports before persisting it (verify, review, Best of N; ADR-0001, ADR-0003, ADR-0005).

## Decision
A **dynamic workflow**, `multi-agent-patterns:council`, in three phases, with a hook that re-counts the vote before anything is recorded.

**Args:** `{original_task, decisions?, question, seed, seats?}`.
- `seed` is an integer.
- `seats` is a list of 2 to 5 `{model, effort, stance}`. `model` is one of `opus`, `sonnet`, `haiku`, `fable`, and `effort` one of `low`…`max`. `stance` is a short instruction of at most 200 characters.
- Default seats:
  - `opus`/`high`, "pragmatist";
  - `sonnet`/`medium`, "minimalist";
  - `sonnet`/`medium`, "risk-first".

  `fable` is used only when `args.seats` asks for it.

1. **Propose.** One fresh agent per seat (plugin agent `council-seat`, read-only), with that seat's `model`, `effort` and stance. Every seat gets the same `<original_task>`, `<decisions>` and `question` (ADR-0006).
   - Each returns one common schema: `{title, approach, tradeoffs, risks}`, with a character cap per field (120 / 1500 / 600 / 600). The workflow also clips each field in code.
   - A seat whose agent returns nothing has no proposal and casts no ballot.
   - Fewer than 2 proposals means no vote and no decision.

     > **Amendment (2026-12-12).** A seat whose agent returns nothing now gets one fresh agent (`propose:seat-<i>:retry`, same seat index, same prompt) before it is dropped, and a seat without a proposal **still votes**, on every proposal (step 3). In the release smoke test (js-council) one seat failed its schema five times (`risks` missing), which left 2 proposals; with only proposing seats voting, each voter could rank only the other proposal, so 2 proposals always tied 1–1 and the seed picked the winner. The seed-tie open question (step 4) still covers a tie that remains. Tests: `test_council_workflow.py`, `VoteTest::test_a_failed_seat_gets_one_fresh_agent_under_the_same_seat`, `::test_a_dead_seat_still_votes_so_two_proposals_do_not_always_tie`; `test_council.py`, `::test_a_seat_without_a_proposal_votes_and_its_ballot_is_recounted` and the dead-proposer scenario of `test_tally_matches_the_workflow`. A result with the letter labels of earlier versions is re-counted with proposing voters only.
2. **Anonymize (code).**
   - Proposals get the labels `A`, `B`, `C`… through a seeded shuffle of the proposing seats.

     > **Amendment (2026-12-12).** The labels are now `P1`, `P2`, `P3`… (`LABELS` in `council.js` and `lib/council.py`). The release smoke test (`scripts/smoke.py`, js-council and go-council) asked questions whose options were `A)`, `B)`, `C)`, and "proposal A" was then read as option A when it was option B (in go-council, "proposal C" was option B). A result whose mapping uses only the old letters is still re-counted with them (`label_scheme()`), so a council launched before an update is not rejected. The `<decisions>` line also names the winner's title: `Council decision (proposal P2, "<title>"):`, and the hook message says the labels are the council's own. Tests: `test_council_workflow.py` (labels `P1`–`P3`), `test_council.py` (the titled block; `Run3RegressionTest` re-counts a recorded run with the old letters).
   - Model names (`opus`, `sonnet`, `haiku`, `fable`, `claude`) and the seats' stance words are replaced by `[redacted]` in every field, case-insensitively. The count of redactions is part of the result.
   - The stance travels only in the proposer's own prompt.
3. **Vote blind.** One **fresh** agent per proposing seat, with the same model and effort as the seat.
   - **A voter gets no stance.** Its prompt holds only `<original_task>`, `<decisions>`, `question`, the ballot instructions and the other proposals, never its seat's stance. Otherwise a "risk-first" voter would vote its stance instead of the proposals' merit.
   - It sees only the **other** seats' proposals, never its own. In this ADR's first version every seat ranked all proposals and only the tally dropped the own vote. Leaving the own proposal off the ballot is stronger: there is no self-vote to drop.
   - Each voter sees the other proposals in a cyclically rotated order (voter *i* starts at position *i*), which spreads position bias across voters.
   - Schema: `{ranking, reason}`. `ranking` is the list of the other labels, best first, restricted by an `enum` to those labels.
   - A ballot that misses a label, repeats one or contains the voter's own label is **invalid**: it is dropped and counted in `invalid_ballots`.
4. **Tally (code).** Borda: with *k* labels on a ballot, the first gets *k* points and the last 1.
   - Fewer than 2 valid ballots means no decision (`status: no_quorum`).
   - **Tie-break**, deterministic and recorded in `tie_break`:
     1. most first places (`first_places`);
     2. then the first of the tied labels in a seeded shuffle (`seed`).

     `tie_break` is `none` when the top score is unique.
5. **Synthesize.** A fresh `council-synthesizer` agent (sonnet, `effort: medium`) receives the winning proposal, the scores, and the dissent: the other proposals' titles and risks, and the voters' reasons.
   - It returns `{decision, dissent, open_questions}`. The schema caps `decision` at 1200 characters and allows at most 5 items of 300 characters in each list.
   - **The workflow enforces the decision cap itself and never cuts a decision mid-text.**
     - If the decision is still over 1200 characters (counted in code points, as the hook counts them), the synthesizer is asked once more to shorten it to at most 1200 characters and keep the winning proposal's substance.

     > **Amendment (2026-12-12).** The cap is now 1600 characters (`DECISION_CHARS` in `council.js` and `lib/council.py`); the prompt still asks for about 900. Caps are set from measured lengths (Verma, *Why Does Structured Output Fail?*, arXiv 2610.33949): in the release smoke test five synthesizers wrote 1041, 1173, 1210, 1267 and 1396 characters, so at 1200 three of five went over, and one council ended `no_synthesis`. `dissent` and `open_questions` are now plain text, one point per line, which the workflow splits into the same lists (an array is still accepted): with arrays, the first call of every one of those five synthesizers wrote invalid JSON at the first array field (bare text, or XML parameter tags), and only the harness's re-prompt saved it. Tests: `test_council_workflow.py`, `SynthesizeTest::test_the_caps_live_in_code_not_in_the_synthesizer_schema`, `::test_dissent_and_open_questions_as_text_become_lists`; `test_council.py`, `DecisionLengthTest`.
     - If the retry is over the cap too, the status is `no_synthesis`, which the hook lets the lead relaunch.
     - Tests: `test_council_workflow.py`, 1400 then 900 characters gives `decided`; 1400 twice gives `no_synthesis`.
   - It writes the decision **from the winning proposal**. Ideas from other proposals go only into `dissent`.

**Result** (clipped to stay under the notification limit):
- `status`: one of
  - `decided`;
  - `too_few_proposals` (fewer than 2 seats proposed);
  - `no_quorum` (fewer than 2 valid ballots);
  - `no_synthesis` (a winner, but the synthesizer returned no decision, or one over the cap twice).

  The hook adds `rejected` (below).
- `seed`, the proposing seats, the label → seat mapping (revealed only after voting), the ballots, `invalid_ballots`, `scores`, `winner`, `tie_break` and `redactions`;
- the proposal titles, `decision`, `dissent` and `open_questions`.

Full proposals stay in the workflow record.

**Hook (`on_run_entry.py`, `on_verdict.py`, `lib/council.py`).**
- **At launch:** `PreToolUse(Workflow)` validates the args and refuses the launch (exit 2) on any error. It records `pending_council = {tool_use_id, seed, seats, original_task, decisions}`.
- **Outside a pattern run:** `council` opens an ephemeral run, like `verify` and `review` (ADR-0008). The run ends when its notification arrives.
- **At the notification** (matching `tool_use_id`, status `completed`):
  - The hook recomputes the label mapping from the recorded seed and the proposing seats.
  - It re-validates every ballot with the same rules.
  - It recomputes the Borda scores, the winner and `tie_break`.

  If they match the reported ones, it records `run.council = {status: decided, winner, mapping, scores, first_places, tie_break, invalid_ballots, decision, dissent, open_questions, original_task, question, decisions_block}`.
  - When `tie_break` is `seed`, the hook appends an open question: "Council tied on Borda and first places; winner chosen by seed. Confirm or pick another proposal."
  - It writes the artifact `.team/runs/artifacts/<run_id>/council.decided.tie-<none|first_places|seed>.json`. The name says the outcome, so a `files` grader can read it (as in ADR-0003).
  - It also builds the exact `<decisions>…</decisions>` block: the previous `decisions` (if any), then a line `Council decision (proposal <label>):` and the decision text (with the winner's title since the 2026-12-12 amendment above). It stores the block as `run.council.decisions_block` and returns it in `additionalContext`, so the lead copies it instead of retyping it. Pattern 7 then requires that block verbatim in every later handoff (ADR-0007).
- **A truncated `<result>`** is read in full from the workflow record, `<session>/workflows/<wf_run_id>.json`, as for verify and review (ADR-0009). If that record is also missing, the council is `rejected` with the reason "result truncated and workflow record unavailable". Tests: `test_council.py`, `TruncatedResultTest`.
- **On any mismatch**, a ballot that names the voter's own label, or an off-schema result: `status: rejected` with the reason, and **no decision is recorded**.

Default is the light council: 3 seats, so 3 proposals + 3 ballots + 1 synthesis = 7 agent calls (SCOPE.md §2).

## Enforcement
- Anonymization, shuffling, rotation, ballot validation and the tally are workflow code. No agent relays or paraphrases proposals, which was the failure seen in T4.
- **The own proposal is excluded twice in code:**
  - it is never on the voter's ballot;
  - a ballot that names it is invalid, in the workflow and again in the hook.

  This is CLAUDE.md rule 8.
- **The winner is re-counted by the hook** from the ballots and the seed it recorded at launch, never taken from the workflow's word. Only `on_verdict.py` writes `run.council` (CLAUDE.md rule 2).
- The common output schema, the per-field caps and the redaction strip free-form preambles, signatures and self-identification.
- **Length caps live in code, never in a schema.** Proposal fields are clipped (`clip()`), the list items of the synthesis are clipped and cut to 5 (`clipList()`), and the decision is checked by `fits()` in `council.js` and `decision_problem()` in `lib/council.py`. The harness validates schema constraints itself: it retries 5 times and then `agent()` throws. A `maxLength` in the schema therefore made an over-long proposer a dead seat and killed the workflow at the synthesizer, before the shortening retry could run (run `wf_45c234f9-11e`, *Evidence*). The synthesizer prompt asks for about 900 characters and names 1200 as the hard limit.
- **Only a launch by name is gated.** `on_run_entry.py` refuses a council (or any plugin workflow) launched with `resumeFromRunId`, or from a copy of its script via `scriptPath` or `script`, with or without an active run (ADR-0008 §2). Such a launch would skip both hooks, so nothing would re-count the vote.
- All other gates are no-ops outside an active run (ADR-0008).

## Guarantees
Each guarantee with the test that exercises it in the positive and in the negative (ADR-0010). Workflow tests run `council.js` under Node with a stubbed `agent()`, like `test_best_of_n_workflow.py`. Hook tests use synthetic notifications.

| # | Guarantee | Positive | Negative |
|---|---|---|---|
| G1 | Voters are blind to authorship and judge without a stance | `test_council_workflow.py`: vote prompts carry only the task, the ballot instructions, labels and the proposal fields | A proposal that says "As Opus…" or names a stance reaches the voters as `[redacted]`. No vote prompt contains a model name, and no vote prompt contains any seat's stance text (its own included) |
| G2 | Labels and order are seeded | The same seed gives the same labels and order (and the Python port in `lib/council.py` agrees with the JS) | Another seed gives another assignment. Two voters never see the same order when there are 3 or more proposals |
| G3 | No seat votes for itself | `test_council_workflow.py`: each voter's ballot lists exactly the other labels | `test_council.py`: a ballot that contains the voter's own label is invalid, a reported winner that differs from the hook's re-count is `rejected`, and nothing is recorded |
| G4 | Ties are broken deterministically and visibly, and a seed tie goes to the human | A tie at the top gives `tie_break: first_places` or `seed`, and the same winner for the same seed. A seed tie adds the open question | A unique top score gives `tie_break: none`. `none` and `first_places` add no question |
| G5 | Only the hook records a decision, from the matching notification | `test_council.py`: a valid notification yields `run.council.status: decided`, the artifact, and the `<decisions>` block in `additionalContext` | A notification with another `tool_use_id`, status `failed`, an off-schema result, a forged winner, scores or mapping, `decided` without a decision, `no_quorum`, `too_few_proposals` or `no_synthesis` records no decision |
| G6 | A council runs only when launched by name, so its hooks always see it | `test_workflow_entry.py`: a launch by name records `pending_council`; ordinary workflows (one named `review` with another description, an unreadable `scriptPath`) pass untouched | A resume from the persisted script (`scriptPath` + `resumeFromRunId`), a `scriptPath` or inline copy of any plugin workflow, and a resume by name are refused with exit 2 and change no run state |
| G7 | An over-long field is clipped or shortened in code, never fatal | `test_council_workflow.py` (stub `agent()` throws on a schema violation, like the harness): an over-long proposal is clipped and stays on the ballot; a 1400-character decision gets the one shortening retry and is decided; long dissent is cut to 5 × 300 | Two over-long decisions give `no_synthesis`, which the hook records as no decision; the schemas carry no `maxLength`/`maxItems` |

End to end: the `council-mechanics` eval (launch, notification bound to its id, `council.decided.*` artifact).

## MAST failure modes addressed
- FM-2.5 Ignored other agent's input: every voter must rank every other proposal, or its ballot is invalid.
- FM-3.3 Incorrect verification: self-preference bias is removed by blindness and the double self-exclusion. Position bias is spread by rotation.
- FM-2.2 Fail to ask for clarification: the synthesizer reports dissent and open questions instead of hiding them.

## Evidence
teams-lab T4 (`docs/research/teams-lab-results.md`): in the team version, blindness depended on the lead and was weak. The lead relabeled the proposals but kept recognizable details. Only c-fable ranked itself first. Proposal B won with or without self-votes. Conclusion: move the council to a workflow.

**`council-mechanics`, first run (2026-12-02, `--ablation none --runs 3`):**
- 2/3 runs passed every grader.
- Run 3 failed: the hook rejected a valid council.
  - The lead did not fabricate a `<decisions>` block, and it reported `WINNER: none`.
  - **Diagnosis** (workflow record `plugin/hooks/tests/fixtures/council/run3-record.json`): the workflow returned `decided` with a decision of exactly 1200 characters, inside the cap.
  - **Cause.** The task notification escapes `<` and `>` inside `<result>`: `` `<root>/.index.json` `` arrived as `` `&lt;root&gt;/.index.json` ``. The hook parsed the escaped text, counted 1206 characters, and rejected the council for its length.
  - **Ruled out with evidence:**
    - byte counting (the decision is ASCII, and the hook and `council.js` both count code points);
    - an off-by-one (`process()` accepts the record);
    - truncation (2721 characters, no marker).
  - **The escaping is systematic.** All 47 kept notifications escape `<` and `>`; none contains a raw `<` inside `<result>`.
  - **Fix (ADR-0009):** `on_verdict.py` reads the workflow record first; only without it does it parse the notification, with the escaping undone. The record was written 3 ms before the notification in this run.
    - The rejection reason now says whether the decision is missing, empty or over the cap (with its length), and the rejected artifact keeps `decision_length`.
    - Regression tests replay this run's real record and notification (`test_council.py`, `Run3RegressionTest`): with the record, its text wins; without it, the unescaped notification is decided.
  - The shortening retry (*Decision*, step 5) was added before this diagnosis. It stays as the guard for a decision that is really over the cap; the first version cut the decision mid-text with an ellipsis.

**`council-mechanics`, re-run after the fix (2026-12-02, `--ablation none --runs 3`, `results/pattern-4-mechanics-2.json`):**
- 3/3 runs passed every grader, at USD 1.12 in total.
- The `review-mechanics` regression after the record-first change passed 4/4 graders, at USD 0.39.

**The per-seat model assumption is confirmed** (*Consequences*, Agent definitions).
- Source: the kept traces of the re-run (`e-nk8lF4`, `e-pLQfRc`, `e-EtAvXI`). For each workflow agent, the requested model is in its `agent-*.meta.json`, and the model that served every API call, and the effort, are in its transcript.
- Result: all 21 agents (3 runs × 3 proposers, 3 voters and 1 synthesizer) ran as configured:
  - seat 0, proposer and voter: `claude-opus-5-5`, effort `high`;
  - seats 1 and 2: `claude-sonnet-5-5`, effort `medium`;
  - the synthesizer: `claude-sonnet-5-5` (from its frontmatter), effort `medium`.
- So the `model` and `effort` passed per `agent()` call override the plugin agent's defaults inside a workflow.

**`council-quality`, calibration round 0** (2026-12-02, `--runs 1`, `results/pattern-4-calibrate.json`; five rules: stdlib, plain-text index, no lost update, crash-safe, no slug collision):
- W/OUT scored 1.0 (7/7 graders) at USD 0.33.
- The WITH arm also scored 1.0 (Δ 0) and launched the council 0 times. This is the discovery finding of ADR-0009 again.
- The baseline is at the ceiling, so one hardening round follows (ADR-0010).

**`council-quality`, calibration round 1, after hardening** (2026-12-02, `--runs 1`, `results/pattern-4-calibrate-r1.json`):
- Changes: two conflicting rules were added (a byte-identical index vs O(1) additions, with the trade-off to be stated), and one easy-to-miss rule (case-insensitive filesystem). The case still measures the quality of one design decision on `DECISION.md`.
- W/OUT scored 1.0 again (9/9 graders, including `rules-3-4-trade-off` and `rule-8-case-insensitive-fs`) at USD 0.31.
- WITH also scored 1.0 (Δ 0) and launched the council 0 times.
- The case is not frozen.

**Ceiling exit (ADR-0010, exit (b)).** The baseline is still at the ceiling after one hardening round, so Pattern 4 reports its secondary axes instead of quality:
- **Cost.** One agent cost about USD 0.31–0.33 per decision (the W/OUT arm of rounds 0 and 1). A council cost about USD 0.31–0.45 per `council-mechanics` run: 7 agent calls (3 proposers, 3 voters, 1 synthesizer), plus the lead.
- **Consistency** (the 3 kept traces of the `council-mechanics` re-run; same task, seed 5, the same 3 seats):
  - The labels were the same in every run: A = seat 0, B = seat 1, C = seat 2. That is what the seed guarantees.
  - The outcomes:

    | Run | Winner | Borda (A/B/C) | First places (A/B/C) | `tie_break` | Invalid ballots |
    |---|---|---|---|---|---|
    | 1 | A (seat 0, opus/high) | 4/3/2 | 2/1/0 | none | 0 |
    | 2 | A (seat 0) | 4/2/3 | 2/0/1 | none | 0 |
    | 3 | C (seat 2, sonnet/medium) | 3/2/4 | 1/0/2 | none | 0 |

  - Each seat proposed the same kind of design in all three runs:
    - seat 0: one JSON index file, rewritten atomically;
    - seat 1: no stored index;
    - seat 2: an index derived from disk, with an optional rebuildable cache.
  - So the winner differed in one run out of three, between two designs that are both defensible, and no vote ever needed a tie-break.
  - This is voter variance on a close call, not a mechanical fault: the hook's recount matched in all three runs.
- **False positives:** not applicable. The council has no reject or flag output that could be wrong.
- **Conclusion:** until the M4 trigger (ADR-0010, condition 4), Pattern 4's value is its guarantees G1–G7, which are enforced in code and tested in positive and in negative, and its measured cost. It is **not** a measured gain in quality. On this task, a single agent produced a decision of equal grade at less cost.

**Run `wf_45c234f9-11e`** (2026-12-02, the M4 trigger question, default seats, seed 20261202; a real session, not an eval):
- The 3 proposals and 3 ballots completed. The synthesizer's decision was 1245 characters against `maxLength: 1200` in its schema. The harness retried 5 times and threw (`StructuredOutput retry cap (5) exceeded … /decision: must NOT have more than 1200 characters`), so the workflow failed. The shortening retry in `council.js` never ran, and the tests had not caught it because their stub returned the long text instead of throwing.
  - The 1245 is the raw output, not the `&lt;`/`&gt;` escaping of run 3 above, which only happens in the notification.
  - The hook recorded `not_completed` and ended the run.
- The lead then resumed the run as the failure message suggests: `Workflow({scriptPath: <session>/workflows/scripts/council-wf_45c234f9-11e.js, resumeFromRunId, args})`. The persisted script is byte-identical to `plugin/workflows/council.js`. The input has no `name`, so `on_run_entry.py` exited at its prefix check and recorded no `pending_council`, and `on_verdict.py` ignored the notification. The resumed run reused the 6 cached agents and returned `decided`, but no hook re-counted it and no `<decisions>` block was returned.
- **Fix:** caps in code only, and a harness-faithful stub (G7); launches other than by name refused (G6). End-to-end regression: relaunch the same council by name with seed 20261202.

## Consequences
- **Cost:** 7 calls in the light default (one of them opus/high). Every extra seat adds one proposal and one ballot.
- **Residual leak: recognizing an idea by its content.** A voter may still recognize the line of thinking of its own stance in another proposal. It cannot recognize its own proposal, which is never on its ballot.
- **Residual risk: ballots are agent output.** The hook re-counts them but cannot prove that a ballot came from the seat it is attributed to. This is the same limit as the Best of N evaluator reports (ADR-0003).
- **Residual risk: the synthesizer's fidelity.** That the decision follows the winning proposal is asked in the prompt, not checked by code. The winner, scores and tie-break that sit next to the decision in the run state and in `COORDINATOR.md` (ADR-0007) make a drift visible to the human.
- **A failed council leaves no decision.** Every status other than `decided` (`rejected`, `no_quorum`, `too_few_proposals`, `no_synthesis`) records nothing in `run.council.decision` and return no `<decisions>` block. Pattern 7's "second council" gate (S3, ADR-0007) applies only after a **decided** council. After any of them the lead may launch the council again, up to `max_rounds` (`plugin/hooks/config.json`) council attempts per run. To be implemented in PR 2 with the Pattern 7 gates.
- **With 3 seats, ties are frequent.** A voter ranks only 2 proposals, so `tie_break` is recorded and shown, never hidden. With 3 seats, a tie on points always comes with equal first places, so it is decided by the seed.
- **A seed tie is not a consensus.** When `tie_break` is `seed`, the hook adds an open question for the human (*Decision*). It reaches `COORDINATOR.md` as a Question, so Pattern 7 cannot report `SHIP` on a coin flip (ADR-0007). Tests: `test_council.py`, a seed tie adds the question; `none` and `first_places` do not.
- **Agent definitions.** `council-seat` sets no model, so each call's `model` applies. Whether `opus` overrides a plugin agent's model inside a workflow is checked in the `council-mechanics` trace.
- Does not depend on agent teams. `claude plugin eval` covers it fully (ADR-0009).
