"""Pattern 2 (ADR-0002): lane ownership in agent teams, and the lanes workflow fallback with real git
worktrees in a throwaway repo (candidate = commit, apply, cleanup)."""
import json
import os
import subprocess

from helpers import GIT, S1, S2, HookTestCase, rs
from lib.diff_hash import diff_hash

LANES = "multi-agent-patterns:lanes"


def git(root, *args):
    return subprocess.run(GIT + list(args), cwd=root, capture_output=True, text=True, check=True).stdout.strip()


class TeamOwnershipTest(HookTestCase):
    def spawn(self, name, scope_lines):
        p = self.payload("pretooluse_agent_lead_spawn_lane")
        p["tool_input"]["name"] = name
        p["tool_input"]["prompt"] = p["tool_input"]["prompt"].replace(
            "<lane_scope>\n- textkit/slug.py\n</lane_scope>", "<lane_scope>\n{}\n</lane_scope>".format(scope_lines))
        return self.run_hook("gate_handoff.py", p)

    def edit(self, rel, agent_type="lane-b"):
        p = self.payload("pretooluse_edit_teammate_out_of_scope")
        p["tool_input"]["file_path"] = os.path.join(self.root, rel)
        if agent_type is None:
            del p["agent_type"], p["agent_id"]
        else:
            p["agent_type"] = agent_type
        return self.run_hook("gate_control_files.py", p)

    def test_spawn_registers_the_lane_scope(self):
        self.start_run(pattern="parallel-lanes")
        self.assertExit(self.run_hook("gate_handoff.py", self.payload("pretooluse_agent_lead_spawn_lane")), 0)
        self.assertEqual(self.run_state()["owners"], {"lane-a": ["textkit/slug.py"]})

    def test_overlapping_scope_is_rejected_and_disjoint_one_registered(self):
        self.start_run(pattern="parallel-lanes")
        self.assertExit(self.spawn("lane-a", "- textkit/slug.py"), 0)
        r = self.spawn("lane-b", "- textkit/")
        self.assertExit(r, 2)
        self.assertIn("overlaps lane 'lane-a'", r.stderr)
        self.assertExit(self.spawn("lane-b", "- textkit/counts.py\n- tests/test_counts.py"), 0)
        self.assertEqual(sorted(self.run_state()["owners"]), ["lane-a", "lane-b"])

    def test_respawn_of_the_same_lane_replaces_its_scope(self):
        self.start_run(pattern="parallel-lanes")
        self.assertExit(self.spawn("lane-a", "- textkit/slug.py"), 0)
        self.assertExit(self.spawn("lane-a", "- textkit/"), 0)
        self.assertEqual(self.run_state()["owners"]["lane-a"], ["textkit/"])

    def test_invalid_scope_is_rejected(self):
        self.start_run(pattern="parallel-lanes")
        self.assertExit(self.spawn("lane-a", "- ../outside.py"), 2)
        self.assertExit(self.spawn("lane-a", ""), 2)

    def test_spawn_without_lane_scope_registers_nothing(self):
        self.start_run(pattern="parallel-lanes")
        p = self.payload("pretooluse_agent_lead_spawn_lane")
        p["tool_input"]["prompt"] = p["tool_input"]["prompt"].replace("<lane_scope>\n- textkit/slug.py\n</lane_scope>", "")
        self.assertExit(self.run_hook("gate_handoff.py", p), 0)
        self.assertEqual(self.run_state()["owners"], {})

    def test_edit_gate_follows_ownership(self):
        self.start_run(pattern="parallel-lanes")
        rs.update(self.root, S1, lambda r: r.update(owners={"lane-b": ["textkit/counts.py"]}))
        r = self.edit("tests/test_counts.py")
        self.assertExit(r, 2)
        self.assertIn("outside its scope", r.stderr)
        self.assertExit(self.edit("textkit/counts.py"), 0)
        self.assertExit(self.edit("tests/test_counts.py", agent_type=None), 0)  # the lead
        self.assertExit(self.edit("tests/test_counts.py", agent_type="verifier-1"), 0)  # not a lane

    def test_no_run_no_ownership_gate(self):
        p = self.payload("pretooluse_edit_teammate_out_of_scope", session_id=S2)
        self.assertExit(self.run_hook("gate_control_files.py", p), 0)
        self.assertExit(self.run_hook("gate_handoff.py", self.payload("pretooluse_agent_lead_spawn_lane", session_id=S2)), 0)

    def completed(self, subject="Implement counts"):
        p = self.payload("taskcompleted_impl", task_subject=subject)
        return self.run_hook("gate_task_completed.py", p)

    def test_backstop_rejects_changed_files_outside_every_lane(self):
        self.start_run(pattern="parallel-lanes")
        rs.update(self.root, S1, lambda r: r.update(owners={"lane-a": ["textkit/slug.py"]}))
        self.write("textkit/slug.py", "def slugify(text):\n    return text.lower()\n")
        self.write("textkit/__pycache__/slug.cpython-312.pyc", "x")  # generated: ignored
        self.assertExit(self.completed(), 0)
        self.write("stray.py", "x = 1\n")  # e.g. written through Bash
        r = self.completed()
        self.assertExit(r, 2)
        self.assertIn("stray.py", r.stderr)

    def test_backstop_is_off_without_lanes(self):
        self.start_run()
        self.write("stray.py", "x = 1\n")
        self.assertExit(self.completed(), 0)


