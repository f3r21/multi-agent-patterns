"""dogfood.py: pair lifecycle on throwaway repos, blinding, and the pre-registered decision rules. No model calls."""
import contextlib
import datetime
import io
import json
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
        os.environ["CLAUDE_CONFIG_DIR"] = os.path.join(self.tmp, "claude")  # never the real ~/.claude
        self.addCleanup(os.environ.pop, "CLAUDE_CONFIG_DIR")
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
            # No detached auto maintenance racing the temp dir's cleanup (seen on macOS runners).
            subprocess.run(["git", "config", "maintenance.auto", "false"], cwd=self.repo, check=True)
            subprocess.run(["git", "config", "gc.auto", "0"], cwd=self.repo, check=True)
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

    def judge(self, pair_id, *args, **kw):
        """judge as a scored pair needs it: the score first, then --followed-score and --margin."""
        if df.load(pair_id).get("scoring") and df.load(pair_id)["status"] == "blinded":
            df.score(pair_id)
            kw.setdefault("followed_score", "y")
            kw.setdefault("margin", "clear")
        return df.judge(pair_id, *args, **kw)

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
        self.assertEqual(by_arm["PATTERN"][1][-1], "/multi-agent-patterns:build-verify fix x\n\n" + df.HARNESS_NOTE)
        self.assertEqual(by_arm["SOLO"][1][-1], "fix x\n\n" + df.HARNESS_NOTE)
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
        pair = self.judge(pair["id"], "y", "y", pattern_label, "covers the edge case")
        self.assertEqual(pair["judgment"]["better"], "PATTERN")
        self.assertEqual(df.winner_label(pair), pattern_label)
        with self.assertRaises(df.Error):
            self.judge(pair["id"], "y", "y", "A", "again")  # judged once only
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
            f.write('#!/bin/sh\necho "$PWD $1 $2 $3" >> {}\n'.format(calls))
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
        self.judge(pair["id"], "y", "y", solo_label, "simpler")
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

    def settings_by_arm(self, pair):
        return {arm: json.loads(argv[argv.index("--settings") + 1])
                for (label, _, argv), arm in zip(df.commands(pair), pair["order"])}

    # #9: a project MCP server must not leave either arm waiting on an approval prompt.
    def test_mcp_servers_get_the_same_answer_in_both_arms(self):
        self.write(self.repo, ".mcp.json", '{"mcpServers": {"rust-docs": {"command": "x"}, "db": {"command": "y"}}}')
        self.commit("mcp")
        pair = df.start(self.repo, "P1", "t")
        self.assertEqual(pair["mcp"], {"servers": ["db", "rust-docs"], "answer": "approve"})
        for arm, s in self.settings_by_arm(pair).items():
            self.assertEqual(s["enabledMcpjsonServers"], ["db", "rust-docs"])
            self.assertNotIn("disabledMcpjsonServers", s)
        self.assertEqual(self.settings_by_arm(pair)["SOLO"]["enabledPlugins"], {df.PLUGIN_ID: False})
        df.close(pair["id"], "test")
        pair = df.start(self.repo, "P1", "t", mcp="deny")
        for s in self.settings_by_arm(pair).values():
            self.assertEqual(s["disabledMcpjsonServers"], ["db", "rust-docs"])
            self.assertNotIn("enabledMcpjsonServers", s)

    def test_no_mcp_json_adds_no_mcp_settings(self):
        pair = df.start(self.repo, "P1", "t")
        for s in self.settings_by_arm(pair).values():
            self.assertFalse({"enabledMcpjsonServers", "disabledMcpjsonServers"} & set(s))

    def test_a_broken_mcp_json_is_refused_before_cloning(self):
        self.write(self.repo, ".mcp.json", "not json")
        self.commit("broken")
        with self.assertRaises(df.Error):
            df.start(self.repo, "P1", "t")
        self.assertEqual(df.all_pairs(), [])

    # #10: both code arms are told the harness runs the tests; reviews and older pairs are left as they were.
    def test_harness_note_only_for_code_arms_of_current_harness(self):
        p5 = df.start(self.repo, "P5", "review")
        self.assertTrue(all(df.HARNESS_NOTE not in argv[-1] for _, _, argv in df.commands(p5)))
        old = dict(df.start(self.repo, "P2", "t"))
        old.pop("harness")
        self.assertTrue(all(df.HARNESS_NOTE not in argv[-1] for _, _, argv in df.commands(old)))

    # #11: cost per arm, recorded at blind and shown only after judge.
    def transcript(self, folder, name, entries):
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, name), "w") as f:
            for e in entries:
                f.write(json.dumps(e) + "\n")

    def assistant(self, mid, ts, inp, out, cache=0, **extra):
        return dict({"type": "assistant", "timestamp": ts, "message": {"id": mid, "usage": {
            "input_tokens": inp, "output_tokens": out, "cache_read_input_tokens": cache}}}, **extra)

    def test_cost_is_recorded_at_blind_and_shown_after_judge(self):
        pair = df.start(self.repo, "P1", "fix x", test_cmd="true")
        clones = self.clones(pair)
        projects = os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "projects")
        pdir = os.path.join(projects, df.re.sub(r"[^A-Za-z0-9]", "-", clones["PATTERN"]))
        self.transcript(pdir, "main.jsonl", [
            {"type": "user", "timestamp": "2026-12-12T02:39:00Z", "cwd": clones["PATTERN"]},
            self.assistant("m1", "2026-12-12T02:40:00Z", 100, 5, cache=1000),
            self.assistant("m1", "2026-12-12T02:40:01Z", 100, 50, cache=1000),  # the same reply, streamed
            self.assistant("m2", "2026-12-12T03:03:00Z", 10, 20)])
        self.transcript(os.path.join(pdir, "main", "subagents"), "agent-1.jsonl",
                        [self.assistant("s1", "2026-12-12T02:50:00Z", 7, 3)])
        self.transcript(pdir + "--claude-worktrees-w1", "wt.jsonl",
                        [self.assistant("w1", "2026-12-12T02:55:00Z", 1, 1, isSidechain=True)])
        # SOLO's folder has another name: found by the cwd its transcripts record.
        self.transcript(os.path.join(projects, "elsewhere"), "solo.jsonl", [
            {"type": "user", "timestamp": "2026-12-12T02:39:00Z", "cwd": clones["SOLO"]},
            self.assistant("x1", "2026-12-12T02:49:00Z", 40, 4)])
        self.transcript(os.path.join(projects, "unrelated"), "other.jsonl", [
            {"type": "user", "cwd": "/somewhere/else"}, self.assistant("z", "2026-12-12T01:00:00Z", 9999, 9999)])
        self.write(clones["PATTERN"], ".team/runs/history/r-1@s.json",
                   json.dumps({"run_id": "r-1", "pattern": "build-verify", "status": "done", "iterations": 2,
                               "verdict": {"verdict": "PASS"}}))
        self.write(clones["PATTERN"], "app.py", "x = 2\n")

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(df.main(["blind", pair["id"], "--no-push"]), 0)
        self.assertNotIn("tokens", out.getvalue())  # cost would unblind the pair
        pair = df.load(pair["id"])
        pat, solo = pair["cost"]["PATTERN"], pair["cost"]["SOLO"]
        self.assertEqual(pat["session"]["tokens"], {"input_tokens": 118, "output_tokens": 74,
                                                    "cache_read_input_tokens": 1000,
                                                    "cache_creation_input_tokens": 0})
        self.assertEqual((pat["session"]["model_calls"], pat["session"]["sessions"],
                          pat["session"]["subagents"]), (4, 1, 2))
        self.assertEqual(pat["session"]["wall_seconds"], 24 * 60)
        self.assertEqual(pat["runs"], [{"pattern": "build-verify", "status": "done", "rounds": 2,
                                        "verdict": "PASS", "findings": []}])
        self.assertEqual(solo["session"]["tokens"]["input_tokens"], 40)
        self.assertEqual(solo["runs"], [])

        df.score(pair["id"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(df.main(["judge", pair["id"], "--correct-a", "y", "--correct-b", "y", "--better",
                                      "tie", "--why", "same", "--followed-score", "y", "--margin", "near"]), 0)
        self.assertIn("PATTERN: 1,118 tokens in (1,000 from cache), 74 out", out.getvalue())
        self.assertIn("run build-verify done: 2 round(s), verdict PASS", out.getvalue())

    def test_no_transcripts_records_no_session_cost(self):
        pair = df.start(self.repo, "P2", "t")
        pair, _ = df.blind(pair["id"], push=False)
        self.assertEqual(pair["cost"], {"PATTERN": {"session": None, "runs": []},
                                        "SOLO": {"session": None, "runs": []}})
        self.assertIn("no transcripts found", df.describe_cost("SOLO", pair["cost"]["SOLO"]))

    # #12: the pull request takes the branch name asked for; the arms keep dogfood/<pair>/a|b.
    def test_close_names_the_winning_branch_as_asked(self):
        pair = df.start(self.repo, "P1", "t", pr_branch="feat/52-restore")
        for _, _, argv in df.commands(pair):
            self.assertNotIn("feat/52-restore", " ".join(argv))
        self.write(self.clones(pair)["SOLO"], "app.py", "x = 3\n")
        pair, _ = df.blind(pair["id"])
        solo = "A" if pair["order"][0] == "SOLO" else "B"
        self.judge(pair["id"], "y", "y", solo, "simpler")
        pair = df.close(pair["id"])
        self.assertEqual(pair["pr_head"], "feat/52-restore")
        self.assertEqual(self.remote_branches(), [])  # no dogfood/ branch is left
        log = subprocess.run(["git", "log", "-1", "--format=%s", "feat/52-restore"], cwd=self.origin,
                             capture_output=True, text=True)
        self.assertEqual(log.stdout.strip(), "t")

    def test_close_renames_the_kept_local_branch(self):
        pair = df.start(self.repo, "P1", "t", pr_branch="feat/x")
        clones = self.clones(pair)
        self.write(clones["SOLO"], "app.py", "x = 3\n")
        pair, _ = df.blind(pair["id"], push=False)
        self.judge(pair["id"], "y", "y", "A" if pair["order"][0] == "SOLO" else "B", "simpler")
        df.close(pair["id"])
        head = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=clones["SOLO"],
                              capture_output=True, text=True).stdout.strip()
        self.assertEqual(head, "feat/x")

    def test_without_branch_the_dogfood_branch_is_kept(self):
        pair = df.start(self.repo, "P1", "t")
        pair, _ = df.blind(pair["id"])
        self.judge(pair["id"], "y", "y", "A", "first")
        self.assertEqual(df.close(pair["id"])["pr_head"], df.branch(pair["id"], "A"))

    def test_invalid_branch_name_refused(self):
        with self.assertRaises(df.Error):
            df.start(self.repo, "P1", "t", pr_branch="bad..name")
        self.assertEqual(df.all_pairs(), [])

    # #13, #14, #15: tags, salvage and per-criterion marks, stored by arm.
    def test_judge_records_tags_salvage_and_criteria_by_arm(self):
        task = "Do it.\n\nSteps:\n1. read\n2. write\n\nCriteria:\n1. first\n2. second\n3. third\n"
        pair = df.start(self.repo, "P1", task)
        self.assertEqual(pair["criteria"], ["first", "second", "third"])
        pair, _ = df.blind(pair["id"], push=False)
        a, b = pair["order"]
        pair = self.judge(pair["id"], "y", "y", "A", "a is safer", tags=["robustness=A", "ux=B"],
                        salvage=["window visible", "A: keep the lock"], criteria=["A=111", "B=101"])
        j = pair["judgment"]
        self.assertEqual(j["tags"], {"robustness": a, "ux": b})
        self.assertEqual(j["salvage"], [{"arm": b, "idea": "window visible"}, {"arm": a, "idea": "keep the lock"}])
        self.assertEqual(j["criteria"], {a: [True, True, True], b: [True, False, True]})

    def test_judge_refuses_bad_tags_salvage_and_criteria(self):
        pair = df.start(self.repo, "P1", "1. one\n2. two\n")
        pair, _ = df.blind(pair["id"], push=False)
        bad = [dict(tags=["speed=A"]), dict(tags=["ux=C"]), dict(tags=["ux=A", "ux=B"]),
               dict(criteria=["A=1"]), dict(criteria=["A=12"]), dict(criteria=["C=11"])]
        for kw in bad:
            with self.assertRaises(df.Error, msg=kw):
                self.judge(pair["id"], "y", "y", "A", "w", **kw)
        with self.assertRaises(df.Error):
            self.judge(pair["id"], "y", "y", "tie", "w", salvage=["whose?"])
        self.assertEqual(df.load(pair["id"])["status"], "blinded")  # nothing was recorded
        pair = self.judge(pair["id"], "y", "y", "tie", "w", salvage=["B: this one"])
        self.assertNotIn("tags", pair["judgment"])

    def test_criteria_marks_need_numbered_criteria(self):
        pair = df.start(self.repo, "P1", "no list here")
        self.assertEqual(pair["criteria"], [])
        pair, _ = df.blind(pair["id"], push=False)
        with self.assertRaises(df.Error):
            self.judge(pair["id"], "y", "y", "A", "w", criteria=["A=1"])

    # Amendment of 2026-12-12 (after pair d7469e6): verifier findings, the sandbox flag, the blinding notice.
    def test_verifier_findings_are_marked_only_after_judge(self):
        pair = df.start(self.repo, "P1", "fix x", checkable_here="n")
        self.assertIs(pair["checkable_here"], False)
        clone = self.clones(pair)["PATTERN"]
        self.write(clone, ".team/runs/history/r1.json", json.dumps({
            "run_id": "r1", "pattern": "build-verify", "status": "ended", "iterations": 1,
            "verdict": {"verdict": "PASS", "findings": [
                {"file": "a.rs", "line": 3, "severity": "nit", "issue": "AppKit path not run"},
                {"file": "b.rs", "line": 9, "severity": "nit", "issue": "no Save test"}]}}))
        pair, _ = df.blind(pair["id"], push=False)
        self.assertEqual(len(df.verifier_findings(pair)), 2)
        with self.assertRaises(df.Error):
            df.mark_findings(pair["id"], real=[1, 2])  # before judge it would unblind the pair
        self.judge(pair["id"], "y", "y", "tie", "same")
        _, items = df.mark_findings(pair["id"])
        self.assertEqual([i["issue"] for i in items], ["AppKit path not run", "no Save test"])
        for kw in (dict(real=[1]), dict(real=[1], false=[1]), dict(real=[3], false=[1]),
                   dict(real_count=1, false_count=0)):
            with self.assertRaises(df.Error, msg=kw):
                df.mark_findings(pair["id"], **kw)
        pair, _ = df.mark_findings(pair["id"], real=[1, 2])
        self.assertEqual((pair["verifier_findings"]["real"], pair["verifier_findings"]["false"]), (2, 0))
        self.assertTrue(all(i["real"] and i["verdict"] == "PASS" for i in pair["verifier_findings"]["items"]))

    def test_findings_counts_for_a_pair_without_recorded_findings(self):
        pair = df.start(self.repo, "P1", "fix x")
        self.assertIsNone(pair["checkable_here"])
        pair, _ = df.blind(pair["id"], push=False)
        self.judge(pair["id"], "y", "y", "A", "w")
        with self.assertRaises(df.Error):
            df.mark_findings(pair["id"], real=[1])
        pair, _ = df.mark_findings(pair["id"], real_count=2, false_count=0)
        self.assertEqual(pair["verifier_findings"], {"real": 2, "false": 0, "items": None})

    def test_bad_checkable_here_refused(self):
        with self.assertRaises(df.Error):
            df.start(self.repo, "P1", "t", checkable_here="maybe")
        self.assertEqual(df.all_pairs(), [])

    def test_start_and_blind_print_the_blinding_notice(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(df.main(["start", "--repo", self.repo, "--pattern", "P1", "--task", "t",
                                      "--no-launch"]), 0)
        self.assertIn(df.BLINDING, out.getvalue())
        self.assertIn("--checkable-here", out.getvalue())
        pair_id = df.all_pairs()[0]["id"]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(df.main(["blind", pair_id, "--no-push"]), 0)
        self.assertIn(df.BLINDING, out.getvalue())

    # Amendment of 2026-12-13 (after pair 1e8cc04): the mechanical score, shown as A/B before judge.
    def oracle_dir(self):
        d = os.path.join(self.tmp, "oracle")
        self.write(d, "oracle_check.sh", 'grep -q "x = 2" app.py\n')
        return d

    def test_oracle_is_frozen_before_blind_only(self):
        with self.assertRaises(df.Error):
            df.start(self.repo, "P1", "t", oracle=self.oracle_dir())  # needs its command
        pair = df.start(self.repo, "P1", "fix x", oracle=self.oracle_dir(), oracle_cmd="sh oracle_check.sh")
        self.assertEqual(pair["oracle"]["files"], ["oracle_check.sh"])
        self.assertEqual(len(pair["oracle"]["sha256"]), 64)
        df.blind(pair["id"], push=False)
        with self.assertRaises(df.Error):
            df.set_oracle(df.load(pair["id"]), self.oracle_dir(), "sh oracle_check.sh")  # arms already seen

    def test_score_oracle_decides_when_gates_tie_and_the_clone_stays_clean(self):
        pair = df.start(self.repo, "P1", "fix x", test_cmd="true", oracle=self.oracle_dir(),
                        oracle_cmd="sh oracle_check.sh")
        clones = self.clones(pair)
        self.write(clones["PATTERN"], "app.py", "x = 2\n")
        self.write(clones["SOLO"], "app.py", "x = 3\n")
        df.blind(pair["id"], push=False)
        with self.assertRaises(df.Error):
            df.judge(pair["id"], "y", "y", "A", "w", followed_score="y", margin="clear")  # score first
        pair = df.score(pair["id"])
        sc = pair["score"]
        pattern_label = "AB"[pair["order"].index("PATTERN")]
        self.assertEqual((sc["leads"]["gates"], sc["decided_by"], sc["leader"]), (None, "oracle", pattern_label))
        self.assertIn("Leader: {} (decided by oracle)".format(pattern_label), df.score_table(sc))
        for clone in clones.values():
            self.assertEqual(subprocess.run(["git", "status", "--porcelain"], cwd=clone, capture_output=True,
                                            text=True).stdout, "")
            self.assertEqual(subprocess.run(["git", "worktree", "list"], cwd=clone, capture_output=True,
                                            text=True).stdout.count("\n"), 1)
        with self.assertRaises(df.Error):
            df.judge(pair["id"], "y", "y", "A", "w")  # --followed-score and --margin are required
        pair = df.judge(pair["id"], "y", "y", pattern_label, "oracle", followed_score="y", margin="clear")
        self.assertEqual((pair["judgment"]["followed_score"], pair["judgment"]["margin"]), (True, "clear"))

    def test_score_mutation_leaves_out_mutants_missed_by_both(self):
        cmd = ("if grep -q 'x = 2' app.py; then echo '{\"caught\": 3, \"missed\": [\"lib.py:9:1: shared op\"]}'; "
               "else echo '{\"caught\": 2, \"missed\": [\"lib.py:4:2: shared op\", \"app.py:1:1: replace x\"]}'; fi")
        pair = df.start(self.repo, "P1", "fix x", mutation_cmd=cmd)
        clones = self.clones(pair)
        self.write(clones["PATTERN"], "app.py", "x = 2\n")
        self.write(clones["SOLO"], "app.py", "x = 3\n")
        df.blind(pair["id"], push=False)
        sc = df.score(pair["id"])["score"]
        pattern_label = "AB"[pair["order"].index("PATTERN")]
        self.assertEqual(sc["shared_missed"], ["lib.py: shared op"])
        self.assertEqual((sc["decided_by"], sc["leader"]), ("mutation", pattern_label))

    def test_score_is_refused_for_old_pairs_and_p5(self):
        pair = df.start(self.repo, "P5", "review")
        self.assertNotIn("scoring", pair)
        with self.assertRaises(df.Error):
            df.start(self.repo, "P5", "review", oracle=self.oracle_dir(), oracle_cmd="true")
        pair = df.start(self.repo, "P1", "fix x")
        pair.pop("scoring")
        df.save(pair)
        df.blind(pair["id"], push=False)
        with self.assertRaises(df.Error):
            df.score(pair["id"])
        with self.assertRaises(df.Error):
            df.judge(pair["id"], "y", "y", "A", "w", followed_score="y")
        self.assertEqual(df.judge(pair["id"], "y", "y", "A", "w", margin="near")["judgment"]["margin"], "near")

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

    def test_parse_criteria_takes_the_longest_numbered_list(self):
        self.assertEqual(df.parse_criteria("1. a\n2. b\n\n1) x\n2) y\n3) z\n4. w"), ["x", "y", "z", "w"])
        self.assertEqual(df.parse_criteria("1. a\n2. b\n1. c\n2. d"), ["c", "d"])
        self.assertEqual(df.parse_criteria("2. not a list\nplain"), [])

    def test_report_shows_token_ratio_and_tag_counts(self):
        def cost(pattern_tokens, solo_tokens):
            def arm(n):
                return {"session": {"tokens": dict(dict.fromkeys(df.USAGE, 0), input_tokens=n)}, "runs": []}
            return {"PATTERN": arm(pattern_tokens), "SOLO": arm(solo_tokens)}
        pairs = [dict(closed("P1", True, True, "SOLO"), cost=cost(300, 100)),
                 dict(closed("P1", True, True, "SOLO"), cost=cost(500, 100)),
                 closed("P1", True, True, "tie")]
        pairs[0]["judgment"]["tags"] = {"robustness": "SOLO", "ux": "PATTERN"}
        pairs[1]["judgment"]["tags"] = {"robustness": "SOLO"}
        row = df.decide("P1", pairs)
        self.assertEqual(row["tokens"], 4.0)
        self.assertEqual(row["reasons"], {"robustness": {"PATTERN": 0, "SOLO": 2}, "ux": {"PATTERN": 1, "SOLO": 0}})
        self.assertIsNone(df.decide("P2", pairs)["tokens"])

    def test_report_counts_findings_and_uncheckable_pairs(self):
        pairs = [dict(closed("P1", True, True, "SOLO"), checkable_here=False,
                      verifier_findings={"real": 2, "false": 0, "items": [
                          {"real": True, "verdict": "PASS"}, {"real": True, "verdict": "PASS"}]}),
                 dict(closed("P1", True, True, "tie"), checkable_here=True,
                      verifier_findings={"real": 1, "false": 1, "items": None}),
                 dict(closed("P1", True, True, "PATTERN"))]
        self.assertEqual(df.findings_lines(pairs)[2], "- P1: 3 real, 1 false over 2 pair(s); 2 real in a PASS verdict")
        self.assertEqual(df.checkable_lines(pairs)[2], "- P1: 1 pair(s), 0 wins, 1 losses, 0 ties")
        self.assertEqual(df.findings_lines([closed("P1", True, True, "tie")]), [])

    def test_diff_size_leads_only_past_the_margin(self):
        def rows(da, db):
            return {"A": {"gates": True, "diff": da}, "B": {"gates": True, "diff": db}}
        self.assertEqual(df.score_leads(rows(100, 95), None)["diff"], None)
        self.assertEqual(df.score_leads(rows(100, 80), None)["diff"], "B")
        self.assertEqual(df.score_leads({"A": {"gates": False, "diff": 1}, "B": {"gates": True, "diff": 1}},
                                        None)["gates"], "B")

    def test_report_counts_near_ties_and_agreement_with_the_score(self):
        pairs = [closed("P1", True, True, "SOLO"), closed("P1", True, True, "tie"), closed("P1", True, True, "SOLO")]
        pairs[0]["judgment"].update(margin="near", followed_score=True)
        pairs[1]["judgment"].update(margin="near", followed_score=False)
        self.assertEqual(df.margin_lines(pairs)[2],
                         "- P1: 2 near tie(s) of 3 pair(s); followed the score in 1 of 2")
        self.assertEqual(df.margin_lines([closed("P1", True, True, "tie")]), [])

    def test_report_refused_while_the_window_is_open(self):
        today = datetime.date(2026, 12, 20)
        pairs = [closed("P1", True, True, "tie")]
        self.assertFalse(df.window_closed(pairs, today))
        self.assertTrue(df.window_closed(pairs, datetime.date(2027, 1, 1)))


if __name__ == "__main__":
    unittest.main()
