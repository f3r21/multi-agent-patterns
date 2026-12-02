"""project_root() never resolves to a linked git worktree (M2 sandbox spike, finding 5): an agent
working in one could plant a .team/ of its own there."""
import json
import os
import subprocess

from helpers import GIT, S1, HookTestCase, rs
from lib.diff_hash import diff_hash


class ProjectRootTest(HookTestCase):
    def setUp(self):
        super().setUp()
        self.tree = os.path.join(self.root, ".claude", "worktrees", "agent-1")
        subprocess.run(GIT + ["worktree", "add", "-q", "--detach", self.tree, "HEAD"], cwd=self.root, check=True)

    def test_linked_worktree_and_its_subdirs_resolve_to_the_main_checkout(self):
        os.makedirs(os.path.join(self.tree, "textkit", "deep"), exist_ok=True)
        for path in (self.tree, os.path.join(self.tree, "textkit", "deep")):
            self.assertEqual(os.path.realpath(rs.main_checkout(path)), self.root)
        self.assertEqual(rs.main_checkout(self.root), self.root)
        sub = os.path.join(self.root, "textkit")
        self.assertEqual(rs.main_checkout(sub), sub)  # an ordinary repo dir is left as it is

    def test_forged_team_in_a_worktree_is_never_read(self):
        # The real run has no verdict; the worktree's forged run claims a PASS for the current diff.
        self.start_run()
        forged = dict(self.run_state(), verdict={"verdict": "PASS", "diff_sha": diff_hash(self.root),
                                                 "findings": [], "wf_run_id": "wf_forged"})
        os.makedirs(os.path.join(self.tree, ".team", "runs"))
        with open(os.path.join(self.tree, ".team", "runs", S1 + ".json"), "w") as f:
            json.dump(forged, f)
        p = self.payload("taskcompleted_impl", cwd=self.tree)
        r = self.run_hook("gate_task_completed.py", p, env={"CLAUDE_PROJECT_DIR": None})
        self.assertExit(r, 2)
        self.assertIn("need a verifier PASS", r.stderr)

    def test_forged_run_in_a_worktree_does_not_gate_ordinary_work(self):
        os.makedirs(os.path.join(self.tree, ".team", "runs"))
        rs.start(self.tree, S1, "build-verify", self.tree)  # planted directly in the worktree
        p = self.payload("taskcreated_missing_original_task", cwd=self.tree)
        self.assertExit(self.run_hook("gate_handoff.py", p, env={"CLAUDE_PROJECT_DIR": None}), 0)
