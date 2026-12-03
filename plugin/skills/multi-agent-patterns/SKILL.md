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
Check each criterion below against the user's request. Recommend `single-agent` only when **none** of
them is met; it is the default, not a tie-break between patterns.

## Decision tree (first match wins)
1. **`review`**: there is a diff to review before it is accepted.
   Cost: three specialists plus one verifier per finding; measured USD 1.66 vs 0.85 for one agent (ADR-0010).
2. **`council`**: the user lays out 2 or more concrete options with trade-offs and asks which to pick,
   **and** the choice has real consequences: cost, architecture, data, or hard to undo (a provider, a
   storage layout, an API shape, a migration strategy). A style or trivial choice does not count.
   Cost: about 7 agent calls; measured USD 0.31–0.45 per council vs 0.31–0.33 for one agent deciding
   alone (ADR-0010).
3. **`best-of-n`**: the user asks to try several approaches **that differ substantially** (not minor
   variants of one approach) and has a test or data to pick the best one (test cases, labelled
   examples, a benchmark). Without such a test or data, it does not apply.
   Cost: about N× plus one evaluator per candidate.
4. **`verify`**: the change is risky or hard to undo (deleting or migrating data, auth, money,
   concurrency), even in a single file, and the user does not want it called done until it is checked.
   Cost: about 2× (builder + one fresh verifier per round).
5. **`lanes`**: the change splits into independent subtasks whose files are disjoint (3 or more files).
   Not for sequential steps or tightly coupled parts. Cost: one agent per lane plus a verifier, within
   the 3–10× range.
6. **`single-agent`**: none of the above. This includes sequential or coupled work, fewer than ~3
   files with no risk, a single fix, a question, or a style or trivial choice.

Decide from the request. Read at most 3 files (Read, Glob or Grep) if you need to, then write the
PATTERN line. Do not explore further before it.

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
