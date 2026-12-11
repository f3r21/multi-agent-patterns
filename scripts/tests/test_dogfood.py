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
    def test_pair_from_start_to_close(self):
        pair = df.start(self.repo, "P1", "fix x", reason="spans two modules", test_cmd="test -f app.py")
        self.assertTrue(os.path.isdir(pair["solo_tree"]))
        cmds = dict((arm, (cwd, cmd)) for arm, cwd, cmd in df.commands(pair))
        self.assertIn("/multi-agent-patterns:build-verify fix x", cmds["PATTERN"][1])
        self.assertIn('"multi-agent-patterns@f3r21-agents":false', cmds["SOLO"][1])
        self.assertEqual(cmds["SOLO"][0], pair["solo_tree"])

        self.write(self.repo, "app.py", "x = 2\n")
        self.write(pair["solo_tree"], "new.py", "y = 3\n")  # untracked file must reach the diff
        pair, folder = df.blind(pair["id"])
        texts = {}
        for label in "AB":
            with open(os.path.join(folder, label + ".txt")) as f:
                texts[label] = f.read()
        by_arm = dict(zip(pair["order"], (texts["A"], texts["B"])))
        self.assertIn("+x = 2", by_arm["PATTERN"])
        self.assertIn("+y = 3", by_arm["SOLO"])
        self.assertEqual(pair["tests"]["PATTERN"]["exit"], 0)
        # Blinding never touched the arms' own index.
        status = subprocess.run(["git", "status", "--porcelain"], cwd=pair["solo_tree"], capture_output=True,
                                text=True).stdout
        self.assertIn("?? new.py", status)

        pattern_label = "A" if pair["order"][0] == "PATTERN" else "B"
        pair = df.judge(pair["id"], "y", "y", pattern_label, "covers the edge case")
        self.assertEqual(pair["judgment"]["better"], "PATTERN")
        with self.assertRaises(df.Error):
            df.judge(pair["id"], "y", "y", "A", "again")  # judged once only
        pair = df.close(pair["id"])
        self.assertEqual(pair["status"], "closed")
        self.assertFalse(os.path.isdir(pair["solo_tree"]))

    def test_dirty_repo_refused(self):
        self.write(self.repo, "app.py", "dirty\n")
        with self.assertRaises(df.Error):
            df.start(self.repo, "P1", "t")

    def test_p5_reviews_the_same_checkout_and_needs_both_outputs(self):
        pair = df.start(self.repo, "P5", "review")
        self.assertEqual(pair["solo_tree"], self.repo)
        self.assertIn("/code-review", df.commands(pair)[1][2])
        with self.assertRaises(df.Error):
            df.blind(pair["id"])
        a, b = os.path.join(self.tmp, "p.txt"), os.path.join(self.tmp, "s.txt")
        for path, text in ((a, "pattern review"), (b, "native review")):
            with open(path, "w") as f:
                f.write(text)
        df.blind(pair["id"], a, b)

    def test_replay_starts_at_the_parent_and_holds_out_the_commit_tests(self):
        self.write(self.repo, "app.py", "x = 2\n")
        self.write(self.repo, "tests/test_app.py", "assert True\n")
        real = self.commit("real fix")
        pair = df.start(self.repo, "P3", "fix x", test_cmd="test -f tests/test_app.py", replay=real)
        self.assertNotEqual(pair["base"], real)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "tests", "test_app.py")))
        pair, _ = df.blind(pair["id"])
        self.assertEqual(pair["holdout"], ["tests/test_app.py"])
        self.assertEqual(pair["tests"]["SOLO"]["exit"], 0)

    def test_not_counted_needs_a_reason_to_close_unjudged(self):
        pair = df.start(self.repo, "P2", "t")
        with self.assertRaises(df.Error):
            df.close(pair["id"])
        self.assertEqual(df.close(pair["id"], "plugin bug: run_ctl")["status"], "not-counted")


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
