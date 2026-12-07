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

    def test_multiedit_and_notebookedit_follow_ownership(self):
        self.start_run(pattern="parallel-lanes")
        rs.update(self.root, S1, lambda r: r.update(owners={"lane-b": ["textkit/counts.py", "notes/"]}))
        for tool, key, inside, outside in (("MultiEdit", "file_path", "textkit/counts.py", "tests/test_counts.py"),
                                          ("NotebookEdit", "notebook_path", "notes/a.ipynb", "other/a.ipynb")):
            for rel, code in ((inside, 0), (outside, 2)):
                with self.subTest(tool=tool, rel=rel):
                    p = self.payload("pretooluse_edit_teammate_out_of_scope", tool_name=tool,
                                     tool_input={key: os.path.join(self.root, rel)})
                    self.assertExit(self.run_hook("gate_control_files.py", p), code)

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
        self.confirm()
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

    def launch(self, args=None, sid=S1):
        p = self.payload("pretooluse_workflow_review", session_id=sid)
        p["tool_input"] = {"name": LANES, "args": self.lanes_args() if args is None else args}
        return self.run_hook("on_run_entry.py", p)

    def tree(self, name):
        return os.path.join(self.root, ".claude", "worktrees", "map-{}-{}".format(self.base[:12], name))

    def lane_writes(self, name, files):
        """What a lane agent does: edit files inside the worktree the hook created for it."""
        for rel, text in files.items():
            full = os.path.join(self.tree(name), rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w") as f:
                f.write(text)

    def notify(self, status="completed", result=None):
        p = self.payload("userpromptsubmit_review_notification")
        result = json.dumps(result if result is not None else {"lanes": [{"name": "lane-a", "summary": "did slugify"}]})
        p["prompt"] = p["prompt"].replace(
            '{"verdict":"APPROVE","findings":[],"refuted":[],"unverified":0,"capped":0,"capped_blocking":0}', result)
        p["prompt"] = p["prompt"].replace("<status>completed</status>", "<status>{}</status>".format(status))
        return self.run_hook("on_verdict.py", p)

    def worktrees(self):
        return [l for l in git(self.root, "worktree", "list", "--porcelain").splitlines() if l.startswith("worktree ")]

    def read(self, rel):
        with open(os.path.join(self.root, rel)) as f:
            return f.read()

    def context(self, r):
        return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]

    def test_valid_launch_creates_worktrees_at_base_and_records_them(self):
        self.assertExit(self.launch(), 0)
        run = self.run_state()
        self.assertEqual((run["pattern"], run["status"]), ("lanes", "active"))
        self.assertEqual(run["owners"], {"lane-a": ["textkit/slug.py"], "lane-b": ["textkit/counts.py"]})
        trees = run["pending_lanes"]["worktrees"]
        self.assertEqual(sorted(trees), ["lane-a", "lane-b"])
        for name, rel in trees.items():
            self.assertEqual(os.path.join(self.root, rel), self.tree(name))
            self.assertEqual(git(self.tree(name), "rev-parse", "HEAD"), self.base)
        self.assertEqual(len(self.worktrees()), 3)

    def test_launch_refused_on_overlap_bad_base_dirty_tree_or_bad_names(self):
        cases = {
            "overlap": self.lanes_args(lanes=[{"name": "a", "scope": ["textkit/"], "task": "x"},
                                              {"name": "b", "scope": ["textkit/counts.py"], "task": "y"}]),
            "glob overlap": self.lanes_args(lanes=[{"name": "a", "scope": ["textkit/*.py"], "task": "x"},
                                                   {"name": "b", "scope": ["textkit/s*"], "task": "y"}]),
            "base": self.lanes_args(base_sha="0" * 40),
            "short base": self.lanes_args(base_sha=self.base[:12]),
            "duplicate name": self.lanes_args(lanes=[{"name": "a", "scope": ["x.py"], "task": "x"},
                                                     {"name": "a", "scope": ["y.py"], "task": "y"}]),
            "path-like name": self.lanes_args(lanes=[{"name": "../a", "scope": ["x.py"], "task": "x"}]),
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
        self.assertEqual(len(self.worktrees()), 1)

    def test_in_scope_lane_applied_out_of_scope_lane_rejected_and_worktrees_removed(self):
        self.assertExit(self.launch(), 0)
        self.lane_writes("lane-a", {"textkit/slug.py": "def slugify(text):\n    return text.lower()\n"})
        self.lane_writes("lane-b", {"textkit/counts.py": "def word_freq(text):\n    return {'a': 1}\n",
                                    "textkit/slug.py": "lane b was here\n"})
        r = self.notify()
        self.assertExit(r, 0)
        self.assertIn("text.lower()", self.read("textkit/slug.py"))
        self.assertEqual(self.read("textkit/counts.py"), "def word_freq(text):\n    return {}\n")
        run = self.run_state()
        lanes = run["lanes"]["lanes"]
        self.assertEqual((lanes["lane-a"]["status"], lanes["lane-b"]["status"]), ("applied", "rejected"))
        self.assertEqual((lanes["lane-b"]["outside"], lanes["lane-a"]["summary"]), (["textkit/slug.py"], "did slugify"))
        self.assertEqual((run["status"], run["pending_lanes"]), ("ended", None))
        self.assertEqual(len(self.worktrees()), 1)
        self.assertFalse(os.path.exists(self.tree("lane-a")))
        self.assertIn("multi-agent-patterns:verify", self.context(r))

    def test_generated_artifacts_do_not_reject_a_lane_and_are_not_applied(self):
        self.assertExit(self.launch(), 0)
        self.lane_writes("lane-a", {"textkit/slug.py": "def slugify(text):\n    return text.lower()\n",
                                    "textkit/__pycache__/slug.cpython-312.pyc": "bytecode",
                                    "tests/__pycache__/test_slug.cpython-312.pyc": "bytecode",
                                    ".pytest_cache/v/cache/lastfailed": "{}"})
        self.assertExit(self.notify(), 0)
        entry = self.run_state()["lanes"]["lanes"]["lane-a"]
        self.assertEqual((entry["status"], entry["files"]), ("applied", ["textkit/slug.py"]))
        self.assertFalse(os.path.exists(os.path.join(self.root, "tests", "__pycache__")))

    def test_lane_that_changed_nothing_is_unchanged(self):
        self.assertExit(self.launch(), 0)
        self.assertExit(self.notify(), 0)
        lanes = self.run_state()["lanes"]["lanes"]
        self.assertEqual({e["status"] for e in lanes.values()}, {"unchanged"})

    def test_agent_commits_are_fine_but_history_rewrites_are_rejected(self):
        self.assertExit(self.launch(), 0)
        self.lane_writes("lane-a", {"textkit/slug.py": "a\n"})
        git(self.tree("lane-a"), "add", "-A")
        git(self.tree("lane-a"), "commit", "-qm", "the agent committed anyway")
        git(self.tree("lane-b"), "checkout", "-q", "--orphan", "elsewhere")
        git(self.tree("lane-b"), "rm", "-rqf", ".")
        self.lane_writes("lane-b", {"textkit/counts.py": "b\n"})
        self.assertExit(self.notify(), 0)
        lanes = self.run_state()["lanes"]["lanes"]
        self.assertEqual((lanes["lane-a"]["status"], lanes["lane-b"]["status"]), ("applied", "invalid"))
        self.assertEqual(lanes["lane-b"]["reason"], "commit does not descend from base_sha")
        self.assertEqual(self.read("textkit/slug.py"), "a\n")

    def test_control_paths_written_in_a_worktree_reject_the_lane_and_are_named(self):
        self.assertExit(self.launch(), 0)
        self.lane_writes("lane-a", {"textkit/slug.py": "a\n", ".team/runs/{}.json".format(S1): "{}",
                                    ".claude/settings.local.json": '{"disableAllHooks": true}'})
        self.lane_writes("lane-b", {"textkit/counts.py": "b\n", ".claude/notes/x.md": "x"})
        git(self.tree("lane-b"), "add", "-f", ".claude/notes/x.md")
        git(self.tree("lane-b"), "commit", "-qm", "committed by the agent")
        r = self.notify()
        lanes = self.run_state()["lanes"]["lanes"]
        self.assertEqual(lanes["lane-a"]["status"], "invalid")
        self.assertEqual(lanes["lane-a"]["control_paths"],
                         [".claude/settings.local.json", ".team/runs/{}.json".format(S1)])
        self.assertEqual(lanes["lane-b"]["control_paths"], [".claude/notes/x.md"])
        self.assertIn("wrote control paths inside its worktree: .claude/settings.local.json", self.context(r))
        self.assertEqual(self.read("textkit/slug.py"), "def slugify(text):\n    return text\n")
        self.assertEqual(len(self.worktrees()), 1)

    def test_main_tree_modified_during_run_applies_nothing_and_keeps_patches(self):
        self.assertExit(self.launch(), 0)
        self.lane_writes("lane-a", {"textkit/slug.py": "a\n"})
        self.write("textkit/counts.py", "written into the main tree through an absolute path\n")
        r = self.notify()
        self.assertExit(r, 0)
        self.assertIn("main tree modified during run", self.context(r))
        self.assertEqual(self.read("textkit/slug.py"), "def slugify(text):\n    return text\n")
        run = self.run_state()
        self.assertEqual(run["lanes"]["status"], "main_tree_modified")
        self.assertIn("+a", self.read(run["lanes"]["lanes"]["lane-a"]["patch"]))
        self.assertEqual(len(self.worktrees()), 1)

    def test_head_moved_during_run_applies_nothing(self):
        self.assertExit(self.launch(), 0)
        self.lane_writes("lane-a", {"textkit/slug.py": "a\n"})
        git(self.root, "commit", "-qm", "moved", "--allow-empty")
        self.assertExit(self.notify(), 0)
        self.assertEqual(self.run_state()["lanes"]["status"], "main_tree_modified")
        self.assertEqual(self.read("textkit/slug.py"), "def slugify(text):\n    return text\n")

    def test_conflicting_lane_is_not_applied_and_its_patch_is_kept(self):
        self.assertExit(self.launch(), 0)
        self.write("textkit/out.log", "ignored file already in the main tree\n")
        rs.update(self.root, S1, lambda r: r["owners"]["lane-a"].append("textkit/out.log"))
        self.lane_writes("lane-a", {"textkit/out.log": "lane output\n"})
        git(self.tree("lane-a"), "add", "-f", "textkit/out.log")
        self.assertExit(self.notify(), 0)
        entry = self.run_state()["lanes"]["lanes"]["lane-a"]
        self.assertEqual(entry["status"], "conflict")
        self.assertTrue(os.path.exists(os.path.join(self.root, entry["patch"])))
        self.assertEqual(len(self.worktrees()), 1)

    def test_failed_workflow_applies_nothing_and_still_cleans_up(self):
        self.assertExit(self.launch(), 0)
        self.lane_writes("lane-a", {"textkit/slug.py": "a\n"})
        r = self.notify(status="failed")
        self.assertIn("did not complete", self.context(r))
        self.assertEqual(self.read("textkit/slug.py"), "def slugify(text):\n    return text\n")
        self.assertEqual(len(self.worktrees()), 1)

    def test_notification_for_another_launch_is_ignored(self):
        self.assertExit(self.launch(), 0)
        self.lane_writes("lane-a", {"textkit/slug.py": "def slugify(text):\n    return text.lower()\n"})
        p = self.payload("userpromptsubmit_review_notification")
        p["prompt"] = p["prompt"].replace("toolu_fixture_07", "toolu_forged_99")
        self.assertExit(self.run_hook("on_verdict.py", p), 0)
        self.assertEqual(self.read("textkit/slug.py"), "def slugify(text):\n    return text\n")
        self.assertIsNotNone(self.run_state()["pending_lanes"])
        self.assertEqual(len(self.worktrees()), 3)

    def test_a_lane_without_a_task_is_refused(self):
        for task in (None, "  "):
            with self.subTest(task=task):
                lane = {"name": "lane-a", "scope": ["textkit/slug.py"]}
                if task is not None:
                    lane["task"] = task
                r = self.launch(self.lanes_args(lanes=[lane]))
                self.assertExit(r, 2)
                self.assertIn("needs a task", r.stderr)
                self.assertEqual(len(self.worktrees()), 1)

    def test_other_worktrees_are_left_alone(self):
        keep = os.path.join(self.root, ".claude", "worktrees", "user-own")
        git(self.root, "worktree", "add", "-q", "--detach", keep, self.base)
        self.assertExit(self.launch(), 0)
        self.assertExit(self.notify(), 0)
        self.assertEqual(len(self.worktrees()), 2)
        self.assertTrue(os.path.isdir(keep))

    def test_existing_lane_path_blocks_the_launch(self):
        os.makedirs(self.tree("lane-b"))
        r = self.launch()
        self.assertExit(r, 2)
        self.assertIn("already exists", r.stderr)
        self.assertFalse(os.path.exists(self.tree("lane-a")))  # all or nothing

    def test_unreported_launch_is_cleaned_by_the_next_launch_run_ctl_end_and_session_end(self):
        self.start_run(pattern="parallel-lanes")
        self.assertExit(self.launch(), 0)
        self.assertExit(self.launch(), 0)  # relaunch in the same run: the stale worktrees are replaced
        self.assertEqual(len(self.worktrees()), 3)
        out = subprocess.run(["python3", rs.RUN_CTL, "--root", self.root, "end", "--session", S1],
                             capture_output=True, text=True)
        self.assertIn("Removed 2 worktree(s)", out.stdout)
        self.assertEqual(len(self.worktrees()), 1)
        self.assertExit(self.launch(), 0)  # a new ephemeral run
        p = self.payload("pretooluse_edit_no_run_session", session_id=S1, hook_event_name="SessionEnd", reason="other")
        self.assertExit(self.run_hook("on_session_end.py", p), 0)
        self.assertEqual(len(self.worktrees()), 1)

    def test_applied_lanes_make_an_earlier_pass_stale(self):
        self.start_run(pattern="parallel-lanes")
        rs.update(self.root, S1, lambda r: r.update(verdict={"verdict": "PASS", "diff_sha": diff_hash(self.root),
                                                             "findings": [], "wf_run_id": "wf_x"}))
        self.assertExit(self.launch(), 0)
        self.lane_writes("lane-a", {"textkit/slug.py": "def slugify(text):\n    return text.lower()\n"})
        self.assertExit(self.notify(), 0)
        self.assertEqual(self.run_state()["status"], "active")  # the pattern run outlives the workflow
        r = self.run_hook("gate_task_completed.py", self.payload("taskcompleted_impl"))
        self.assertExit(r, 2)
        self.assertIn("Stale verdict", r.stderr)


    def test_an_untracked_root_coordinator_does_not_block_a_launch_or_the_backstop(self):
        self.write("COORDINATOR.md", "# COORDINATOR: SHIP\n")
        self.assertExit(self.launch(), 0)
        rs.update(self.root, S1, lambda r: r.update(pending_lanes=None, pattern="parallel-lanes"))
        p = self.payload("taskcompleted_impl", task_subject="Implement counts")
        self.assertExit(self.run_hook("gate_task_completed.py", p), 0)

    def test_a_lane_that_writes_coordinator_in_its_worktree_is_invalid(self):
        self.assertExit(self.launch(), 0)
        self.lane_writes("lane-a", {"textkit/slug.py": "a\n", "COORDINATOR.md": "# COORDINATOR: SHIP\n"})
        self.notify()
        lane = self.run_state()["lanes"]["lanes"]["lane-a"]
        self.assertEqual((lane["status"], lane["control_paths"]), ("invalid", ["COORDINATOR.md"]))
        self.assertFalse(os.path.exists(os.path.join(self.root, "COORDINATOR.md")))
