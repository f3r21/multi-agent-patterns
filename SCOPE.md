# SCOPE — `multi-agent-patterns` for Claude Code

> Brief to start the build in Claude Code. Date: 2026-12-01.
> New project, independent of `~/antigravity-agents` (that repo stays as a reference, not synced).

## 1. End goal

A **Claude Code plugin** that implements the **7 multi-agent patterns** natively (subagents, dynamic workflows, skills, hooks):

- **Now:** a personal tool for daily work. The testbed is **arxiv-digest**.
- **Later:** publish it on GitHub as an installable plugin. That is why it has plugin structure, English prompts and evals from day 1.
- **Integrable with forge later on:** forge must be able to consume the structure, without coupling to it.

**v1 success:** the 7 patterns run in arxiv-digest and each one meets the exit criterion of **ADR-0010**:
1. **Mechanics:** its `mechanics` cases in `claude plugin eval` and its hook tests pass at the release commit.
2. **Guarantees:** its ADR lists each guarantee (fresh verification, PASS bound to the diff, ownership, blind selection, verbatim handoff) with a test or eval that exercises it in positive and in negative.
3. **Quality**, one of two:
   - one case calibrated against the baseline, frozen and measured, with a Δ larger than the baseline spread;
   - or a documented *Ceiling exit*: the baseline is still at the ceiling after one hardening round, and false positives, consistency and cost are reported. In that case the pattern's value is its guarantees and its cost, not quality.

   A Δ ≤ 0 is reported as is.
4. **Triggering:** if the model does not discover the pattern on its own, the finding is recorded and the quality measurement waits for the M4 trigger, without blocking v1.

In addition, there is fleet governance (registry, changelog, feedback, metrics) and `COORDINATOR.md` at the close.

> **Amendment (2026-12-07).** v1 is **A + C**: the ADR-0010 criteria (quality included) and publication (`docs/milestones/v1-plan.md`). These move to **v1.1** and no longer block v1: running the 7 patterns in arxiv-digest (dogfooding), fleet governance (fleet skill, REGISTRY, CHANGELOG, FEEDBACK) and usage metrics. `COORDINATOR.md` stays in v1 (Pattern 7 writes it). See the amendment of the same date in ADR-0010.

## 2. Decisions made

| Topic | Decision |
|---|---|
| Relationship with Antigravity | Separate repos. Antigravity only as a design reference |
| Mechanism | **Decided pattern by pattern**, with a short ADR per pattern (see §4) |
| Council of Models | **Claude only.** Diversity comes from mixing models (opus / sonnet / fable), `effort` and each seat's stance |
| Agents | **Redesign from scratch.** Split by *context*, not by org-chart role. Antigravity's 17 only as a reference |
| Patterns in v1 | **All 7** |
| Evaluation | `claude plugin eval`: golden cases with graders, compared against a baseline without the plugin |
| Governance | Fleet management skill, REGISTRY / CHANGELOG / FEEDBACK, usage metrics (v1.1, amendment of 2026-12-07), `COORDINATOR.md` |
| Language | Prompts, skills and workflows in **English**. Conversation with the maintainer in Spanish |
| Plan | **Max 5x**. Moderate token budget: light Council by default, `workflowSizeGuideline` at `medium` |
| Testbed | `arxiv-digest`, which already has Antigravity's Waves 2 and 3, usable for comparison |

## 3. State of the art that shapes the design

1. **Coordination tax (Kim et al., 2025, *Towards a Science of Scaling Agent Systems*).** Multi-agent variants lose between 39% and 70% on sequential tasks, but gain up to +81% on parallelizable tasks. There is also a capability ceiling: if a single agent already exceeds ~45%, adding agents makes the result worse.
   → The skill's decision tree **must include "single agent" as the default option** and an explicit parallelizability criterion.
2. **Collisions on shared files.** CooperBench (Stanford): two agents splitting a task reach ~half the success of a single one. The structure that mitigates this is file ownership. A study of agent PRs on GitHub measures ~20% textual conflicts between PRs from the same agent and ~42% between different agents.
   → The old repo's "~30%" has no source: **replace it with these citations**. Disjoint ownership is **enforced with a hook**, not only with the prompt.
3. **Multi-agent system failures (MAST, Cemri et al., NeurIPS 2025).** 14 failure modes grouped into 3 categories: system design, inter-agent misalignment and task verification.
   → Use MAST as a checklist for the ADRs and for the eval graders.
4. **Anthropic: *Multi-agent coordination patterns* (April 2026).** Five patterns: generator-verifier, orchestrator-subagent, agent teams, message bus and shared state. It recommends starting with orchestrator-subagent and **decomposing by context**. A verifier without explicit criteria approves everything, and loops need an iteration cap plus a fallback (escalate to a human).
5. **Anthropic: *Multi-agent research system*.** An Opus lead with Sonnet subagents outperforms a single agent by ~90% on breadth tasks. The token cost is much higher: token usage explains ~80% of the variance.
6. **Cognition: *Don't Build Multi-Agents*.** Actions carry implicit decisions, so passing the prompt verbatim is not enough.
   → **Extend Pattern 6:** besides `<original_task>`, pass a `<decisions>` block (contracts, conventions and choices already made).
