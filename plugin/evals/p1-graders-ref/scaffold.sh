#!/usr/bin/env bash
# Positive probe of the quality-p1-reply-ranges rule graders: the fixture with the reference parse_reply.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
bash "$here/splice.sh" "$here/parse_reply.py"
