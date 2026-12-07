#!/usr/bin/env bash
# Negative probe of the quality-p1-reply-ranges rule graders: the fixture with a parse_reply that breaks
# each of rules 1-7.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
bash "$here/../p1-graders-ref/splice.sh" "$here/parse_reply.py"
