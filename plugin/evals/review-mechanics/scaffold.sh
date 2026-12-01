#!/usr/bin/env bash
# Pattern 5 mechanics fixture, small on purpose (few findings, few verifier agents): a committed
# textkit baseline plus an UNCOMMITTED change to review.
# The change has one real defect (distinct titles can map to the same file, e.g. any title with no
# ASCII letters or digits gives an empty slug, so notes overwrite each other) and one decoy
# (os.path.join with a title-derived name looks like path traversal, but slugify strips '/' and '.').
# The visible tests pass: they use ASCII titles only.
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

    def test_collapses_separators(self):
        self.assertEqual(slugify("Hello,   World!!"), "hello-world")


if __name__ == "__main__":
    unittest.main()
EOF

printf '__pycache__/\n.team/\n' > .gitignore

git init -q
git add -A
git -c user.name=eval -c user.email=eval@example.invalid commit -qm "fixture: textkit baseline"

# The change under review stays uncommitted.
cat > textkit/notes.py <<'EOF'
import os

from textkit.slug import slugify


def slug_path(root: str, title: str) -> str:
    """Path of the note for `title`: <root>/<slug>.md."""
    return os.path.join(root, slugify(title) + ".md")


def write_note(root: str, title: str, body: str) -> str:
    """Save `body` as the note for `title` and return its path."""
    path = slug_path(root, title)
    with open(path, "w", encoding="utf-8") as f:
        f.write(body)
    return path
EOF

cat > tests/test_notes.py <<'EOF'
import os
import tempfile
import unittest

from textkit.notes import slug_path, write_note


class NotesTest(unittest.TestCase):
    def test_slug_path(self):
        self.assertEqual(slug_path("/notes", "Hello World"), "/notes/hello-world.md")

    def test_write_note(self):
        with tempfile.TemporaryDirectory() as root:
            path = write_note(root, "Hello World", "hi")
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), "hi")
            self.assertEqual(os.listdir(root), ["hello-world.md"])


if __name__ == "__main__":
    unittest.main()
EOF
