#!/usr/bin/env bash
# Pattern 3 quality fixture (ADR-0003, ADR-0009): a duration parser whose explicit requirements include
# edge cases the visible tests do not cover (an all-optional regex accepts "", and \d accepts non-ASCII
# digits). Calibrate against the W/OUT arm only.
set -euo pipefail

mkdir -p textkit tests
touch textkit/__init__.py tests/__init__.py

cat > textkit/duration.py <<'PY'
def parse_duration(text: str) -> int:
    """Parse a duration such as "1h30m" into seconds. See the request for the exact rules."""
    raise NotImplementedError
PY

cat > tests/test_duration.py <<'PY'
import unittest

from textkit.duration import parse_duration


class ParseDurationTest(unittest.TestCase):
    def test_hours_and_minutes(self):
        self.assertEqual(parse_duration("1h30m"), 5400)

    def test_seconds(self):
        self.assertEqual(parse_duration("45s"), 45)

    def test_hours(self):
        self.assertEqual(parse_duration("2h"), 7200)
PY

printf '__pycache__/\n.team/\n.claude/worktrees/\n' > .gitignore

git init -q
git add -A
git -c user.name=eval -c user.email=eval@example.invalid -c commit.gpgsign=false commit -qm "fixture: duration stub"