class LanesWorkflowTest(HookTestCase):
    def setUp(self):
        super().setUp()
        self.write("textkit/counts.py", "def word_freq(text):\n    return {}\n")
        self.write(".gitignore", ".team/\n.claude/worktrees/\n*.log\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "two modules")
        self.base = git(self.root, "rev-parse", "HEAD")

    def lanes_args(self, **overrides):
        args = {"original_task": "Implement slugify and word_freq.", "decisions": "- none", "base_sha": self.base,
                "lanes": [{"name": "lane-a", "scope": ["textkit/slug.py"], "task": "slugify"},
                          {"name": "lane-b", "scope": ["textkit/counts.py"], "task": "word_freq"}]}
        args.update(overrides)
        return args

    def launch(self, args=None):
        p = self.payload("pretooluse_workflow_review")
        p["tool_input"] = {"name": LANES, "args": self.lanes_args() if args is None else args}
        return self.run_hook("on_run_entry.py", p)

    def lane_commit(self, name, files):
        """A worktree under .claude/worktrees/ with one commit on top of base, like a lane agent makes."""
        path = os.path.join(self.root, ".claude", "worktrees", name)
        git(self.root, "worktree", "add", "-q", "-b", "worktree-" + name, path, self.base)
        for rel, text in files.items():
            full = os.path.join(path, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w") as f:
                f.write(text)
        git(path, "add", "-A", "-f")
        git(path, "commit", "-qm", name)
        return git(path, "rev-parse", "HEAD")

    def notify(self, lanes, status="completed"):
        p = self.payload("userpromptsubmit_review_notification")
        result = json.dumps({"lanes": lanes})
        p["prompt"] = p["prompt"].replace(
            '{"verdict":"APPROVE","findings":[],"refuted":[],"unverified":0,"capped":0,"capped_blocking":0}', result)
        p["prompt"] = p["prompt"].replace("<status>completed</status>", "<status>{}</status>".format(status))
        return self.run_hook("on_verdict.py", p)

    def worktrees(self):
        return [l for l in git(self.root, "worktree", "list", "--porcelain").splitlines() if l.startswith("worktree ")]

    def read(self, rel):
        with open(os.path.join(self.root, rel)) as f:
            return f.read()

    def test_valid_launch_opens_a_run_with_owners_and_pending(self):
        self.assertExit(self.launch(), 0)
        run = self.run_state()
        self.assertEqual((run["pattern"], run["status"]), ("lanes", "active"))
        self.assertEqual(run["owners"], {"lane-a": ["textkit/slug.py"], "lane-b": ["textkit/counts.py"]})
        self.assertEqual((run["pending_lanes"]["base_sha"], run["pending_lanes"]["lanes"]), (self.base, ["lane-a", "lane-b"]))

    def test_launch_refused_on_overlap_bad_base_dirty_tree_or_bad_names(self):
        overlapping = self.lanes_args(lanes=[{"name": "a", "scope": ["textkit/"], "task": "x"},
                                             {"name": "b", "scope": ["textkit/counts.py"], "task": "y"}])
        cases = {
            "overlap": overlapping,
            "glob overlap": self.lanes_args(lanes=[{"name": "a", "scope": ["textkit/*.py"], "task": "x"},
                                                  {"name": "b", "scope": ["textkit/s*"], "task": "y"}]),
            "base": self.lanes_args(base_sha="0" * 40),
            "short base": self.lanes_args(base_sha=self.base[:12]),
            "duplicate name": self.lanes_args(lanes=[{"name": "a", "scope": ["x.py"], "task": "x"},
                                                     {"name": "a", "scope": ["y.py"], "task": "y"}]),
            "no lanes": self.lanes_args(lanes=[]),
        }
        for label, args in cases.items():
            with self.subTest(label):
                self.assertExit(self.launch(args), 2)
        self.write("textkit/slug.py", "dirty\n")
        r = self.launch()
        self.assertExit(r, 2)
        self.assertIn("Commit or stash first", r.stderr)
        self.assertIsNone(self.run_state())

    def test_in_scope_lane_applied_out_of_scope_lane_rejected_and_worktrees_removed(self):
        self.assertExit(self.launch(), 0)
        a = self.lane_commit("lane-a", {"textkit/slug.py": "def slugify(text):\n    return text.lower()\n"})
        b = self.lane_commit("lane-b", {"textkit/counts.py": "def word_freq(text):\n    return {'a': 1}\n",
                                        "textkit/slug.py": "lane b was here\n"})
        r = self.notify([{"name": "lane-a", "commit_sha": a}, {"name": "lane-b", "commit_sha": b}])
        self.assertExit(r, 0)
        self.assertIn("text.lower()", self.read("textkit/slug.py"))
        self.assertEqual(self.read("textkit/counts.py"), "def word_freq(text):\n    return {}\n")
        run = self.run_state()
        self.assertEqual((run["lanes"]["lanes"]["lane-a"]["status"], run["lanes"]["lanes"]["lane-b"]["status"]),
                         ("applied", "rejected"))
        self.assertEqual(run["lanes"]["lanes"]["lane-b"]["outside"], ["textkit/slug.py"])
        self.assertEqual((run["status"], run["pending_lanes"]), ("ended", None))
        self.assertEqual(len(self.worktrees()), 1)
        self.assertNotIn("worktree-lane-a", git(self.root, "branch", "--list"))
        self.assertIn("multi-agent-patterns:verify", json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"])

    def test_bad_shas_are_rejected(self):
        self.assertExit(self.launch(), 0)
        a = self.lane_commit("lane-a", {"textkit/slug.py": "a\n"})
        branch = git(self.root, "rev-parse", "--abbrev-ref", "HEAD")
        git(self.root, "checkout", "-q", "--orphan", "unrelated")
        git(self.root, "commit", "-qm", "unrelated", "--allow-empty")
        unrelated = git(self.root, "rev-parse", "HEAD")
        git(self.root, "checkout", "-q", "-f", branch)
        self.assertExit(self.notify([{"name": "lane-a", "commit_sha": a}, {"name": "lane-b", "commit_sha": a}]), 0)
        lanes = self.run_state()["lanes"]["lanes"]
        self.assertEqual((lanes["lane-a"]["status"], lanes["lane-b"]["reason"]), ("applied", "commit reported by another lane"))
        self.assertExit(self.launch(), 2)  # the applied lane made the tree dirty
        git(self.root, "checkout", "-q", "--", ".")
        self.assertExit(self.launch(), 0)
        self.assertExit(self.notify([{"name": "lane-a", "commit_sha": unrelated}, {"name": "lane-b", "commit_sha": "f" * 40}]), 0)
        lanes = self.run_state()["lanes"]["lanes"]
        self.assertEqual((lanes["lane-a"]["reason"], lanes["lane-b"]["reason"]),
                         ("commit does not descend from base_sha", "commit not found in the repository"))

    def test_main_tree_modified_during_run_applies_nothing_and_keeps_patches(self):
        self.assertExit(self.launch(), 0)
        a = self.lane_commit("lane-a", {"textkit/slug.py": "a\n"})
        self.write("textkit/counts.py", "written into the main tree through an absolute path\n")
        r = self.notify([{"name": "lane-a", "commit_sha": a}, {"name": "lane-b", "commit_sha": None}])
        self.assertExit(r, 0)
        self.assertIn("main tree modified during run", json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.read("textkit/slug.py"), "def slugify(text):\n    return text\n")
        run = self.run_state()
        self.assertEqual(run["lanes"]["status"], "main_tree_modified")
        self.assertIn("+a", self.read(run["lanes"]["lanes"]["lane-a"]["patch"]))
        self.assertEqual(len(self.worktrees()), 1)

    def test_head_moved_during_run_applies_nothing(self):
        self.assertExit(self.launch(), 0)
        a = self.lane_commit("lane-a", {"textkit/slug.py": "a\n"})
        git(self.root, "commit", "-qm", "moved", "--allow-empty")
        self.assertExit(self.notify([{"name": "lane-a", "commit_sha": a}]), 0)
        self.assertEqual(self.run_state()["lanes"]["status"], "main_tree_modified")
        self.assertEqual(self.read("textkit/slug.py"), "def slugify(text):\n    return text\n")

    def test_conflicting_lane_is_not_applied_and_its_patch_is_kept(self):
        self.assertExit(self.launch(), 0)
        self.write("textkit/out.log", "ignored file already in the main tree\n")
        rs.update(self.root, S1, lambda r: r["owners"]["lane-a"].append("textkit/out.log"))
        a = self.lane_commit("lane-a", {"textkit/out.log": "lane output\n"})
        self.assertExit(self.notify([{"name": "lane-a", "commit_sha": a}]), 0)
        entry = self.run_state()["lanes"]["lanes"]["lane-a"]
        self.assertEqual(entry["status"], "conflict")
        self.assertTrue(os.path.exists(os.path.join(self.root, entry["patch"])))
        self.assertEqual(len(self.worktrees()), 1)

    def test_failed_workflow_applies_nothing_and_still_cleans_up(self):
        self.assertExit(self.launch(), 0)
        a = self.lane_commit("lane-a", {"textkit/slug.py": "a\n"})
        r = self.notify([{"name": "lane-a", "commit_sha": a}], status="failed")
        self.assertIn("did not complete", json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.read("textkit/slug.py"), "def slugify(text):\n    return text\n")
        self.assertEqual(len(self.worktrees()), 1)

    def test_preexisting_worktrees_are_left_alone(self):
        keep = os.path.join(self.root, ".claude", "worktrees", "user-own")
        git(self.root, "worktree", "add", "-q", "--detach", keep, self.base)
        self.assertExit(self.launch(), 0)
        a = self.lane_commit("lane-a", {"textkit/slug.py": "a\n"})
        self.assertExit(self.notify([{"name": "lane-a", "commit_sha": a}]), 0)
        self.assertEqual(len(self.worktrees()), 2)
        self.assertTrue(os.path.isdir(keep))

    def test_applied_lanes_make_an_earlier_pass_stale(self):
        self.start_run(pattern="parallel-lanes")
        rs.update(self.root, S1, lambda r: r.update(verdict={"verdict": "PASS", "diff_sha": diff_hash(self.root),
                                                             "findings": [], "wf_run_id": "wf_x"}))
        self.assertExit(self.launch(), 0)
        a = self.lane_commit("lane-a", {"textkit/slug.py": "def slugify(text):\n    return text.lower()\n"})
        self.assertExit(self.notify([{"name": "lane-a", "commit_sha": a}]), 0)
        self.assertEqual(self.run_state()["status"], "active")  # the pattern run outlives the workflow
        r = self.run_hook("gate_task_completed.py", self.payload("taskcompleted_impl"))
        self.assertExit(r, 2)
        self.assertIn("Stale verdict", r.stderr)
