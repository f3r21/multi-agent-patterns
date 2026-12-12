"""dogfood.py: pair lifecycle on throwaway repos, blinding, and the pre-registered decision rules. No model calls."""
import datetime
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dogfood as df  # noqa: E402

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]


class Repo(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        os.environ["DOGFOOD_DIR"] = os.path.join(self.tmp, "log")
        self.addCleanup(os.environ.pop, "DOGFOOD_DIR")
        self.repo = os.path.join(self.tmp, "proj")
        os.makedirs(self.repo)
        self.write(self.repo, "app.py", "x = 1\n")
        self.commit("base")

    def write(self, tree, rel, text):
        path = os.path.join(tree, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def commit(self, msg):
        if not os.path.isdir(os.path.join(self.repo, ".git")):
            subprocess.run(GIT + ["init", "-q"], cwd=self.repo, check=True)
        subprocess.run(GIT + ["add", "-A"], cwd=self.repo, check=True)
        subprocess.run(GIT + ["commit", "-q", "-m", msg], cwd=self.repo, check=True)
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo, capture_output=True,
                              text=True).stdout.strip()


class LifecycleTest(Repo):
    def setUp(self):
        super().setUp()
        os.environ["DOGFOOD_WORK"] = os.path.join(self.tmp, "work")
        self.addCleanup(os.environ.pop, "DOGFOOD_WORK")
        self.origin = os.path.join(self.tmp, "origin.git")
        subprocess.run(["git", "init", "-q", "--bare", self.origin], check=True)
        subprocess.run(["git", "remote", "add", "origin", self.origin], cwd=self.repo, check=True)

    def clones(self, pair):
        return {arm: clone for _, arm, clone in df.arms(pair)}

    def remote_branches(self):
        out = subprocess.run(["git", "for-each-ref", "--format=%(refname:short)", "refs/heads/dogfood"],
                             cwd=self.origin, capture_output=True, text=True).stdout
        return sorted(out.split())

    def test_pair_from_start_to_close(self):
        pair = df.start(self.repo, "P1", "fix x", reason="spans two modules", test_cmd="test -f app.py",
                        setup="touch .ready")
        clones = self.clones(pair)
        for clone in clones.values():
            self.assertTrue(os.path.isdir(os.path.join(clone, ".git")))  # a full clone, not a worktree
            self.assertTrue(os.path.exists(os.path.join(clone, ".ready")))
        cmds = {label: (cwd, argv) for label, cwd, argv in df.commands(pair)}
        by_arm = dict(zip(pair["order"], (cmds["A"], cmds["B"])))
        self.assertEqual(by_arm["PATTERN"][1][-1], "/multi-agent-patterns:build-verify fix x")
        self.assertIn('"multi-agent-patterns@f3r21-agents":false', " ".join(by_arm["SOLO"][1]))
        self.assertNotIn("multi-agent-patterns@f3r21-agents", " ".join(by_arm["PATTERN"][1]))
        for _, argv in cmds.values():
            self.assertEqual(argv[:2], ["claude", "--bg"])
            self.assertIn('"bgIsolation":"none"', " ".join(argv))
            self.assertNotIn("pattern", argv[3].lower())  # the session name does not unblind
        self.assertEqual(by_arm["SOLO"][0], clones["SOLO"])

        self.write(clones["PATTERN"], "app.py", "x = 2\n")
        self.write(clones["PATTERN"], ".team/runs/s.json", "{}")  # plugin run state never reaches the result
        self.write(clones["PATTERN"], "COORDINATOR.md", "# run\n")  # nor super-team's root copy
        self.write(clones["SOLO"], "new.py", "y = 3\n")
        pair, folder = df.blind(pair["id"])
        texts = {}
        for label in "AB":
            with open(os.path.join(folder, label + ".txt")) as f:
                texts[label] = f.read()
        by_arm = dict(zip(pair["order"], (texts["A"], texts["B"])))
        self.assertIn("+x = 2", by_arm["PATTERN"])
        self.assertNotIn(".team", by_arm["PATTERN"])
        self.assertNotIn("COORDINATOR.md", by_arm["PATTERN"])
        self.assertIn("+y = 3", by_arm["SOLO"])
        self.assertEqual(pair["tests"]["PATTERN"]["exit"], 0)
        a, b = df.branch(pair["id"], "A"), df.branch(pair["id"], "B")
        self.assertEqual(self.remote_branches(), sorted([a, b]))
        msgs = subprocess.run(["git", "log", "--format=%s", "{}..{}".format(pair["base"], a)], cwd=self.origin,
                              capture_output=True, text=True).stdout.split("\n")
        self.assertEqual(msgs[0], "fix x")  # one commit, neutral message
        files = subprocess.run(["git", "diff", "--name-only", pair["base"], a], cwd=self.origin,
                               capture_output=True, text=True).stdout
        self.assertNotIn(".team", files)
        # The real checkout was never touched.
        self.assertEqual(subprocess.run(["git", "status", "--porcelain"], cwd=self.repo, capture_output=True,
                                        text=True).stdout, "")

        pattern_label = "A" if pair["order"][0] == "PATTERN" else "B"
        pair = df.judge(pair["id"], "y", "y", pattern_label, "covers the edge case")
        self.assertEqual(pair["judgment"]["better"], "PATTERN")
        self.assertEqual(df.winner_label(pair), pattern_label)
        with self.assertRaises(df.Error):
            df.judge(pair["id"], "y", "y", "A", "again")  # judged once only
        pair = df.close(pair["id"])
        self.assertEqual(pair["status"], "closed")
        self.assertEqual(self.remote_branches(), [df.branch(pair["id"], pattern_label)])
        self.assertFalse(os.path.exists(pair["work"]))

    def test_launch_starts_both_background_sessions_in_their_clones(self):
        bindir = os.path.join(self.tmp, "bin")
        os.makedirs(bindir)
        calls = os.path.join(self.tmp, "calls")
        fake = os.path.join(bindir, "claude")
        with open(fake, "w") as f:
            f.write('#!/bin/sh\necho "$PWD $*" >> {}\n'.format(calls))
        os.chmod(fake, 0o755)
        old_path = os.environ["PATH"]
        os.environ["PATH"] = bindir + os.pathsep + old_path
        self.addCleanup(os.environ.__setitem__, "PATH", old_path)
        pair = df.start(self.repo, "P2", "split it")
        df.launch(pair)
        with open(calls) as f:
            lines = f.read().splitlines()
        self.assertEqual(len(lines), 2)
        for (_, _, clone), line in zip(df.arms(pair), lines):
            self.assertTrue(line.startswith(clone + " --bg --name dogfood-"))

    def test_a_tracked_coordinator_file_stays_in_the_result(self):
        self.write(self.repo, "COORDINATOR.md", "v1\n")
        self.commit("tracked")
        pair = df.start(self.repo, "P7", "t")
        self.write(self.clones(pair)["SOLO"], "COORDINATOR.md", "v2\n")
        pair, folder = df.blind(pair["id"], push=False)
        label = "A" if pair["order"][0] == "SOLO" else "B"
        with open(os.path.join(folder, label + ".txt")) as f:
            self.assertIn("+v2", f.read())

    def test_a_failed_launch_leaves_nothing_behind(self):
        bindir = os.path.join(self.tmp, "bin")
        os.makedirs(bindir)
        with open(os.path.join(bindir, "claude"), "w") as f:
            f.write("#!/bin/sh\necho 'Workspace not trusted' >&2\nexit 1\n")
        os.chmod(os.path.join(bindir, "claude"), 0o755)
        old_path = os.environ["PATH"]
        os.environ["PATH"] = bindir + os.pathsep + old_path
        self.addCleanup(os.environ.__setitem__, "PATH", old_path)
        self.assertEqual(df.main(["start", "--repo", self.repo, "--pattern", "P1", "--task", "t"]), 1)
        self.assertEqual(df.all_pairs(), [])
        self.assertEqual(os.listdir(os.environ["DOGFOOD_WORK"]), [])

    def test_a_failed_setup_leaves_nothing_behind(self):
        with self.assertRaises(df.Error):
            df.start(self.repo, "P1", "t", setup="exit 3")
        self.assertEqual(df.all_pairs(), [])
        self.assertEqual(os.listdir(os.environ["DOGFOOD_WORK"]), [])

    def test_dirty_repo_refused(self):
        self.write(self.repo, "app.py", "dirty\n")
        with self.assertRaises(df.Error):
            df.start(self.repo, "P1", "t")

    def test_no_push_keeps_the_winner_clone(self):
        pair = df.start(self.repo, "P4", "decide")
        clones = self.clones(pair)
        self.write(clones["SOLO"], "app.py", "x = 9\n")
        pair, _ = df.blind(pair["id"], push=False)
        self.assertEqual(self.remote_branches(), [])
        solo_label = "A" if pair["order"][0] == "SOLO" else "B"
        df.judge(pair["id"], "y", "y", solo_label, "simpler")
        pair = df.close(pair["id"])
        self.assertTrue(os.path.isdir(clones["SOLO"]))
        self.assertFalse(os.path.isdir(clones["PATTERN"]))

    def test_p5_reviews_the_same_commit_and_needs_both_outputs(self):
        pair = df.start(self.repo, "P5", "review")
        cmds = {label: argv for label, _, argv in df.commands(pair)}
        prompts = {arm: cmds[label][-1] for label, arm in zip("AB", pair["order"])}
        self.assertEqual(prompts, {"PATTERN": "/multi-agent-patterns:review review", "SOLO": "/code-review review"})
        with self.assertRaises(df.Error):
            df.blind(pair["id"])
        a, b = os.path.join(self.tmp, "a.txt"), os.path.join(self.tmp, "b.txt")
        for path, text in ((a, "review a"), (b, "review b")):
            with open(path, "w") as f:
                f.write(text)
        pair, folder = df.blind(pair["id"], a, b)
        with open(os.path.join(folder, "A.txt")) as f:
            self.assertEqual(f.read(), "review a")
        self.assertEqual(self.remote_branches(), [])
        df.close(pair["id"], "plugin bug: test")
        self.assertFalse(os.path.exists(pair["work"]))

    def test_replay_starts_at_the_parent_and_holds_out_the_commit_tests(self):
        self.write(self.repo, "app.py", "x = 2\n")
        self.write(self.repo, "tests/test_app.py", "assert True\n")
        real = self.commit("real fix")
        pair = df.start(self.repo, "P3", "fix x", test_cmd="test -f tests/test_app.py", replay=real)
        self.assertNotEqual(pair["base"], real)
        self.assertIsNone(pair["pr_base"])
        for clone in self.clones(pair).values():
            self.assertFalse(os.path.exists(os.path.join(clone, "tests", "test_app.py")))
        pair, _ = df.blind(pair["id"])
        self.assertEqual(pair["holdout"], ["tests/test_app.py"])
        self.assertEqual(pair["tests"]["SOLO"]["exit"], 0)
        a = df.branch(pair["id"], "A")
        files = subprocess.run(["git", "diff", "--name-only", pair["base"], a], cwd=self.origin,
                               capture_output=True, text=True).stdout
        self.assertNotIn("tests/test_app.py", files)  # held-out tests are not part of the pushed result

    def test_not_counted_needs_a_reason_to_close_unjudged(self):
        pair = df.start(self.repo, "P2", "t")
        with self.assertRaises(df.Error):
            df.close(pair["id"])
        self.assertEqual(df.close(pair["id"], "plugin bug: run_ctl")["status"], "not-counted")
        self.assertFalse(os.path.exists(pair["work"]))

    def test_github_slug(self):
        self.assertEqual(df.github_slug("git@github.com:f3r21/x.git"), "f3r21/x")
        self.assertEqual(df.github_slug("https://github.com/f3r21/x"), "f3r21/x")
        self.assertIsNone(df.github_slug("/tmp/origin.git"))


def closed(pattern, correct_pattern, correct_solo, better):
    return {"pattern": pattern, "status": "closed", "created": "2026-12-11T00:00:00+00:00",
            "judgment": {"correct": {"PATTERN": correct_pattern, "SOLO": correct_solo}, "better": better}}


class RulesTest(unittest.TestCase):
    def test_order_is_seeded_and_both_orders_occur(self):
        self.assertEqual(df.order("p-1"), df.order("p-1"))
        self.assertEqual({tuple(df.order("p-{}".format(i))) for i in range(20)},
                         {("PATTERN", "SOLO"), ("SOLO", "PATTERN")})

    def test_correctness_beats_preference(self):
        self.assertEqual(df.outcome(closed("P1", True, False, "SOLO")), "win")
        self.assertEqual(df.outcome(closed("P1", False, True, "PATTERN")), "loss")
        self.assertEqual(df.outcome(closed("P1", True, True, "tie")), "tie")

    def test_decision_rules(self):
        recommend = [closed("P1", True, False, "PATTERN")] + [closed("P1", True, True, "PATTERN")] * 2 + \
            [closed("P1", True, True, "tie")] * 2
        self.assertEqual(df.decide("P1", recommend)["verdict"], "recommend for the task kinds it won")
        no_solo_fail = [closed("P1", True, True, "PATTERN")] * 3 + [closed("P1", True, True, "tie")] * 2
        self.assertEqual(df.decide("P1", no_solo_fail)["verdict"], "guide only")
        optin = [closed("P3", True, True, "SOLO")] * 3 + [closed("P3", True, True, "PATTERN")] * 2
        self.assertEqual(df.decide("P3", optin)["verdict"], "opt-in")
        self.assertEqual(df.decide("P4", optin[:4])["verdict"], "insufficient data")
        p5 = [dict(p, pattern="P5") for p in optin]
        self.assertEqual(df.decide("P5", p5)["verdict"], "opt-in, guide points to /code-review")

    def test_report_refused_while_the_window_is_open(self):
        today = datetime.date(2026, 12, 20)
        pairs = [closed("P1", True, True, "tie")]
        self.assertFalse(df.window_closed(pairs, today))
        self.assertTrue(df.window_closed(pairs, datetime.date(2027, 1, 1)))


if __name__ == "__main__":
    unittest.main()
