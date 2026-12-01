# review-arxiv-listener (pattern 5, quality)

This case runs on a **private** fixture: a snapshot of the arxiv-digest repository plus an
uncommitted change with planted defects. Neither is published. The plugin repository holds
only this case's prompt, graders and scaffold. The graders describe behavior and do not
quote the fixture's code.

## Requirements
- A local checkout of the private arxiv-digest repository with commit `2aa954a` and the
  branch `eval/pattern-5-review` (the change under review, one commit on top of `2aa954a`).
- `scripts/build-eval-fixtures.sh` run against it. It writes, gitignored:
  - `plugin/evals/fixtures/arxiv-digest-2aa954a.tar.gz` (snapshot, no git history)
  - `plugin/evals/fixtures/review-arxiv-2aa954a.patch` (the change)

```bash
scripts/build-eval-fixtures.sh <path-to-arxiv-digest>
```

Without these files the scaffold exits with an error that names the missing fixtures.

## Running
Follow ADR-0009: calibrate on the baseline arm only, freeze (commit) the case, then measure.

```bash
claude plugin eval ./plugin --case review-arxiv-listener --runs 1 --scaffold \
  --allow-tools Bash Workflow Read Grep Glob --keep-temp --max-cost-usd 10 \
  --json plugin/evals/results/pattern-5-arxiv-calibrate.json
```

## Notes
- The listener tests need Python 3.14 and `requests`, `jinja2` and `pytest`. An eval workspace
  without them cannot run the tests, so a reviewer has to read the code. This applies equally
  to both arms.
- The planted defects and decoys are listed in the graders. Their exact locations are in the
  branch's single commit.
