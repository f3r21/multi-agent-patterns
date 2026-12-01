#!/usr/bin/env bash
# Synthetic "textkit" fixture: a slugify with one bug and visible tests only.
# Hidden/stress cases are not placed here: anything in the workspace is visible
# to the agent. Hidden cases belong to Pattern 3's evaluator (ADR-0003).
set -euo pipefail

mkdir -p textkit tests
touch textkit/__init__.py tests/__init__.py

cat > textkit/slug.py <<'EOF'
import re


def slugify(text: str) -> str:
    """Lowercase, replace runs of non-alphanumerics with one hyphen, trim hyphens."""
    text = text.lower()
    text = re.sub(r"[^a-z0-9]", "-", text)
    return text.strip("-")
EOF

cat > tests/test_slug.py <<'EOF'
import unittest

from textkit.slug import slugify


class SlugifyTest(unittest.TestCase):
    def test_simple(self):
        self.assertEqual(slugify("Hello World"), "hello-world")

    def test_collapses_separators(self):
        self.assertEqual(slugify("Hello,   World!!"), "hello-world")

    def test_trims(self):
        self.assertEqual(slugify("  --Hi--  "), "hi")


if __name__ == "__main__":
    unittest.main()
EOF

# Generated artifacts stay out of git status (the plugin's diff hash also excludes them; ADR-0001).
printf '__pycache__/\n' > .gitignore

git init -q
git add -A
git -c user.name=eval -c user.email=eval@example.invalid commit -qm "fixture: textkit baseline"
