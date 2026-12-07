"""Pattern 3 (ADR-0003): Best of N as two workflows with a hook checkpoint, on real git worktrees in a
throwaway repo. Generate freezes each candidate as a commit; select is checked against the hook's
record; what is applied is the frozen commit, never a working tree."""
import json
import os
import subprocess

from helpers import GIT, S1, HookTestCase, rs
from lib import best_of_n as bon
from lib.diff_hash import diff_hash

GEN = "multi-agent-patterns:best-of-n"
SEL = "multi-agent-patterns:best-of-n-select"
GEN_ID, SEL_ID = "toolu_gen_01", "toolu_sel_01"
GOOD = "def slugify(text):\n    return text.lower().replace(' ', '-')\n"
BAD = "def slugify(text):\n    return text.replace(' ', '-')\n"


def git(root, *args):
    return subprocess.run(GIT + list(args), cwd=root, capture_output=True, text=True, check=True).stdout.strip()


class BestOfNTest(HookTestCase):
    def setUp(self):
        super().setUp()
        self.confirm()
        self.write(".gitignore", ".team/\n.claude/worktrees/\nhidden/\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "ignore hidden")
        self.base = git(self.root, "rev-parse", "HEAD")
        self.good = self.branch("cand-good", GOOD)
        self.bad = self.branch("cand-bad", BAD)
        self.write("hidden/test_edge.py", "edge case\n")
        self.write("hidden/test_basic.py", "basic case\n")

    def branch(self, name, text):
        git(self.root, "checkout", "-qb", name)
        self.write("textkit/slug.py", text)
        git(self.root, "commit", "-qam", name)
        sha = git(self.root, "rev-parse", "HEAD")
        git(self.root, "checkout", "-q", "-")
        return sha

    def gen_args(self, **overrides):
        args = {"original_task": "Make slugify lowercase and hyphenate.", "decisions": "- keep the signature",
                "base_sha": self.base, "seed": 7, "models": ["sonnet"], "extra_candidates": ["cand-good", "cand-bad"],
                "hidden_tests": ["hidden/test_edge.py", "hidden/test_basic.py"],
                "test_command": "python3 -m unittest discover -s tests", "case_command": "PYTHONPATH=. python3 {case}"}
        args.update(overrides)
        return {k: v for k, v in args.items() if v is not None}

    def launch(self, name, args, tool_use_id):
        p = self.payload("pretooluse_workflow_review", session_id=S1, tool_use_id=tool_use_id)
        p["tool_input"] = {"name": name, "args": args}
        return self.run_hook("on_run_entry.py", p)

    def notify(self, tool_use_id, result, status="completed"):
        p = self.payload("userpromptsubmit_review_notification")
        p["prompt"] = (p["prompt"]
                       .replace("toolu_fixture_07", tool_use_id)
                       .replace('{"verdict":"APPROVE","findings":[],"refuted":[],"unverified":0,"capped":0,"capped_blocking":0}',
                                json.dumps(result))
                       .replace("<status>completed</status>", "<status>{}</status>".format(status)))
        return self.run_hook("on_verdict.py", p)

    def path(self, name):
        return os.path.join(self.root, ".claude", "worktrees", "map-{}-{}".format(self.base[:12], name))

    def candidate_writes(self, key, files):
        for rel, text in files.items():
            full = os.path.join(self.path(key), rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w") as f:
                f.write(text)

    def worktrees(self):
        return [l for l in git(self.root, "worktree", "list", "--porcelain").splitlines() if l.startswith("worktree ")]

    def read(self, rel):
        with open(os.path.join(self.root, rel)) as f:
            return f.read()

    def generate(self, live_text=GOOD, result=None, **overrides):
        """Launch and report the generate workflow. Returns the select args the hook handed out."""
        self.assertExit(self.launch(GEN, self.gen_args(**overrides), GEN_ID), 0)
        if live_text is not None:
            self.candidate_writes("cand-0", {"textkit/slug.py": live_text})
        r = self.notify(GEN_ID, result or {"candidates": [{"index": 0, "summary": "done"}], "cases": None})
        self.assertExit(r, 0)
        pending = self.run_state()["pending_best-of-n-select"]
        return pending["args"] if pending else None, self.context(r)

    def labels_by_source(self):
        return {c["source"]: label for label, c in self.run_state()["best_of_n"]["candidates"].items()}

    def select_result(self, args, passes, winner, decided_by="cases", visible=None):
        """passes: {label: [case ids passed]}."""
        visible = visible or {}
        return {"winner": winner, "decided_by": decided_by, "candidates": [
            {"label": c["label"], "visible_pass": visible.get(c["label"], True),
             "cases": {case: case in passes.get(c["label"], []) for case in args["cases"]}}
            for c in args["candidates"]]}

    def run_select(self, args, result, status="completed"):
        self.assertExit(self.launch(SEL, args, SEL_ID), 0)
        return self.notify(SEL_ID, result, status=status)

    # --- launch of best-of-n -------------------------------------------------------------------------

    def test_launch_creates_live_worktrees_at_base_and_records_planted_shas(self):
        self.assertExit(self.launch(GEN, self.gen_args(models=["opus", "sonnet"]), GEN_ID), 0)
        run = self.run_state()
        pending = run["pending_best-of-n"]
        self.assertEqual((run["pattern"], pending["live"]), ("best-of-n", {"cand-0": "opus", "cand-1": "sonnet"}))
        self.assertEqual(pending["planted"], [{"ref": "cand-good", "sha": self.good}, {"ref": "cand-bad", "sha": self.bad}])
        for key in ("cand-0", "cand-1"):
            self.assertEqual(git(self.path(key), "rev-parse", "HEAD"), self.base)
        self.assertEqual(len(self.worktrees()), 3)

    def test_default_models_are_opus_sonnet_sonnet(self):
        self.assertExit(self.launch(GEN, self.gen_args(models=None, extra_candidates=None), GEN_ID), 0)
        self.assertEqual(self.run_state()["pending_best-of-n"]["live"],
                         {"cand-0": "opus", "cand-1": "sonnet", "cand-2": "sonnet"})

    def test_launch_refusals(self):
        os.symlink(os.path.dirname(self.root), os.path.join(self.root, "hidden", "outside"))
        self.write("hidden/big.py", "x" * (bon.MAX_CASE_BYTES + 1))
        os.makedirs(os.path.join(self.root, "hidden", "dir.py"))
        cases = {
            "no task": self.gen_args(original_task=""),
            "bad base": self.gen_args(base_sha="0" * 40),
            "seed": self.gen_args(seed="7"),
            "case command": self.gen_args(case_command="python3 x"),
            "model": self.gen_args(models=["gpt"]),
            "not a ref": self.gen_args(extra_candidates=["nope"]),
            "ref is base": self.gen_args(extra_candidates=["HEAD"]),
            "same commit twice": self.gen_args(extra_candidates=["cand-good", self.good]),
            "too few": self.gen_args(models=["sonnet"], extra_candidates=None),
            "too many": self.gen_args(models=["sonnet"] * 5),
            "tracked hidden": self.gen_args(hidden_tests=["textkit/slug.py"]),
            "symlink out": self.gen_args(hidden_tests=["hidden/outside"]),
            "absolute": self.gen_args(hidden_tests=[os.path.join(self.root, "hidden/test_edge.py")]),
            "dotdot": self.gen_args(hidden_tests=["../x.py"]),
            "under .claude": self.gen_args(hidden_tests=[".claude/worktrees/x.py"]),
            "not regular": self.gen_args(hidden_tests=["hidden/dir.py"]),
            "too big": self.gen_args(hidden_tests=["hidden/big.py"]),
        }
        for label, args in cases.items():
            with self.subTest(label):
                self.assertExit(self.launch(GEN, args, GEN_ID), 2)
        self.assertIsNone(self.run_state())
        self.assertEqual(len(self.worktrees()), 1)

    def test_launch_refusals_dirty_tree_foreign_ref_and_hidden_test_rules(self):
        side = self.branch_from(self.base + "~1", "side", "def slugify(text):\n    return 'side'\n")
        for i in range(bon.MAX_CASES + 1):
            self.write("hidden/test_many_{}.py".format(i), "x\n")
        self.write("hidden/sub/test_edge.py", "same name\n")
        cases = {
            "ref not descending from base": (self.gen_args(extra_candidates=[side]), "extra candidate"),
            "under .team": (self.gen_args(hidden_tests=[".team/runs/x.py"]), "must not be outside the repo"),
            "more than MAX_CASES": (self.gen_args(hidden_tests=["hidden/test_many_{}.py".format(i)
                                                                for i in range(bon.MAX_CASES + 1)]), "1 to 16"),
            "duplicate file name": (self.gen_args(hidden_tests=["hidden/test_edge.py", "hidden/sub/test_edge.py"]),
                                    "share the file name"),
        }
        for label, (args, reason) in cases.items():
            with self.subTest(label):
                r = self.launch(GEN, args, GEN_ID)
                self.assertExit(r, 2)
                self.assertIn(reason, r.stderr)
        self.write("textkit/slug.py", "dirty\n")
        r = self.launch(GEN, self.gen_args(), GEN_ID)
        self.assertExit(r, 2)
        self.assertIn("Commit or stash first", r.stderr)
        self.assertIsNone(self.run_state())
        self.assertEqual(len(self.worktrees()), 1)

    def branch_from(self, start, name, text):
        git(self.root, "checkout", "-q", "-b", name, start)
        self.write("textkit/slug.py", text)
        git(self.root, "commit", "-qam", name)
        sha = git(self.root, "rev-parse", "HEAD")
        git(self.root, "checkout", "-q", "-")
        return sha

    def test_labels_are_seeded_opaque_and_unique(self):
        same = bon.labels(7, "run-1", 4)
        self.assertEqual(same, bon.labels(7, "run-1", 4))
        self.assertEqual(len(set(same)), 4)
        self.assertTrue(all(l.startswith("c") and len(l) >= 7 for l in same))
        self.assertNotEqual(same, bon.labels(8, "run-1", 4))
        self.assertNotEqual(same, bon.labels(7, "run-2", 4))

    def test_hidden_test_that_is_not_ignored_is_refused(self):
        self.write(".git/info/exclude", "loose_test.py\n")
        self.write("loose_test.py", "x\n")
        self.assertExit(self.launch(GEN, self.gen_args(hidden_tests=["hidden/test_edge.py"]), GEN_ID), 0)
        self.assertIsNone(bon.hidden_problem(self.root, self.base, "loose_test.py"))
        self.write(".git/info/exclude", "")
        self.assertIn("gitignored", bon.hidden_problem(self.root, self.base, "loose_test.py"))

    def test_leftover_cases_dir_or_copy_from_another_run_blocks_the_launch(self):
        for name in ("cases", "eval-c123456"):
            with self.subTest(name):
                os.makedirs(self.path(name))
                r = self.launch(GEN, self.gen_args(), GEN_ID)
                self.assertExit(r, 2)
                self.assertIn("already exists", r.stderr)
                self.assertFalse(os.path.exists(self.path("cand-0")))
                os.rmdir(self.path(name))

    def test_hidden_file_in_base_is_refused(self):
        git(self.root, "add", "-f", "hidden/test_edge.py")
        git(self.root, "commit", "-qm", "leak")
        r = self.launch(GEN, self.gen_args(base_sha=git(self.root, "rev-parse", "HEAD"), extra_candidates=None,
                                           models=["sonnet", "sonnet"]), GEN_ID)
        self.assertExit(r, 2)
        self.assertIn("tracked", r.stderr)

    # --- checkpoint ----------------------------------------------------------------------------------

    def test_checkpoint_freezes_candidates_writes_cases_and_hands_out_exact_select_args(self):
        args, ctx = self.generate()
        run = self.run_state()
        self.assertEqual(run["best_of_n"]["status"], "awaiting_select")
        self.assertEqual(run["pending_best-of-n"], None)
        self.assertEqual((args["cases"], args["cases_source"]), (["test_basic.py", "test_edge.py"], "user"))
        by_source = self.labels_by_source()
        self.assertEqual(sorted(by_source), ["model:sonnet#0", "ref:cand-bad", "ref:cand-good"])
        self.assertEqual([c["label"] for c in args["candidates"]], sorted(by_source.values()))
        for c in args["candidates"]:
            self.assertEqual(git(self.path("eval-" + c["label"]), "rev-parse", "HEAD"), c["sha"])
        self.assertEqual(next(c for c in args["candidates"] if c["label"] == by_source["ref:cand-good"])["sha"], self.good)
        self.assertEqual(self.read(".claude/worktrees/map-{}-cases/test_edge.py".format(self.base[:12])), "edge case\n")
        self.assertFalse(os.path.exists(self.path("cand-0")))
        self.assertIn(json.dumps(args, sort_keys=True), ctx)
        self.assertNotIn("sonnet", json.dumps(args))
        self.assertEqual(run["status"], "active")  # waiting for select

    def test_invalid_live_candidates_get_no_copy(self):
        self.assertExit(self.launch(GEN, self.gen_args(models=["sonnet", "opus"]), GEN_ID), 0)
        self.candidate_writes("cand-0", {"textkit/slug.py": GOOD, ".team/runs/forged.json": "{}"})
        self.assertExit(self.notify(GEN_ID, {"candidates": []}), 0)
        record = self.run_state()["best_of_n"]
        reasons = {e["source"]: e["reason"] for e in record["invalid"]}
        self.assertIn("control paths", reasons["model:sonnet#0"])
        self.assertEqual(reasons["model:opus#1"], "changed nothing")
        self.assertEqual(sorted(c["source"] for c in record["candidates"].values()), ["ref:cand-bad", "ref:cand-good"])

    def test_generated_cases_come_from_structured_output(self):
        args, _ = self.generate(hidden_tests=None, result={"candidates": [], "cases": [
            {"name": "test_gen_a.py", "content": "a\n"}, {"name": "test_gen_b.py", "content": "b\n"}]})
        self.assertEqual((args["cases"], args["cases_source"]), (["test_gen_a.py", "test_gen_b.py"], "generated"))

    def test_bad_generated_cases_are_dropped_whole(self):
        args, ctx = self.generate(hidden_tests=None, result={"candidates": [], "cases": [
            {"name": "ok.py", "content": "a"}, {"name": "../escape.py", "content": "b"}]})
        self.assertEqual(args["cases"], [])
        self.assertIn("invalid case", ctx)

    def test_main_tree_modified_before_checkpoint_stops_everything(self):
        self.assertExit(self.launch(GEN, self.gen_args(), GEN_ID), 0)
        self.candidate_writes("cand-0", {"textkit/slug.py": GOOD})
        self.write("textkit/slug.py", "written through an absolute path\n")
        r = self.notify(GEN_ID, {"candidates": []})
        run = self.run_state()
        self.assertEqual((run["best_of_n"]["status"], run["pending_best-of-n-select"]), ("main_tree_modified", None))
        self.assertIn("main tree modified during run", self.context(r))
        self.assertEqual(len(run["best_of_n"]["patches"]), 3)
        self.assertEqual(len(self.worktrees()), 1)

    def test_live_candidate_that_does_not_descend_from_base_is_invalid(self):
        self.assertExit(self.launch(GEN, self.gen_args(models=["sonnet"]), GEN_ID), 0)
        tree = self.path("cand-0")
        git(tree, "checkout", "-q", "--detach", self.base + "~1")
        self.candidate_writes("cand-0", {"textkit/slug.py": GOOD})
        git(tree, "commit", "-qam", "rewritten history")
        self.assertExit(self.notify(GEN_ID, {"candidates": []}), 0)
        record = self.run_state()["best_of_n"]
        self.assertEqual([e["source"] for e in record["invalid"]], ["model:sonnet#0"])
        self.assertEqual(sorted(c["source"] for c in record["candidates"].values()), ["ref:cand-bad", "ref:cand-good"])

    def test_head_moved_before_checkpoint_stops_everything(self):
        self.assertExit(self.launch(GEN, self.gen_args(), GEN_ID), 0)
        self.candidate_writes("cand-0", {"textkit/slug.py": GOOD})
        git(self.root, "commit", "-q", "--allow-empty", "-m", "moved")
        r = self.notify(GEN_ID, {"candidates": []})
        run = self.run_state()
        self.assertEqual((run["best_of_n"]["status"], run["pending_best-of-n-select"]), ("main_tree_modified", None))
        self.assertIn("main tree modified during run", self.context(r))
        self.assertEqual(len(self.worktrees()), 1)

    def test_failed_generate_applies_nothing_and_cleans_up(self):
        self.assertExit(self.launch(GEN, self.gen_args(), GEN_ID), 0)
        self.notify(GEN_ID, {}, status="failed")
        run = self.run_state()
        self.assertEqual((run["best_of_n"]["status"], run["status"]), ("not_completed", "ended"))
        self.assertEqual(len(self.worktrees()), 1)

    # --- launch of best-of-n-select ------------------------------------------------------------------

    def test_select_needs_a_pending_record_and_the_exact_args(self):
        self.assertExit(self.launch(SEL, {"base_sha": self.base}, SEL_ID), 2)
        args, _ = self.generate()
        changes = {
            "sha": dict(args, candidates=[dict(args["candidates"][0], sha=self.base)] + args["candidates"][1:]),
            "label": dict(args, candidates=[dict(args["candidates"][0], label="cX")] + args["candidates"][1:]),
            "lines": dict(args, candidates=[dict(args["candidates"][0], lines=0)] + args["candidates"][1:]),
            "cases": dict(args, cases=["test_edge.py"]),
            "cases_sha": dict(args, cases_sha="0" * 64),
            "original_task": dict(args, original_task="something else"),
            "test_command": dict(args, test_command="true"),
            "case_command": dict(args, case_command="true {case}"),
            "extra key": dict(args, models=["opus"]),
        }
        for label, changed in changes.items():
            with self.subTest(label):
                r = self.launch(SEL, changed, SEL_ID)
                self.assertExit(r, 2)
                self.assertIn("differ from the hook's record", r.stderr)
        self.assertExit(self.launch(SEL, args, SEL_ID), 0)
        self.assertEqual(self.run_state()["pending_best-of-n-select"]["tool_use_id"], SEL_ID)
        self.assertExit(self.launch(SEL, args, "toolu_again"), 2)

    def test_select_refuses_any_other_frozen_arg(self):
        args, _ = self.generate()
        changes = {
            "decisions": dict(args, decisions="- something else"),
            "seed": dict(args, seed=8),
            "base_sha": dict(args, base_sha="0" * 40),
            "cases_source": dict(args, cases_source="generated"),
        }
        for label, changed in changes.items():
            with self.subTest(label):
                r = self.launch(SEL, changed, SEL_ID)
                self.assertExit(r, 2)
                self.assertIn("differ from the hook's record", r.stderr)
        self.assertExit(self.launch(SEL, args, SEL_ID), 0)

    # --- select notification -------------------------------------------------------------------------

    def test_winner_frozen_commit_is_applied_byte_for_byte_despite_generated_artifacts(self):
        args, _ = self.generate(live_text=BAD)
        by_source = self.labels_by_source()
        good = by_source["ref:cand-good"]
        for c in args["candidates"]:  # running the tests leaves bytecode in every copy and in the cases
            self.candidate_writes("eval-" + c["label"], {"textkit/__pycache__/slug.cpython-312.pyc": "bytecode"})
        self.candidate_writes("cases", {"__pycache__/test_edge.cpython-312.pyc": "bytecode"})
        passes = {l: ["test_basic.py"] for l in by_source.values()}
        passes[good] = ["test_basic.py", "test_edge.py"]
        r = self.run_select(args, self.select_result(args, passes, good))
        self.assertExit(r, 0)
        self.assertEqual(self.read("textkit/slug.py"), GOOD)
        self.assertEqual(git(self.root, "diff", "--binary", self.base), git(self.root, "diff", "--binary", self.base, self.good))
        run = self.run_state()
        record = run["best_of_n"]
        self.assertEqual((record["status"], record["winner_source"], record["decided_by"]), ("applied", "ref:cand-good", "cases"))
        self.assertEqual((record["discriminating_cases"], record["suspect_cases"], record["cases_source"]), (1, [], "user"))
        self.assertEqual(record["candidates"][good]["source"], "ref:cand-good")
        self.assertTrue(record["artifact"].endswith("best-of-n.cases.winner-ref-cand-good.json"))
        self.assertTrue(os.path.isfile(os.path.join(self.root, record["artifact"])))
        self.assertEqual((run["status"], run["pending_best-of-n-select"]), ("ended", None))
        self.assertEqual(len(self.worktrees()), 1)
        self.assertFalse(os.path.exists(self.path("cases")))
        self.assertIn("multi-agent-patterns:verify", self.context(r))
        self.assertIn("({}) applied".format("ref:cand-good"), self.context(r))

    def test_any_modified_copy_or_case_voids_the_selection(self):
        def tracked(args):
            self.candidate_writes("eval-" + args["candidates"][1]["label"], {"textkit/slug.py": "tampered\n"})

        def untracked(args):
            self.candidate_writes("eval-" + args["candidates"][0]["label"], {"textkit/helper.py": "x\n"})

        def ignored(args):
            self.candidate_writes("eval-" + args["candidates"][0]["label"], {"hidden/x.py": "x\n"})

        def control(args):
            self.candidate_writes("eval-" + args["candidates"][0]["label"], {".team/x.json": "{}"})

        def head_moved(args):
            git(self.path("eval-" + args["candidates"][0]["label"]), "checkout", "-q", "--detach", self.base)

        def case(args):
            self.candidate_writes("cases", {"test_edge.py": "always passes\n"})

        def main_tree(args):
            self.write("textkit/slug.py", "main tree\n")

        def main_head_moved(args):
            git(self.root, "commit", "-q", "--allow-empty", "-m", "moved")

        for tamper in (tracked, untracked, ignored, control, head_moved, case, main_tree, main_head_moved):
            with self.subTest(tamper.__name__):
                self.setUp()
                args, _ = self.generate()
                tamper(args)
                good = self.labels_by_source()["ref:cand-good"]
                r = self.run_select(args, self.select_result(args, {good: args["cases"]}, good))
                self.assertExit(r, 0)
                record = self.run_state()["best_of_n"]
                self.assertEqual(record["status"], "void")
                self.assertIn("selection void", self.context(r))
                self.assertEqual(len(record["patches"]), 3)
                self.assertIn("best-of-n.void.winner-none.json", record["artifact"])
                expected = "main tree\n" if tamper is main_tree else "def slugify(text):\n    return text\n"
                self.assertEqual(self.read("textkit/slug.py"), expected)
                self.assertEqual(len(self.worktrees()), 1)

    def test_winner_must_be_in_the_eligible_max_score_set(self):
        for label in ("loser", "unknown", "judge without a tie"):
            with self.subTest(label):
                self.setUp()
                args, _ = self.generate()
                by_source = self.labels_by_source()
                good, bad = by_source["ref:cand-good"], by_source["ref:cand-bad"]
                winner, by = {"loser": (bad, "cases"), "unknown": ("cZZZ", "cases"),
                              "judge without a tie": (good, "judge")}[label]
                passes = {good: args["cases"], bad: ["test_basic.py"]}
                r = self.run_select(args, self.select_result(args, passes, winner, decided_by=by))
                self.assertEqual(self.run_state()["best_of_n"]["status"], "rejected")
                self.assertIn("not allowed", self.context(r))
                self.assertEqual(self.read("textkit/slug.py"), "def slugify(text):\n    return text\n")
                self.assertEqual(len(self.worktrees()), 1)

    def test_ineligible_top_scorer_and_ties(self):
        args, _ = self.generate()
        by_source = self.labels_by_source()
        good, bad, live = by_source["ref:cand-good"], by_source["ref:cand-bad"], by_source["model:sonnet#0"]
        # good fails the visible tests: the tie between bad and live goes to the judge.
        result = self.select_result(args, {good: args["cases"], bad: ["test_basic.py"], live: ["test_basic.py"]},
                                    live, decided_by="judge", visible={good: False})
        self.run_select(args, result)
        record = self.run_state()["best_of_n"]
        self.assertEqual((record["status"], record["winner_source"], record["decided_by"]), ("applied", "model:sonnet#0", "judge"))
        self.assertEqual(record["discriminating_cases"], 1)
        self.assertAlmostEqual(record["tie_rate"], 1 / 3, places=3)

    def test_no_eligible_candidate_means_no_winner(self):
        args, _ = self.generate()
        result = self.select_result(args, {}, None, decided_by="none",
                                    visible={c["label"]: False for c in args["candidates"]})
        self.run_select(args, result)
        record = self.run_state()["best_of_n"]
        self.assertEqual((record["status"], record["decided_by"], record["warning"]), ("no_winner", "none", "evaluator did not discriminate"))
        self.assertIn("best-of-n.none.winner-none.json", record["artifact"])

    def test_generated_case_failed_by_all_is_suspect_but_a_user_case_is_not(self):
        args, _ = self.generate(hidden_tests=None, result={"cases": [
            {"name": "test_a.py", "content": "a"}, {"name": "test_wrong.py", "content": "b"}]})
        good = self.labels_by_source()["ref:cand-good"]
        self.run_select(args, self.select_result(args, {good: ["test_a.py"]}, good))
        record = self.run_state()["best_of_n"]
        self.assertEqual((record["suspect_cases"], record["counted_cases"], record["cases_source"]), (["test_wrong.py"], 1, "generated"))
        self.setUp()
        args, _ = self.generate()
        good = self.labels_by_source()["ref:cand-good"]
        self.run_select(args, self.select_result(args, {good: ["test_basic.py"]}, good))
        self.assertEqual(self.run_state()["best_of_n"]["suspect_cases"], [])

    def test_failed_select_applies_nothing_and_cleans_up(self):
        args, _ = self.generate()
        self.run_select(args, {}, status="failed")
        self.assertEqual(self.run_state()["best_of_n"]["status"], "not_completed")
        self.assertEqual(len(self.worktrees()), 1)
        self.assertFalse(os.path.exists(self.path("cases")))

    # --- lifecycle -----------------------------------------------------------------------------------

    def test_no_select_marks_the_run_incomplete_on_run_ctl_end_session_end_and_relaunch(self):
        self.start_run(pattern="best-of-n-pattern")
        self.generate()
        out = subprocess.run(["python3", rs.RUN_CTL, "--root", self.root, "end", "--session", S1],
                             capture_output=True, text=True)
        self.assertIn("Removed 4 worktree(s)", out.stdout)  # 3 copies + the cases directory
        run = self.run_state()
        self.assertEqual((run["best_of_n"]["status"], run["pending_best-of-n-select"]), ("incomplete", None))
        self.assertEqual(len(self.worktrees()), 1)

        self.generate()  # a new ephemeral run
        p = self.payload("pretooluse_edit_no_run_session", session_id=S1, hook_event_name="SessionEnd", reason="other")
        self.assertExit(self.run_hook("on_session_end.py", p), 0)
        self.assertEqual(self.run_state()["best_of_n"]["status"], "incomplete")
        self.assertEqual(len(self.worktrees()), 1)

        self.start_run(pattern="best-of-n-pattern")
        self.generate()
        self.assertExit(self.launch(GEN, self.gen_args(), "toolu_gen_02"), 0)  # relaunch replaces the stale one
        run = self.run_state()
        self.assertEqual((run["best_of_n"]["status"], run["pending_best-of-n-select"]), ("incomplete", None))
        self.assertEqual(len(self.worktrees()), 2)  # main + the new live candidate

    def test_applied_winner_makes_an_earlier_pass_stale(self):
        self.start_run(pattern="best-of-n-pattern")
        rs.update(self.root, S1, lambda r: r.update(verdict={"verdict": "PASS", "diff_sha": diff_hash(self.root),
                                                             "findings": [], "wf_run_id": "wf_x"}))
        args, _ = self.generate()
        good = self.labels_by_source()["ref:cand-good"]
        self.run_select(args, self.select_result(args, {good: args["cases"]}, good))
        self.assertEqual(self.run_state()["best_of_n"]["status"], "applied")
        r = self.run_hook("gate_task_completed.py", self.payload("taskcompleted_impl"))
        self.assertExit(r, 2)
        self.assertIn("Stale verdict", r.stderr)

    def test_run_reaches_history(self):
        args, _ = self.generate()
        good = self.labels_by_source()["ref:cand-good"]
        self.run_select(args, self.select_result(args, {good: args["cases"]}, good))
        self.start_run()
        history = os.listdir(rs.history_dir(self.root))
        self.assertEqual(len(history), 1)
        with open(os.path.join(rs.history_dir(self.root), history[0])) as f:
            self.assertEqual(json.load(f)["best_of_n"]["winner_source"], "ref:cand-good")

    def test_no_run_no_gate(self):
        p = self.payload("userpromptsubmit_review_notification")
        self.assertExit(self.run_hook("on_verdict.py", p), 0)
        self.assertIsNone(self.run_state())
