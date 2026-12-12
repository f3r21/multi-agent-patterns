"""smoke.py: preparing a case clone and checking what a pattern run left behind (no Claude, no network)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import smoke  # noqa: E402

GIT = ["git", "-c", "user.name=test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false"]


class SmokeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.origin = os.path.join(self.tmp, "origin")
        os.makedirs(self.origin)
        self.run_git(self.origin, "init", "-q")
        with open(os.path.join(self.origin, "count.go"), "w") as f:
            f.write("v, err := strconv.ParseInt(s, 0, 0)\n")
        self.run_git(self.origin, "add", "-A")
        self.run_git(self.origin, "commit", "-q", "-m", "base")
        self.sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.origin, capture_output=True,
                                  text=True).stdout.strip()
        self.dir = os.path.join(self.tmp, "smoke")
        env = mock.patch.dict(os.environ, {"SMOKE_DIR": self.dir})
        env.start()
        self.addCleanup(env.stop)
        case = {"url": self.origin, "sha": self.sha, "setup": None, "test": "true", "patterns": ("review",),
                "prompt": "/multi-agent-patterns:review",
                "seed": ("count.go", "strconv.ParseInt(s, 0, 0)", "strconv.ParseInt(s, 10, 8)")}
        cases = mock.patch.dict(smoke.CASES, {"t-review": case}, clear=True)
        cases.start()
        self.addCleanup(cases.stop)

    def run_git(self, cwd, *args):
        subprocess.run(GIT + list(args), cwd=cwd, check=True)

    def record(self, clone, **run):
        d = os.path.join(clone, ".team", "runs", "history")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(clone, ".team", ".gitignore"), "w") as f:
            f.write("*\n")
        run = dict({"run_id": "s-1", "pattern": "review", "status": "ended", "iterations": 0,
                    "verdict": {"verdict": "CHANGES_REQUESTED"}}, **run)
        with open(os.path.join(d, "s-1@s.json"), "w") as f:
            json.dump(run, f)

    def checks(self, clone):
        return {name: ok for name, ok, _ in smoke.check_case("t-review", clone)}

    def test_prepare_clones_at_the_pinned_commit_and_leaves_the_seed_uncommitted(self):
        clone = smoke.prepare("t-review")
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=clone, capture_output=True, text=True).stdout.strip()
        self.assertEqual(head, self.sha)
        status = subprocess.run(["git", "status", "--porcelain"], cwd=clone, capture_output=True, text=True).stdout
        self.assertEqual(status.strip(), "M count.go")

    def test_prepare_refuses_an_existing_clone(self):
        smoke.prepare("t-review")
        with self.assertRaises(smoke.Error):
            smoke.prepare("t-review")

    def test_a_seed_that_no_longer_matches_is_refused(self):
        smoke.CASES["t-review"]["seed"] = ("count.go", "not there", "x")
        with self.assertRaises(smoke.Error):
            smoke.prepare("t-review")

    FINDING = {"file": "count.go", "line": 1, "severity": "major", "issue": "bitSize 8", "status": "confirmed"}

    # Positive: a finished run that left nothing behind passes every check.
    def test_clean_run_passes(self):
        clone = smoke.prepare("t-review")
        self.record(clone, review={"verdict": "CHANGES_REQUESTED", "findings": [self.FINDING]})
        self.assertTrue(all(self.checks(clone).values()), self.checks(clone))

    def test_review_cases_skip_tests_the_seed_breaks(self):
        smoke.CASES["t-review"]["test"] = "false"
        clone = smoke.prepare("t-review")
        self.record(clone, review={"verdict": "CHANGES_REQUESTED", "findings": [self.FINDING]})
        self.assertNotIn("tests pass", self.checks(clone))

    def test_seed_found_with_an_absolute_path(self):
        clone = smoke.prepare("t-review")
        absolute = dict(self.FINDING, file=os.path.join(clone, "count.go"))
        self.record(clone, review={"verdict": "CHANGES_REQUESTED", "findings": [absolute]})
        self.assertTrue(self.checks(clone)["seed found"])
        self.assertFalse(self.checks(clone)["relative paths"])  # the plugin stores them relative since 0.3.0

    def test_a_report_at_the_project_root_fails(self):
        clone = smoke.prepare("t-review")
        self.record(clone, review={"verdict": "CHANGES_REQUESTED", "findings": [self.FINDING]})
        with open(os.path.join(clone, "COORDINATOR.md"), "w") as f:
            f.write("# COORDINATOR: SHIP\n")
        self.assertFalse(self.checks(clone)["no root report"])

    def council_checks(self, **council):
        smoke.CASES["t-review"].pop("seed", None)
        smoke.CASES["t-review"]["patterns"] = ("council",)
        clone = smoke.prepare("t-review")
        self.record(clone, pattern="council", council=council)
        return {name: (ok, detail) for name, ok, detail in smoke.check_case("t-review", clone)}["council decided"]

    def test_council_with_three_proposals_and_a_real_winner_passes(self):
        three = {"P1": {"seat": 0}, "P2": {"seat": 1}, "P3": {"seat": 2}}
        self.assertEqual(self.council_checks(status="decided", mapping=three, tie_break="none"), (True, ""))

    def test_council_problems_are_named(self):
        two = {"P1": {"seat": 0}, "P2": {"seat": 2}}
        three = dict(two, P3={"seat": 1})
        for council, detail in ((dict(status="no_synthesis", mapping=three), "status no_synthesis"),
                                (dict(status="decided", mapping=two, tie_break="none"), "only 2 proposals"),
                                (dict(status="decided", mapping=three, tie_break="seed"), "winner chosen by seed")):
            with self.subTest(detail=detail):
                self.tearDown_clone()
                self.assertEqual(self.council_checks(**council), (False, detail))

    def tearDown_clone(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_review_that_misses_the_seed(self):
        clone = smoke.prepare("t-review")
        self.record(clone, review={"verdict": "APPROVE", "findings": [dict(self.FINDING, file="other.go")]})
        self.assertFalse(self.checks(clone)["seed found"])

    def test_review_that_edits_code(self):
        clone = smoke.prepare("t-review")
        self.record(clone, review={"verdict": "CHANGES_REQUESTED", "findings": [self.FINDING]})
        with open(os.path.join(clone, "new.go"), "w") as f:
            f.write("package x\n")
        self.assertFalse(self.checks(clone)["code untouched"])

    def test_review_that_reverts_the_seed(self):
        clone = smoke.prepare("t-review")
        self.record(clone, review={"verdict": "CHANGES_REQUESTED", "findings": [self.FINDING]})
        self.run_git(clone, "checkout", "--", "count.go")
        self.assertFalse(self.checks(clone)["code untouched"])

    # Negative: each thing a run can leave behind fails its own check.
    def test_no_run_recorded(self):
        clone = smoke.prepare("t-review")
        c = self.checks(clone)
        self.assertFalse(c["pattern ran"])
        self.assertFalse(c[".team/ ignored"])

    def test_live_run(self):
        clone = smoke.prepare("t-review")
        self.record(clone, status="active")
        self.assertFalse(self.checks(clone)["run ended"])

    def test_team_dir_in_git_status(self):
        clone = smoke.prepare("t-review")
        self.record(clone)
        os.remove(os.path.join(clone, ".team", ".gitignore"))
        self.assertFalse(self.checks(clone)[".team/ ignored"])

    def test_leftover_worktree(self):
        clone = smoke.prepare("t-review")
        self.record(clone)
        self.run_git(clone, "worktree", "add", "-q", os.path.join(self.tmp, "wt"), "HEAD")
        self.assertFalse(self.checks(clone)["worktrees cleaned"])

    def test_failing_tests(self):
        del smoke.CASES["t-review"]["seed"]
        smoke.CASES["t-review"]["test"] = "false"
        clone = smoke.prepare("t-review")
        self.record(clone)
        self.assertFalse(self.checks(clone)["tests pass"])

    def test_missing_toolchain_fails_tests_with_a_clear_reason(self):
        del smoke.CASES["t-review"]["seed"]
        smoke.CASES["t-review"]["tools"] = ("no-such-tool-xyz",)
        clone = smoke.prepare("t-review")
        self.record(clone)
        _, ok, detail = [c for c in smoke.check_case("t-review", clone) if c[0] == "tests pass"][0]
        self.assertFalse(ok)
        self.assertIn("no-such-tool-xyz not on PATH", detail)

    def test_start_refuses_a_missing_toolchain_before_cloning(self):
        smoke.CASES["t-review"]["tools"] = ("no-such-tool-xyz",)
        with mock.patch.object(smoke, "installed_plugin", return_value={"enabled": True, "version": "0.2.0"}):
            with self.assertRaises(smoke.Error):
                smoke.start(launch=False)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "t-review")))

    def test_failure_line_prefers_the_failing_test(self):
        out = "ok 1 - a\nnot ok 2 - dedupe\n# pass 1\n# duration_ms 105.1\n"
        self.assertEqual(smoke.failure_line(out), "not ok 2 - dedupe")

    def test_report_marks_failures(self):
        text = smoke.report([("t-review", [("pattern ran", False, "no run recorded in .team/runs")], None)], "0.2.0")
        self.assertIn("| t-review | FAIL | pattern ran (no run recorded in .team/runs) | no transcript found |", text)
        self.assertIn("Plugin: 0.2.0.", text)


class CasesTest(unittest.TestCase):
    def test_every_case_is_complete(self):
        for case_id, case in smoke.CASES.items():
            with self.subTest(case=case_id):
                self.assertRegex(case["sha"], r"^[0-9a-f]{40}$")
                self.assertTrue(case["prompt"].startswith("/multi-agent-patterns:"))
                self.assertTrue(case["patterns"])
                self.assertTrue(case["test"])
                self.assertTrue(case["tools"])

    def test_launch_command_is_a_background_session_with_teams_on(self):
        argv = smoke.command("go-review")
        self.assertEqual(argv[:4], ["claude", "--bg", "--name", "smoke-go-review"])
        settings = json.loads(argv[5])
        self.assertEqual(settings["worktree"], {"bgIsolation": "none"})
        self.assertEqual(settings["env"]["CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS"], "1")
        self.assertIn(smoke.UNATTENDED, argv[6])


if __name__ == "__main__":
    unittest.main()
