# Evals

`claude plugin eval` suites for this plugin (ADR-0009). They are maintainer tooling: installing the plugin
never runs them, and every run calls the API and costs money. `claude plugin eval` only accepts an eval dir
under the plugin root, so they live here and ship with the plugin.

| Case | Kind | Fixture |
|---|---|---|
| `verify-mechanics` | pattern 1 mechanics | synthetic |
| `lanes-mechanics` | pattern 2 mechanics | synthetic |
| `best-of-n-mechanics`, `best-of-n-quality` | pattern 3 | synthetic |
| `council-mechanics`, `council-quality` | pattern 4 | synthetic |
| `review-mechanics`, `review` | pattern 5 | synthetic |
| `super-team-mechanics` | pattern 7 mechanics | synthetic |
| `smoke` | pipeline check (M0) | synthetic |
| `q2-slash-lanes` | probe, never counted | synthetic |
| `quality-p1-reply-ranges` | pattern 1 quality | **private** |
| `p1-graders-ref`, `p1-graders-bug` | probes of the case above, never counted | **private** |
| `review-arxiv`, `review-arxiv-guided` | pattern 5 quality | **private** |

**Private** cases run on a frozen snapshot of one of the maintainer's own projects, built by
`scripts/build-eval-fixtures.sh` into `plugin/evals/fixtures/` (gitignored). Without it their scaffold stops
with a `missing fixture` message; they cannot be run from a fresh clone. They stay because ADR-0009 and
ADR-0010 cite their results. Every other case builds its own synthetic repository.

`trigger-discovery/prompts.json` feeds `scripts/trigger_eval.py`; `results/` is gitignored.
