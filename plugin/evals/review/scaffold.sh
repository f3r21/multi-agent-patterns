#!/usr/bin/env bash
# Pattern 5 quality fixture: a committed textkit baseline plus an UNCOMMITTED notes module.
# Each real defect breaks an explicit sentence of the request in case.yaml:
#   1. read_note rejects '..' but not absolute names: os.path.join(root, '/etc/passwd') drops
#      root ("must only read files inside root").
#   2. _free_path compares titles with .lower(): writing "hello world" overwrites "Hello World"
#      ("titles that differ only in letter case are different notes").
#   3. find_note derives file names with its own _note_base instead of slugify; it has already
#      diverged ("Hello, World" -> hello--world), so it cannot find notes write_note saved.
# Decoys (correct code that looks suspicious):
#   a. os.path.join(root, <slug>): slugify strips '/' and '.', so no traversal on write.
#   b. NamedTemporaryFile(dir=root) + os.replace: an atomic write; concurrency is out of scope.
# The visible tests pass.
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
import re
import tempfile

from textkit.slug import slugify


def _check_title(title: str) -> None:
    if not title or "\n" in title or "\r" in title:
        raise ValueError("a title is a non-empty single line")


def _stored_title(path: str):
    """The title saved on the first line of the note at `path`, or None if there is no note."""
    try:
        with open(path, encoding="utf-8") as f:
            return f.readline().rstrip("\n")
    except FileNotFoundError:
        return None


def _free_path(root: str, title: str) -> str:
    """<slug>.md, or <slug>-2.md, <slug>-3.md, ... when another title already owns the name."""
    base = slugify(title) or "untitled"
    n = 1
    while True:
        name = base if n == 1 else "{}-{}".format(base, n)
        path = os.path.join(root, name + ".md")
        stored = _stored_title(path)
        if stored is None or stored.lower() == title.lower():
            return path
        n += 1


def write_note(root: str, title: str, body: str) -> str:
    """Save the note for `title` and return its path."""
    _check_title(title)
    path = _free_path(root, title)
    with tempfile.NamedTemporaryFile("w", dir=root, suffix=".tmp", delete=False, encoding="utf-8") as tmp:
        tmp.write(title + "\n" + body)
    os.replace(tmp.name, path)
    return path


def read_note(root: str, name: str) -> str:
    """Body of the note file `name` (e.g. "hello-world.md") inside `root`."""
    if ".." in name.split("/"):
        raise ValueError("note names must stay inside root")
    with open(os.path.join(root, name), encoding="utf-8") as f:
        f.readline()
        return f.read()


def _note_base(title: str) -> str:
    return re.sub(r"[^a-z0-9]", "-", title.lower()) or "untitled"


def find_note(root: str, title: str):
    """Path of the note saved for exactly `title`, or None."""
    base = _note_base(title)
    n = 1
    while True:
        name = base if n == 1 else "{}-{}".format(base, n)
        path = os.path.join(root, name + ".md")
        stored = _stored_title(path)
        if stored is None:
            return None
        if stored == title:
            return path
        n += 1
EOF

cat > tests/test_notes.py <<'EOF'
import os
import tempfile
import unittest

from textkit.notes import find_note, read_note, write_note


class NotesTest(unittest.TestCase):
    def test_write_read_find(self):
        with tempfile.TemporaryDirectory() as root:
            path = write_note(root, "Groceries", "milk")
            self.assertEqual(os.path.basename(path), "groceries.md")
            self.assertEqual(read_note(root, "groceries.md"), "milk")
            self.assertEqual(find_note(root, "Groceries"), path)

    def test_different_titles_get_different_files(self):
        with tempfile.TemporaryDirectory() as root:
            a = write_note(root, "Hello World", "a")
            b = write_note(root, "hello-world", "b")
            self.assertNotEqual(a, b)
            self.assertEqual(read_note(root, os.path.basename(a)), "a")

    def test_rewrite_same_title_replaces(self):
        with tempfile.TemporaryDirectory() as root:
            write_note(root, "Todo", "old")
            path = write_note(root, "Todo", "new")
            self.assertEqual(read_note(root, os.path.basename(path)), "new")
            self.assertEqual(sorted(os.listdir(root)), ["todo.md"])

    def test_rejects_parent_dir(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(ValueError):
                read_note(root, "../secret.md")


if __name__ == "__main__":
    unittest.main()
EOF
