"""check_version_bump.py: a runtime change under plugin/ must raise the version."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import check_version_bump as cvb  # noqa: E402


class ProblemTest(unittest.TestCase):
    def test_runtime_change_without_bump_fails(self):
        self.assertIn("plugin/hooks/run_ctl.py", cvb.problem(["plugin/hooks/run_ctl.py"], "0.1.0", "0.1.0"))

    def test_runtime_change_with_bump_passes(self):
        for new in ("0.1.1", "0.2.0", "1.0.0"):
            self.assertIsNone(cvb.problem(["plugin/skills/super-team/SKILL.md"], "0.1.0", new))

    def test_lower_version_fails(self):
        self.assertIsNotNone(cvb.problem(["plugin/workflows/verify.js"], "0.2.0", "0.1.9"))

    def test_evals_tests_and_docs_need_no_bump(self):
        self.assertIsNone(cvb.problem(["plugin/evals/verify-mechanics/case.yaml", "plugin/hooks/tests/test_x.py",
                                       "docs/adr/0001-builder-verifier.md", "README.md"], "0.1.0", "0.1.0"))

    def test_numeric_not_lexical_order(self):
        self.assertIsNone(cvb.problem(["plugin/hooks/run_ctl.py"], "0.1.9", "0.1.10"))

    def test_non_semver_fails_loudly(self):
        with self.assertRaises(ValueError):
            cvb.problem(["plugin/hooks/run_ctl.py"], "0.1.0", "next")


class ChangelogTest(unittest.TestCase):
    def test_new_version_with_entry_passes(self):
        self.assertIsNone(cvb.changelog_problem("0.1.0", "0.1.1", "# Changelog\n\n## [0.1.1] - 2026-12-12\n"))

    def test_unchanged_version_needs_no_entry(self):
        self.assertIsNone(cvb.changelog_problem("0.1.0", "0.1.0", None))

    def test_new_version_without_entry_fails(self):
        self.assertIn("## [0.2.0]", cvb.changelog_problem("0.1.0", "0.2.0", "## [0.1.1] - 2026-12-12\n"))

    def test_missing_changelog_fails(self):
        self.assertIsNotNone(cvb.changelog_problem("0.1.0", "0.1.1", None))

    def test_repository_changelog_has_current_version(self):
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        import json
        with open(os.path.join(root, cvb.MANIFEST)) as f:
            version = json.load(f)["version"]
        with open(os.path.join(root, cvb.CHANGELOG)) as f:
            self.assertIn("## [{}]".format(version), f.read())


if __name__ == "__main__":
    unittest.main()
