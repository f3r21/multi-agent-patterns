"""Pattern runs need a git work tree, and run state never shows in the user's git status
(ADR-0008 amendment 2026-12-12).

Outside git the diff hash has no diff to hash: diff_hash() returned the sha256 of nothing before and
after an edit, so a verifier PASS stayed valid after any change (ADR-0001). on_run_entry.py now refuses
every pattern but council there. Separately, .team/ showed as untracked in a repo that does not ignore
it, where `git add -A` would commit the run state: the hooks now write .team/.gitignore."""
import os
import shutil
import subprocess

from helpers import GIT, S1, HookTestCase
from lib import run_state as rs
from test_council_workflow import council_args

GIT_PATTERNS = ("build-verify", "parallel-lanes", "best-of-n-pattern", "super-team")


class GitRequiredTest(HookTestCase):
    def setUp(self):
        super().setUp()
        self.confirm()

    def make_non_git(self):
        shutil.rmtree(os.path.join(self.root, ".git"))

    def typed(self, command):
        return self.payload("userpromptexpansion_plugin_command", session_id=S1,
                            command_name="multi-agent-patterns:" + command,
                            prompt="/multi-agent-patterns:{} do it".format(command))

    def workflow(self, name, args):
        p = self.payload("pretooluse_workflow_review", session_id=S1, tool_use_id="toolu_git_01")
        p["tool_input"] = {"name": "multi-agent-patterns:" + name, "args": args}
        return self.run_hook("on_run_entry.py", p)

    # Negative: outside git, every pattern but council is refused and no run starts.
    def test_typed_patterns_are_refused_outside_git(self):
        self.make_non_git()
        for command in GIT_PATTERNS:
            with self.subTest(command=command):
                r = self.run_hook("on_run_entry.py", self.typed(command))
                self.assertExit(r, 2)
                self.assertIn("{} not launched".format(command), r.stderr)
                self.assertIn("not inside a git repository", r.stderr)
                self.assertIsNone(self.run_state())

    def test_verify_and_review_workflows_are_refused_outside_git(self):
        self.make_non_git()
        for name in ("verify", "review"):
            with self.subTest(name=name):
                r = self.workflow(name, {})
                self.assertExit(r, 2)
                self.assertIn("not inside a git repository", r.stderr)
                self.assertIsNone(self.run_state())

    # Positive: inside git the same launch opens its run; council needs no git.
    def test_typed_pattern_starts_inside_git(self):
        r = self.run_hook("on_run_entry.py", self.typed("build-verify"))
        self.assertExit(r, 0)
        self.assertEqual(self.run_state()["pattern"], "build-verify")

    def test_council_runs_outside_git(self):
        self.make_non_git()
        r = self.workflow("council", council_args())
        self.assertExit(r, 0)
        self.assertEqual(self.run_state()["pattern"], "council")

    def test_git_problem(self):
        self.assertIsNone(rs.git_problem(self.root))
        self.make_non_git()
        self.assertIn("not inside a git repository", rs.git_problem(self.root))


class TeamDirIgnoredTest(HookTestCase):
    def setUp(self):
        super().setUp()
        # A repo whose own .gitignore does not mention .team/, as in most user projects.
        self.write(".gitignore", "")
        subprocess.run(GIT + ["commit", "-q", "-am", "no ignore"], cwd=self.root, check=True)

    def status(self):
        return subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=self.root,
                              capture_output=True, text=True).stdout

    # Positive: a run's state never shows in git status, and the user's .gitignore is untouched.
    def test_run_state_is_ignored_by_git(self):
        self.start_run()
        rs.escalate(self.root, S1, {"round": 3})
        self.assertTrue(os.path.isfile(os.path.join(self.root, ".team", ".gitignore")))
        self.assertEqual(self.status(), "")
        with open(os.path.join(self.root, ".gitignore")) as f:
            self.assertEqual(f.read(), "")

    # Negative: an existing .team/.gitignore is never overwritten.
    def test_existing_team_gitignore_is_kept(self):
        self.write(".team/.gitignore", "custom\n")
        self.start_run()
        with open(os.path.join(self.root, ".team", ".gitignore")) as f:
            self.assertEqual(f.read(), "custom\n")
