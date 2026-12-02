"""diff_hash ignores generated artifacts (config.json hash_exclude) but not new source files.

Regression for the interactive-test false negative (ADR-0001): the verifier ran the tests, Python
wrote __pycache__/*.pyc in a repo with no .gitignore, and the verdict was discarded."""
import os
import subprocess

from helpers import GIT, HookTestCase
from lib.diff_hash import diff_hash


class DiffHashTest(HookTestCase):
    def setUp(self):
        super().setUp()
        # Like the interactive fixture: no .gitignore at all, so --exclude-standard does not help.
        subprocess.run(GIT + ["rm", "-q", "--cached", ".gitignore"], cwd=self.root, check=True)
        subprocess.run(GIT + ["commit", "-q", "-m", "drop gitignore"], cwd=self.root, check=True)
        os.remove(os.path.join(self.root, ".gitignore"))
        self.base = diff_hash(self.root)

    def test_new_pyc_does_not_change_hash(self):
        self.write("textkit/__pycache__/slug.cpython-312.pyc", "\x00bytecode")
        self.write("tests/__pycache__/test_slug.cpython-312.pyc", "\x00bytecode")
        self.write("stray.pyc", "\x00bytecode")
        self.assertEqual(diff_hash(self.root), self.base)

    def test_other_generated_artifacts_do_not_change_hash(self):
        for rel in (".pytest_cache/v/cache/lastfailed", ".mypy_cache/3.12/x.json", ".ruff_cache/a",
                    "web/node_modules/pkg/index.js", ".DS_Store", "textkit/.DS_Store", ".coverage"):
            self.write(rel, "generated")
        self.assertEqual(diff_hash(self.root), self.base)

    def test_new_py_changes_hash(self):
        self.write("textkit/new_module.py", "x = 1\n")
        self.assertNotEqual(diff_hash(self.root), self.base)

    def test_tracked_source_edit_changes_hash(self):
        self.write("textkit/slug.py", "def slugify(text):\n    return text.upper()\n")
        self.assertNotEqual(diff_hash(self.root), self.base)

    def test_tracked_pyc_rewrite_does_not_change_hash(self):
        self.write("textkit/__pycache__/old.cpython-312.pyc", "v1")
        subprocess.run(GIT + ["add", "-f", "-A"], cwd=self.root, check=True)
        subprocess.run(GIT + ["commit", "-q", "-m", "tracked pyc"], cwd=self.root, check=True)
        base = diff_hash(self.root)
        self.write("textkit/__pycache__/old.cpython-312.pyc", "v2")
        self.assertEqual(diff_hash(self.root), base)


class CoordinatorFileTest(HookTestCase):
    """ADR-0007, C4: the COORDINATOR.md a super-team run copies to the root is invisible to every check."""

    def test_an_untracked_root_coordinator_does_not_change_the_hash_or_the_changed_files(self):
        from lib.diff_hash import changed_files
        base = diff_hash(self.root)
        self.write("COORDINATOR.md", "# COORDINATOR: SHIP\n")
        self.assertEqual(diff_hash(self.root), base)
        self.assertEqual(changed_files(self.root), [])

    def test_only_the_root_file_is_excluded(self):
        base = diff_hash(self.root)
        self.write("docs/COORDINATOR.md", "x\n")
        self.assertNotEqual(diff_hash(self.root), base)
