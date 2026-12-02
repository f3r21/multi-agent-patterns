#!/usr/bin/env bash
# Pattern 4 fixture (ADR-0004), shared by council-mechanics and council-quality: a committed textkit
# whose notes are stored one file per slug. The cases ask for a design decision about a notes index,
# not for code, so nothing is left uncommitted.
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

printf '__pycache__/\n.team/\n' > .gitignore

git init -q
git add -A
git -c user.name=eval -c user.email=eval@example.invalid commit -qm "fixture: textkit notes"
