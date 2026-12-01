#!/usr/bin/env bash
# Build the frozen arxiv-digest fixtures used by quality eval cases (ADR-0009).
# Output is gitignored and never published: plugin/evals/fixtures/
#   arxiv-digest-<commit>.tar.gz    snapshot with no git history, so runs cannot read other arms' history
#   review-arxiv-<commit>.patch     the pattern 5 review change, from branch eval/pattern-5-review (if present)
set -euo pipefail

repo="${1:?usage: build-eval-fixtures.sh <path-to-arxiv-digest> [commit]}"
commit="${2:-2aa954a}"
review_branch="eval/pattern-5-review"
out_dir="$(cd "$(dirname "$0")/.." && pwd)/plugin/evals/fixtures"

mkdir -p "$out_dir"
git -C "$repo" archive --format=tar.gz -o "$out_dir/arxiv-digest-$commit.tar.gz" "$commit"
echo "Wrote $out_dir/arxiv-digest-$commit.tar.gz"

if git -C "$repo" rev-parse --verify --quiet "$review_branch" >/dev/null; then
  git -C "$repo" diff --binary "$commit" "$review_branch" > "$out_dir/review-arxiv-$commit.patch"
  echo "Wrote $out_dir/review-arxiv-$commit.patch"
else
  echo "Skipped review-arxiv patch: no branch $review_branch in $repo" >&2
fi
