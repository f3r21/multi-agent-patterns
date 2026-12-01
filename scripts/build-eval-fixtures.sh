#!/usr/bin/env bash
# Build the frozen arxiv-digest snapshot used by quality eval cases (ADR-0009).
# The snapshot has no git history, so runs cannot read other arms' history.
# Output is gitignored: plugin/evals/fixtures/arxiv-digest-<commit>.tar.gz
set -euo pipefail

repo="${1:?usage: build-eval-fixtures.sh <path-to-arxiv-digest> [commit]}"
commit="${2:-2aa954a}"
out_dir="$(cd "$(dirname "$0")/.." && pwd)/plugin/evals/fixtures"

mkdir -p "$out_dir"
git -C "$repo" archive --format=tar.gz -o "$out_dir/arxiv-digest-$commit.tar.gz" "$commit"
echo "Wrote $out_dir/arxiv-digest-$commit.tar.gz"
