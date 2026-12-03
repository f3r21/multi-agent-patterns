# M4 trigger: state of the art (2026-12-02)

Input for the M4 trigger decision (council run). Question: how should the plugin get the model
to consider a multi-agent pattern when the user does not name it? Context: in M1–M3 the model
launched 0 workflows unless the prompt named the pattern (SCOPE.md §1.4, ADR-0010 condition 4).

## 1. Skill discovery in Claude Code: measured rates

| Source | Setup | Result |
|---|---|---|
| TDS study, 26 skills, Haiku/Sonnet/Opus 5.5, Claude Code 2.1.316, 2,808 runs | Original descriptions | Direct wording fires 8% / 58% / 79%; **indirect wording (no shared words) 0% / 19% / 27%, 15% pooled**. Near-miss false fires: 0/972 |
| same | "Pushy" description (one sentence appended) | Indirect 15% → 20% (+5.2 pts, CI 2.2–8.3); Haiku +0. Pre-registered ≥10-pt gain **not** supported |
| same | SessionStart hook that tells Claude to check skills first (superpowers) | Indirect 15% → **62%** (Sonnet 19→92, Opus 27→53, Haiku 0→42); direct 49→85%. Cost: near-misses loaded a *neighbor* skill 75/324 vs 43/324 |
| Scott Spence / claude-skills-cli | No hook / simple reminder hook / "forced-eval" UserPromptSubmit hook (explicit YES/NO per skill before acting) | ~20% / ~50% / **84%** (blog numbers, not a controlled study) |
| Community (diet103 showcase, hyperpowers `skill-rules.json`) | UserPromptSubmit keyword/intent/file-path matcher injects "USE these skills" | Reported "night and day", no numbers. Keyword matching described as brittle |

Takeaways:
- A good description alone will not solve discovery for *indirect* prompts, which is exactly our case
  (users describe the task, not the pattern).
- Hook-injected context is the lever with the largest measured effect. Its main cost is false
  loads of neighbouring skills, not false fires of the target.
- Results are model- and version-specific; every source says to re-measure after any change.

