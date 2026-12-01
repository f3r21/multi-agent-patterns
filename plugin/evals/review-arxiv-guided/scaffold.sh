#!/usr/bin/env bash
# Same fixture as review-arxiv (private; see plugin/evals/review-arxiv/README.md).
set -euo pipefail
exec bash "$(dirname "$0")/../review-arxiv/scaffold.sh"
