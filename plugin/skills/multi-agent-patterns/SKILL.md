---
name: multi-agent-patterns
description: Decides whether a task needs a multi-agent pattern (parallel lanes, a fresh verifier, best of N, a blind council, specialist review) or one agent, and tells the user how to launch it. Use before multi-file, multi-option or review work. Only recommends; it never launches a pattern and opens no run.
---

# Should this task use a multi-agent pattern?

This skill **only recommends**. Never call the Workflow tool or a pattern skill from it: a plugin hook
refuses any pattern launch the user has not named in their latest prompt. The user decides.

## Default: a single agent
Multi-agent costs **3–10× the tokens** of one agent (Anthropic, *When to use multi-agent systems*), and
about **15×** for a research-style system (Anthropic, *multi-agent research system*). On sequential tasks
every multi-agent variant loses 39–70%; only parallelizable work gains (Kim et al. 2025, arXiv 2512.08296).
Recommend a pattern only when one branch below clearly applies. When in doubt, a single agent.

## Decision tree (first match wins)
1. **Silence → `single-agent`** when the work is sequential, its parts are tightly coupled, it touches
   fewer than ~3 files, or it is a single fix.
2. **`lanes`**: the change splits into independent subtasks whose files are disjoint.
   Cost: one agent per lane plus a verifier, within the 3–10× range.
3. **`verify`**: a risky change that must be checked by a fresh, independent verifier before it counts
   as done (auth, data migration, concurrency, money, wide refactor).
   Cost: about 2× (builder + one fresh verifier per round).
4. **`best-of-n`**: several designs are plausible **and** a discriminating test (hidden or generated
   cases) can tell a better one from a worse one. Without such a test, do not recommend it.
   Cost: about N× plus one evaluator per candidate.
5. **`council`**: an open design choice with 2 or more defensible options (architecture, API shape,
   migration strategy). Cost: about 7 agent calls; measured USD 0.31–0.45 per council vs 0.31–0.33 for
   one agent deciding alone (ADR-0010).
6. **`review`**: there is a diff to review before it is accepted.
   Cost: three specialists plus one verifier per finding; measured USD 1.66 vs 0.85 for one agent (ADR-0010).

## Output
End your answer with exactly one line in this form, in English:

`PATTERN: <single-agent|lanes|verify|best-of-n|council|review> | why: <one sentence> | cost: <multiplier>`

- For `single-agent`, stop there and go on with the task yourself.
- For a pattern, add one more line. Write its lead-in in the user's language and the phrase exactly as
  listed below, in the user's language (English or Spanish). The phrase names the pattern, so it confirms
  the launch on its own. Then stop and wait for the user.

Launch phrases:
- lanes: To run it, reply: "run the parallel lanes"
- lanes: To run it, reply: "lanza los carriles paralelos"
- verify: To run it, reply: "run build-verify"
- verify: To run it, reply: "lanza el verificador fresco"
- best-of-n: To run it, reply: "run best of n"
- best-of-n: To run it, reply: "lanza el mejor de n"
- council: To run it, reply: "run the blind council"
- council: To run it, reply: "lanza el consejo de modelos"
- review: To run it, reply: "run the specialist reviewers"
- review: To run it, reply: "lanza la revisión de especialistas"