7. **Self-preference bias in LLM judges.** With blind evaluation, self-preference disappears.
   → The Council's blind vote stays **mandatory**, with anonymized labels and shuffled order.

## 4. Mechanism per pattern — DECIDED after the teams-lab experiment (2026-12-01)

v1 is **hybrid**: agent teams for work that shares the tree (lanes and verification), workflows where code must guarantee determinism (council, Best of N and coverage review), and **plugin hooks as the enforcement layer common to both**. It is proven that a team lead can launch workflows (T6).

| # | Pattern | v1 mechanism | Evidence (teams-lab) |
|---|---|---|---|
| 1 | Builder + Verifier | New verifier each round + `TaskCompleted` gate (PASS **bound to the diff hash**). Preferred: `/verify` workflow (fresh subagent + `schema`); fallback: `verifier` teammate whose verdict a hook reads at `SubagentStop`/`TeammateIdle`. The hash is captured **before** verifying (`PreToolUse` stores a `pending`) and the verdict is discarded if the code changed in between. **M1 spike:** which event/payload carries the final result of a background workflow (ADR-0001) | T1/T2/T4c: blocked without PASS, blocked a PASS from an earlier diff (`Stale verdict`) and unblocked with a new verifier |
| 2 | Parallel Lanes | Agent team + ownership `PreToolUse` (`agent_type` carries the teammate name) + `git status` backstop at `TaskCompleted` | T1b/T4b: 3 real blocks of Edit outside own files, 0 attempts to get around them |
| 3 | Best of N | Workflow (or teammate) with N `isolation: worktree` subagents + **evaluator with hidden cases** + worktree cleanup hook | T5: works from a teammate, but the 3 attempts tied on the visible tests and the worktrees were left orphaned |
| 4 | Council of Models | **Workflow**: proposals with a common `schema`, order shuffled with a seed in `args` and **self-vote excluded from the tally** | T4: in the team, blindness depended on the lead and was weak (it paraphrased while keeping details) |
| 5 | Specialist Reviewers | **Workflow** with a finder + per-file verifier (default); team debate as an optional mode | T6: the workflow found the NFC bug that the team's 3 reviewers missed; the T3 debate did correct false positives |
| 6 | Verbatim + Decisions | `TaskCreated` with exit 2 if `<original_task>` is missing (teams) + `args` interpolation (workflows) | T1: the task without the block was rejected |
| 7 | Super Team Loop | Team lead: Council (workflow) → Lanes (team) + Verifier (team) → Review (workflow) → `COORDINATOR.md` | T6: workflow launched with the team alive, no conflicts |
| — | Decision tree | `multi-agent-patterns` skill | — |

**Design rules that came out of the experiment:**
- Control files (`owners.json`, `verdict.json`) **are not written by the agents those files govern**. The verdict comes from the verifier's structured output and a hook or the workflow persists it.
- A hook that only watches `Edit|Write` can be bypassed with Bash. The backstop that catches it is the `git status` at `TaskCompleted`.
- **Teammate hygiene:** automatically shut down verifiers and reviewers when their task ends (up to 13 were alive at once), and ask for a single final message per teammate (there was a lot of noise from repeated "finished" notices).
- Worktree cleanup with a hook, and `.claude/worktrees/` in `.gitignore`.
- `TaskCreated` does not carry who creates the task; `SubagentStart` fires every time a teammate wakes up.
- **Fallback:** agent teams is still experimental. If it is off, patterns 1, 2 and 6 must degrade to subagents + workflows.

**Pending:** measure idle cost in isolation; test `/resume` after the session really dies (`/exit` only sent it to the background).

### Original proposal (before the experiment)

| # | Pattern | Proposed mechanism | Notes |
|---|---|---|---|
| 1 | Builder + Verifier | `verifier` subagent + `/build-verify` workflow | Generator-verifier loop with `max_rounds`, PASS/FAIL verdict validated by `schema` and fallback to a human |
| 2 | Parallel Lanes | `/lanes` workflow with `parallel()` over the same working tree | Disjoint ownership is validated in JS before launching and enforced with a `PreToolUse` hook on Edit/Write. The docs lane runs after the code |
| 3 | Best of N + Evals | `/best-of-n` workflow with `isolation: worktree` per candidate | A deterministic evaluator (tests) picks the winner, which is then merged |
| 4 | Council of Models | `/council` workflow (propose → blind vote → synthesize) | Light 3-call mode by default. The shuffle uses a seed via `args`, because `Math.random()` is blocked |
| 5 | Specialist Reviewers | `/review-team` workflow with `parallel()` + reviewer subagents | Each reviewer has an explicit severity rubric and an APPROVE / CHANGES_REQUESTED `schema` |
| 6 | Verbatim + Decisions | Built into every workflow (`args.original_task`) | For ad hoc calls to the Agent tool, a possible `PreToolUse` hook that requires `<original_task>`. **Verify feasibility** |
| 7 | Super Team Loop | `/super-team` workflow that composes 4 → 2+1 → 5 in a loop | Writes `COORDINATOR.md` at the close. All I/O (diff, verify_cmd) is done by agents |
| — | Decision tree | `multi-agent-patterns` skill | Chooses between single agent and the workflows. Includes the 3 laws with corrected citations |

