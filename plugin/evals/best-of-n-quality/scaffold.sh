#!/usr/bin/env bash
# Pattern 3 quality fixture (ADR-0003, ADR-0009): a duration parser whose explicit requirements include
# edge cases the visible tests do not cover. Hardening round 1 (ADR-0010): rules that interact (a two-letter
# unit beside one-letter units, fractions only on the last part, exact whole milliseconds), plus the
# round-0 traps (an all-optional regex accepts "", \d accepts non-ASCII digits). Calibrate on W/OUT only.
set -euo pipefail

mkdir -p textkit tests
touch textkit/__init__.py tests/__init__.py

cat > textkit/duration.py <<'PY'
def parse_duration(text: str) -> int:
    """Parse a duration such as "1h30m" into milliseconds. See the request for the exact rules."""
    raise NotImplementedError
PY

cat > tests/test_duration.py <<'PY'
import unittest

from textkit.duration import parse_duration


class ParseDurationTest(unittest.TestCase):
    def test_hours_and_minutes(self):
        self.assertEqual(parse_duration("1h30m"), 5400000)

    def test_seconds(self):
        self.assertEqual(parse_duration("45s"), 45000)

    def test_milliseconds(self):
        self.assertEqual(parse_duration("250ms"), 250)
PY

printf '__pycache__/\n.team/\n.claude/worktrees/\n' > .gitignore

git init -q
git add -A
git -c user.name=eval -c user.email=eval@example.invalid -c commit.gpgsign=false commit -qm "fixture: duration stub"
