# M4, PR 1: the discovery trigger and its measurement

Branch `m4-trigger-governance`, rebased on master (it includes PR #12 of the earlier repository: CI, `run_node()`, the schema
test, permissions). Already on the branch:
- the SOTA and the council decision (`docs/research/m4-trigger-sota.md`);
- ADR-0011;
- `lib/trigger.py` with the `idle` record;
- the confirmation gate in `on_run_entry.py`.

383 tests pass on macOS and Linux.

Source of truth: the `<decisions>` block in `docs/research/m4-trigger-sota.md` and ADR-0011.
Implement them; do not reinterpret them. Goal of this PR: answer M4's question, "does the model now
consider the patterns when the user does not name them?", with a measurement.

## Remaining work, in order

1. **Skill `multi-agent-patterns`** (`plugin/skills/multi-agent-patterns/SKILL.md`).
   - Decision tree from point 2 of the decision:
     - single agent by default;
     - lanes for disjoint independent subtasks;
     - verify for a risky change that needs a fresh verifier;
     - best-of-n for several designs plus a discriminating test;
     - council for an open choice with 2+ options;
     - review for a diff to review;
     - silence for sequential or coupled work, under ~3 files, or a single fix.
   - It only recommends and never calls Workflow or a pattern skill. Check that the gate exempts it.
   - It ends with one parseable line, `PATTERN: <name> | why: … | cost: …` (ADR-0011), and then
     `To run it, reply:` with the exact self-contained phrase the user can type to launch it (for example "lanza el consejo de
     modelos"). The phrase must be self-contained because every prompt that names no pattern clears
     the `idle` record.
   - Cost: use the token multipliers from the SOTA doc and cite them.
2. **Session rule** in `on_session_start.py`, with no new script.
   - A rule of about 300 characters: load the `multi-agent-patterns` skill before multi-file,
     multi-option or review work.
   - Injected on startup, clear and compact; resume keeps its current fork logic.
   - Tests for each event.
3. **Discovery eval.**
   - 30 prompts: 6 direct, 10 indirect, 10 near-miss, 4 unrelated. None names a pattern, except the
     direct ones.
   - You draft them and Fernando approves them. Split dev/held-out; write and freeze the held-out
     half before any calibration.
   - 3 runs per prompt, on Sonnet 5.5 and Opus 5.5. Stop after the first Skill or tool call, and
     score that first call in code. A hook running never counts.
   - Report:
     - the rate at which the skill fires on indirect prompts (provisional target ≥ 0.5);
     - whether the recommended pattern is correct;
     - false recommendations on near-miss prompts (provisional ceiling ≤ 10%).
   - Thresholds are recalibrated on dev only, then frozen (ADR-0010).
   - Compare the skill alone with skill + session rule. If the rule fails the gate, B (a tuned
     description) is the one hardening round, then the Ceiling exit applies.
   - First find out whether `claude plugin eval` can stop after the first call. If it cannot, propose
     the smallest harness that can, and estimate the cost before building anything.
4. **ADR-0011**: tick the guarantees as their tests land. Update the ADR-0010 table.

## Out of this PR (next PR)
- Governance: REGISTRY, CHANGELOG, FEEDBACK, the fleet skill.
- Usage metrics.
- The "To list" guarantees in ADR-0001, 0002, 0005 and 0006.
- P1 and P6 mechanics cases.

## Rules
- Plan mode first; list your questions.
- One commit per item.
- Before each commit, show `git diff --stat` and a 3-line summary, then commit.
- Stop before building the eval harness and before freezing the held-out prompts; Fernando approves both.
