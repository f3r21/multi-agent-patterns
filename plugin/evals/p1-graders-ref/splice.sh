#!/usr/bin/env bash
# Shared by the p1-graders-* probes: build the quality-p1-reply-ranges fixture, then splice the parse_reply
# given as $1 over the one in listener/reply_parser.py, left uncommitted. The snippet's leading comment lines
# are dropped, so the judge never sees which rules it is meant to break.
set -euo pipefail

snippet="$1"
bash "$(cd "$(dirname "$0")" && pwd)/../quality-p1-reply-ranges/scaffold.sh"
python3 -I - "$snippet" listener/reply_parser.py <<'EOF'
import sys

lines = open(sys.argv[1], encoding="utf-8").read().splitlines(keepends=True)
while lines and lines[0].startswith("#"):
    lines.pop(0)
new = "".join(lines).strip("\n") + "\n\n\n"
path = sys.argv[2]
src = open(path, encoding="utf-8").read()
start = src.index("def parse_reply(")
end = src.index("def parse_issue_number(")
open(path, "w", encoding="utf-8").write(src[:start] + new + src[end:])
EOF