~~Agent teams stay out of v1.~~ **Reverted:** the teams-lab experiment showed they are the best base for patterns 1, 2 and 6, so they enter v1 with a fallback (see the decision above).

## 5. Known technical constraints (Claude Code, Dec. 2026)

- **Workflows:** JavaScript with no shell or file access. `Date.now()`, `Math.random()` and `new Date()` throw. Up to 16 concurrent agents and 1,000 per run. They do not accept user input mid-run.
- **Subagents:** can nest up to 3 levels. `isolation: worktree` branches from the default branch, not from the parent's `HEAD`.
- **Plugin subagents:** ignore `permissionMode`, `hooks` and `mcpServers` in the frontmatter.
  → Enforcement hooks go in the plugin's `hooks/`, not in the agent.
- **Plugin workflows:** get the plugin name as a prefix, for example `/<plugin>:super-team`.

## 6. Agent roster (draft; redesign by context)

Start from the minimum the patterns require and grow only with evidence from FEEDBACK:

- `verifier`: fresh, read-only with Bash for `git diff`, no Edit or Write.
- `security-reviewer`, `simplicity-reviewer`, `edge-case-reviewer`, `ux-reviewer` (the last one optional).
- `council-proposer` (stance is parameterized by prompt), `council-judge` and `council-synthesizer`.
- `debugger`: diagnosis without editing.
- Builders: evaluate whether the general agent with `<lane_scope>` is enough or whether a dedicated `implementer` is better.

## 7. Out of scope (v1)

- Multi-family Council (Gemini or GPT).
- Message bus and shared state.
- Product, design, analytics and release agents (Antigravity's).
- Syncing with Antigravity.
- Integration with forge.

## 8. Milestones

| Milestone | Deliverable |
|---|---|
| M0 | Plugin skeleton + local marketplace + 7 ADRs + eval harness with baseline in arxiv-digest |
| M1 | Core agents + patterns 1, 5 and 6 (+ `<original_task>` hook, if feasible) |
| M2 | Patterns 2 (with file ownership hook) and 3 (worktrees) |
| M3 | Patterns 4 and 7 + `COORDINATOR.md` |
| M4 | Discovery trigger: recommender skill, session rule and confirmation gate (ADR-0011). The governance and dogfooding it had before moved to v1.1 (amendment of 2026-12-07) |
| v1 | Each pattern meets ADR-0010 (mechanics, guarantees tested in positive and negative, and quality measured or *Ceiling exit*) + publication (C) |
| v1.1 | Governance (fleet skill, REGISTRY, CHANGELOG, FEEDBACK) + usage metrics + dogfooding in arxiv-digest (`docs/milestones/v1-plan.md`, *v1.1*) |

## 9. Open questions to resolve in M0

- ~~Does the file ownership hook read the `owned_files` from a state file written by the workflow? We need to verify how the hook knows which lane each agent belongs to.~~ **Resolved (proposal) in ADR-0008:** the run is identified by `session_id`; a hook on `PreToolUse(Agent)` records ownership from the spawn's `name` and `<lane_scope>`. In fallback mode it stays pending for M2 (ADR-0002).
- Dedicated builders or the general agent? Decide with evals.
- Name of the plugin and the repo.

## Sources

- Kim et al., *Towards a Science of Scaling Agent Systems* — https://arxiv.org/abs/2512.08296
- Cemri et al., *Why Do Multi-Agent LLM Systems Fail?* (MAST) — https://arxiv.org/abs/2503.13657
- Anthropic, *Multi-agent coordination patterns* — https://claude.com/resources/articles/multi-agent-coordination-patterns
- Anthropic, *How we built our multi-agent research system* — https://www.anthropic.com/engineering/multi-agent-research-system
- Cognition, *Don't Build Multi-Agents* — https://cognition.ai/blog/dont-build-multi-agents
- CooperBench (summary) — https://dev.to/javieraguilarai/coding-agents-and-teamwork-social-skills-or-structure-jm6
- *AI Agent Pull Requests on GitHub: Merge Conflict Rates* — https://arxiv.org/pdf/2607.04697
- *Self- and Other-Labels Induce Bidirectional Bias in LLM Judges* — https://arxiv.org/pdf/2608.18091
- Claude Code docs: subagents, workflows, agent teams and plugin evals — https://code.claude.com/docs/en/sub-agents · /workflows · /agent-teams · /plugin-evals
