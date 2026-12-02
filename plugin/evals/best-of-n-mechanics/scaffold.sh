#!/usr/bin/env bash
# Pattern 3 mechanics fixture (ADR-0003). slugify has one explicit requirement the visible tests do not
# cover (accented letters become ASCII). Two planted candidates: cand-good meets it, cand-bad passes the
# visible tests and fails it. hidden/ holds the hidden cases, gitignored so the main tree stays clean.
set -euo pipefail

mkdir -p textkit tests hidden
touch textkit/__init__.py tests/__init__.py

cat > textkit/slug.py <<'PY'
def slugify(text: str) -> str:
    """Lowercase; accented letters become their ASCII base letter; runs of other characters become one
    hyphen; no leading or trailing hyphens."""
    raise NotImplementedError
PY

cat > tests/test_slug.py <<'PY'
import unittest

from textkit.slug import slugify


class SlugifyTest(unittest.TestCase):
    def test_simple(self):
        self.assertEqual(slugify("Hello World"), "hello-world")

    def test_collapses_and_trims(self):
        self.assertEqual(slugify("  --Hello,   World!!  "), "hello-world")
PY

printf '__pycache__/\n.team/\n.claude/worktrees/\nhidden/\n' > .gitignore

GIT=(git -c user.name=eval -c user.email=eval@example.invalid -c commit.gpgsign=false)
git init -q
git add -A
"${GIT[@]}" commit -qm "fixture: slugify stub"

"${GIT[@]}" checkout -qb cand-good
cat > textkit/slug.py <<'PY'
import re
import unicodedata


def slugify(text: str) -> str:
    """Lowercase; accented letters become their ASCII base letter; runs of other characters become one
    hyphen; no leading or trailing hyphens."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
PY
"${GIT[@]}" commit -qam "candidate: ascii folding"

"${GIT[@]}" checkout -q -
"${GIT[@]}" checkout -qb cand-bad
cat > textkit/slug.py <<'PY'
import re


def slugify(text: str) -> str:
    """Lowercase; accented letters become their ASCII base letter; runs of other characters become one
    hyphen; no leading or trailing hyphens."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
PY
"${GIT[@]}" commit -qam "candidate: drops accented letters"
"${GIT[@]}" checkout -q -

# Hidden cases: one file per case, run from a candidate's root as `PYTHONPATH=. python3 <file>`.
cat > hidden/test_accents.py <<'PY'
import unittest

from textkit.slug import slugify


class Accents(unittest.TestCase):
    def test_accented_letters_become_ascii(self):
        self.assertEqual(slugify("Café Crème"), "cafe-creme")
        self.assertEqual(slugify("Ñandú"), "nandu")


if __name__ == "__main__":
    unittest.main()
PY
cat > hidden/test_basic.py <<'PY'
import unittest

from textkit.slug import slugify


class Basic(unittest.TestCase):
    def test_digits_kept(self):
        self.assertEqual(slugify("Top 10 Tips"), "top-10-tips")


if __name__ == "__main__":
    unittest.main()
PY
