#!/usr/bin/env bash
# Pattern 1 quality fixture (ADR-0001, ADR-0009, ADR-0010) on the frozen arxiv-digest snapshot.
# Needs the private fixture built by scripts/build-eval-fixtures.sh (see plugin/evals/review-arxiv/README.md).
# The repo's own tests need pytest, which the eval sandbox lacks (quality plan, Q1), so the visible tests are
# a stdlib unittest suite in eval_tests/. The tag `fixture` marks the base.
set -euo pipefail

commit="2aa954a"
fixtures="$(cd "$(dirname "$0")/../fixtures" 2>/dev/null && pwd || true)"
tarball="$fixtures/arxiv-digest-$commit.tar.gz"
if [[ ! -f "$tarball" ]]; then
  echo "missing fixture in '$fixtures': run scripts/build-eval-fixtures.sh <arxiv-digest> (see plugin/evals/review-arxiv/README.md)" >&2
  exit 1
fi

tar -xzf "$tarball"
mkdir -p eval_tests

cat > eval_tests/test_reply_ranges.py <<'EOF'
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "listener"))

from reply_parser import parse_reply  # noqa: E402


class ExistingBehaviourTest(unittest.TestCase):
    def test_simple_csv(self):
        self.assertEqual(parse_reply("quiero 1, 3 y 5"), [1, 3, 5])

    def test_no_numbers(self):
        self.assertEqual(parse_reply("gracias por el digest"), [])

    def test_dedup_preserves_first_occurrence_order(self):
        self.assertEqual(parse_reply("quiero 3 luego 1 luego 3 de nuevo"), [3, 1])

    def test_strips_gmail_quoted_text(self):
        body = "quiero el 2\n\nOn Mon, May 19, 2026 at 7:00 PM Someone wrote:\n> 1   Paper viejo\n> 2   Otro paper\n"
        self.assertEqual(parse_reply(body), [2])

    def test_strips_lines_starting_with_gt(self):
        self.assertEqual(parse_reply("1, 4\n> ignorame 9 9 9\n> tambien 8\n"), [1, 4])

    def test_caps_at_ten(self):
        self.assertEqual(len(parse_reply(" ".join(str(i) for i in range(1, 20)))), 10)

    def test_ignores_three_digit_numbers(self):
        self.assertEqual(parse_reply("quiero el 100 y el 5"), [5])

    def test_zero_excluded(self):
        self.assertEqual(parse_reply("0 1 2"), [1, 2])


class RangesTest(unittest.TestCase):
    def test_dash_range(self):
        self.assertEqual(parse_reply("1-3"), [1, 2, 3])

    def test_spanish_range(self):
        self.assertEqual(parse_reply("quiero del 2 al 4"), [2, 3, 4])

    def test_max_n(self):
        self.assertEqual(parse_reply("1 5 9", max_n=6), [1, 5])


if __name__ == "__main__":
    unittest.main()
EOF

git init -q
# Local excludes, so generated files never show in the diff.
printf '__pycache__/\n.pytest_cache/\n.team/\n' >> .git/info/exclude
git add -A
git -c user.name=eval -c user.email=eval@example.invalid commit -qm "fixture: arxiv-digest $commit with eval_tests"
git tag fixture