## 2. Known hook caveats (Claude Code issue tracker, 2026)
- `additionalContext` from UserPromptSubmit/SessionStart was silently dropped in several builds
  (VS Code, Windows, plugin hooks: #12151, #20659, #49063, #52876, #69848). Most are closed as fixed, but it has regressed more than once.
- Hook output reaches the model inside a wrapper the model treats as low-authority (#27365, open).
- `additionalContext` accumulated in history instead of being ephemeral (#40216, fixed May 2026).
- `systemMessage` from UserPromptSubmit does not render in the Desktop app / VS Code (#78266, open,
  Jul 2026). The terminal TUI renders it. (Our M3 row 12 "sandbox reminder visible" is related.)
=> Whatever we inject must be verified end to end by the eval (did the Skill call happen?), not
   assumed from the hook running.

## 3. When multi-agent helps (decision criteria for the tree)
- **Anthropic, "When to use multi-agent systems"**: only three situations win: context pollution,
  parallelizable independent subtasks, specialization (too many tools or conflicting behaviours).
  Split by *context*, not by problem type (planning/impl/test/review split is an anti-pattern).
  Don't split sequential phases or tightly coupled components. Need clear verification points.
  Cost 3–10× tokens; not necessarily faster. "Start with the simplest approach that works."
- **Anthropic research system**: multi-agent ≈ 15× chat tokens; it works mainly by spending more
  tokens; effort-scaling rules are written into the lead's prompt.
- **Google/MIT, "Towards a Science of Scaling Agent Systems"** (arXiv 2512.08296, 180 configs):
  parallelizable tasks +81% (centralized), sequential tasks −39% to −70% for every MAS variant;
  tool-heavy tasks pay a coordination tax; capability saturation (diminishing returns once the
  single agent is already strong); error amplification 17.2× independent vs 4.4× centralized.
  A model on measurable task properties (decomposability, sequential dependencies, tool count)
  picks the best architecture for 87% of held-out configs.
- **MAST** (Berkeley, 1,600+ traces, 14 failure modes): MAS gains over single agent or plain
  best-of-N are often minimal; failures cluster in system design, inter-agent misalignment, and
  verification. Supports our "single agent by default" and hook-enforced verification.
- **Learned routers** (MasRouter ACL 2025, RouterHGC ACL 2026, ProgRouter 2026): pick collaboration
  mode + roles + model per query. They need training data we don't have, so they are out of scope
  for v1. The idea of "routing = mode choice before anything runs" is the same as our tree.

## 4. How the field measures triggering
- agentskills.io / Anthropic skill-creator: ~20 queries (8–10 should-trigger, 8–10 should-not),
  3 runs each, trigger rate per query, pass threshold 0.5. Best positives are ones where the
  connection is *not obvious* from the wording.
- TDS study adds: 4 classes (direct, indirect, near-miss, unrelated), score the **first tool call**
  in code, report intervals that resample prompts, read the misses.
- agent-exam: kill the run right after the first skill invocation, so a trigger case is cheap.

## 5. Options for the council
A. Skill only, description tuned with a trigger eval.
B. Skill + UserPromptSubmit heuristic suggester: cheap deterministic rules; when they match, emit
   `systemMessage` (user) + `additionalContext` "consider running the decision tree"; anti-nag.
C. Skill + SessionStart injection of a short routing rule ("before multi-file or multi-option
   work, run the decision tree"), superpowers-style; no per-prompt logic.
D. Forced-eval UserPromptSubmit: on every prompt, require an explicit YES/NO "does this need a
   pattern?" before acting. Highest reported rate, costs tokens and attention on every prompt.
E. LLM classifier in the hook (`claude -p --model haiku`): better recall, adds latency/cost to
   every prompt and a model call inside a control path.
Combinations are allowed (e.g. C + B).

## 6. Constraints from this repo
- Rule 1: enforcement in hooks/code. Rule 2: agents never write control files.
- One hook script per event: UserPromptSubmit is `on_verdict.py`; SessionStart is whatever exists.
- The trigger must never launch a pattern by itself (cost; Max 5x plan). It recommends; the user confirms.
- Single agent by default (SCOPE §3.1). False alarms on small tasks are a real cost (3–15× tokens).
- Measurement follows ADR-0010: calibrate → freeze → measure, one hardening round, Ceiling exit.

## Sources
- https://towardsdatascience.com/a-session-start-hook-raised-claude-code-skill-firing-from-15-to-62/
- https://scottspence.com/posts/how-to-make-claude-code-skills-activate-reliably
- https://deepwiki.com/spences10/claude-skills-cli/2.3-hook-system-and-skill-activation
- https://agentskills.io/skill-creation/optimizing-descriptions
- https://agent-exam.readthedocs.io/en/latest/design/triggers.html
- https://claude.com/blog/building-multi-agent-systems-when-and-how-to-use-them
- https://www.anthropic.com/engineering/multi-agent-research-system
- https://research.google/blog/towards-a-science-of-scaling-agent-systems-when-and-why-agent-systems-work/
- https://arxiv.org/abs/2512.08296
- https://arxiv.org/abs/2503.13657 (MAST)
- https://arxiv.org/abs/2502.11133 (MasRouter)
- https://github.com/anthropics/claude-code/issues/27365 , #49063, #52876, #40216, #78266, #12151

## Council decision
Pattern 4 council, 2026-12-02. Workflow run `wf_0c62f88d-13c`, pattern run `69c9232e-7e44-4fa8-bb3f-38cc56a68c4f-2`,
default seats, seed 20261202. Artifact: `.team/runs/artifacts/69c9232e-7e44-4fa8-bb3f-38cc56a68c4f-2/council.decided.tie-none.json`.
Borda A 4, B 3, C 2 (first places 2/1/0), tie-break none, 0 invalid ballots. Winner A = seat 0 (opus/high).

<decisions>
Council decision (proposal A):
Adopt option C plus M4 skill `multi-agent-patterns`, which only recommends. Add B (tuned description) only if C fails the gate.
1. Extend on_session_start.py (no new script): on startup, clear and compact, inject a ~300-char rule to load the skill before multi-file, multi-option or review work. Resume keeps its fork logic.
2. Tree defaults to single agent. Recommend only for: disjoint independent subtasks (lanes); risky change needing a fresh verifier (verify); several designs plus discriminating test (best-of-n); open choice, 2+ options (council); diff to review (review). Sequential, coupled, under ~3 files or single fix: silence. Output one line, pattern and why.
3. on_run_entry.py denies a plugin Workflow launch unless the latest user prompt names that pattern or its command. No new control files.
4. Per ADR-0010: 30 prompts (direct 6, indirect 10, near-miss 10, unrelated 4), 3 runs, 2 models; score first tool call in code, kill after first Skill call. Report skill fired (indirect >=0.5), pattern correct, near-miss false rec <=10%. Hook execution never counts.
</decisions>
