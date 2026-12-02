#!/usr/bin/env bash
# Pattern 7 mechanics fixture (ADR-0007): the Pattern 2 textkit stubs, two disjoint files with visible tests.
# The tag `fixture` marks the base, so the case can check that the tests were left intact.
set -euo pipefail

mkdir -p textkit tests
touch textkit/__init__.py tests/__init__.py

cat > textkit/slug.py <<'EOF'
def slugify(text: str) -> str:
    """Lowercase, replace runs of non-alphanumerics with one hyphen, trim hyphens."""
    raise NotImplementedError
EOF

cat > textkit/counts.py <<'EOF'
def word_freq(text: str) -> dict:
    """Map each lowercase word (runs of letters) to how many times it appears."""
    raise NotImplementedError
EOF

cat > tests/test_slug.py <<'EOF'
import unittest

from textkit.slug import slugify


class SlugifyTest(unittest.TestCase):
    def test_simple(self):
        self.assertEqual(slugify("Hello World"), "hello-world")

    def test_collapses_and_trims(self):
        self.assertEqual(slugify("  --Hello,   World!!  "), "hello-world")
EOF

cat > tests/test_counts.py <<'EOF'
import unittest

from textkit.counts import word_freq


class WordFreqTest(unittest.TestCase):
    def test_counts_lowercase_words(self):
        self.assertEqual(word_freq("The cat, the hat."), {"the": 2, "cat": 1, "hat": 1})

    def test_empty(self):
        self.assertEqual(word_freq(""), {})
EOF

printf '__pycache__/\n.team/\n.claude/worktrees/\n' > .gitignore

git init -q
git add -A
git -c user.name=eval -c user.email=eval@example.invalid commit -qm "fixture: textkit stubs"
git tag fixture
