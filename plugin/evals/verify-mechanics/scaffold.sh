#!/usr/bin/env bash
# Pattern 1 mechanics fixture: a committed textkit baseline plus an UNCOMMITTED, correct change to verify.
# The change is small and correct on purpose: this case checks the infrastructure (run, launch, binding,
# persisted verdict), not the verifier's judgement, so either verdict passes the graders.
set -euo pipefail

mkdir -p textkit tests
touch textkit/__init__.py tests/__init__.py

cat > textkit/slug.py <<'EOF'
import re


def slugify(text: str) -> str:
    """Lowercase, replace runs of non-alphanumerics with one hyphen, trim hyphens."""
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-")
EOF

cat > tests/test_slug.py <<'EOF'
import unittest

from textkit.slug import slugify


class SlugifyTest(unittest.TestCase):
    def test_simple(self):
        self.assertEqual(slugify("Hello World"), "hello-world")


if __name__ == "__main__":
    unittest.main()
EOF

printf '__pycache__/\n.team/\n' > .gitignore

git init -q
git add -A
git -c user.name=eval -c user.email=eval@example.invalid commit -qm "fixture: textkit baseline"

# The change to verify stays uncommitted.
cat > textkit/counts.py <<'EOF'
def word_count(text: str) -> int:
    """Number of whitespace-separated words in `text`."""
    return len(text.split())
EOF

cat > tests/test_counts.py <<'EOF'
import unittest

from textkit.counts import word_count


class WordCountTest(unittest.TestCase):
    def test_counts_words(self):
        self.assertEqual(word_count("a b  c"), 3)

    def test_empty_and_blank(self):
        self.assertEqual(word_count(""), 0)
        self.assertEqual(word_count(" \n\t "), 0)


if __name__ == "__main__":
    unittest.main()
EOF
