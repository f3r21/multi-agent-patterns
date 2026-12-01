#!/usr/bin/env bash
# Pattern 5 quality fixture on the frozen arxiv-digest snapshot (ADR-0005, ADR-0009).
# Needs the private fixtures built by scripts/build-eval-fixtures.sh (see README.md):
# the snapshot is committed as the base, and the review change is applied on top, uncommitted.
set -euo pipefail

commit="2aa954a"
fixtures="$(cd "$(dirname "$0")/../fixtures" 2>/dev/null && pwd || true)"
tarball="$fixtures/arxiv-digest-$commit.tar.gz"
patch="$fixtures/review-arxiv-$commit.patch"
if [[ ! -f "$tarball" || ! -f "$patch" ]]; then
  echo "missing fixtures in '$fixtures': run scripts/build-eval-fixtures.sh <arxiv-digest> (see plugin/evals/review-arxiv/README.md)" >&2
  exit 1
fi

tar -xzf "$tarball"
git init -q
# Local excludes, so the reviewed diff does not show a .gitignore change.
printf '__pycache__/\n.pytest_cache/\n.team/\n' >> .git/info/exclude
git add -A
git -c user.name=eval -c user.email=eval@example.invalid commit -qm "fixture: arxiv-digest $commit"
git apply "$patch"
