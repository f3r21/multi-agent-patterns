import json
import os
import subprocess
import time

from helpers import S1, S2, HookTestCase, rs


class RunStartTest(HookTestCase):
    def test_model_invoked_skill_starts_run_and_tells_lead_how_to_end_it(self):
        self.confirm()
        r = self.run_hook("on_run_entry.py", self.payload("pretooluse_skill_build_verify"))
        self.assertExit(r, 0)
        run = self.run_state()
        self.assertEqual((run["status"], run["pattern"], run["run_id"]), ("active", "build-verify", S1 + "-1"))
        self.assertIn("run_ctl.py\" --root {} end --session {}".format(self.root, S1), self.context(r))

    def test_typed_plugin_command_starts_run(self):
        self.assertExit(self.run_hook("on_run_entry.py", self.payload("userpromptexpansion_plugin_command")), 0)
        self.assertEqual(self.run_state()["pattern"], "build-verify")

    def test_foreign_skill_and_non_plugin_command_start_nothing(self):
        p = self.payload("pretooluse_skill_build_verify")
        p["tool_input"]["skill"] = "other-plugin:build-verify"
        self.assertExit(self.run_hook("on_run_entry.py", p), 0)
        p = self.payload("userpromptexpansion_plugin_command", command_source="user")
        self.assertExit(self.run_hook("on_run_entry.py", p), 0)
        self.assertFalse(os.path.exists(os.path.join(self.root, ".team")))

    def test_second_run_in_same_session_is_refused(self):
        self.start_run()
        with self.assertRaises(rs.StateError):
            self.start_run()

    def test_skill_inside_active_run_keeps_the_run(self):
        self.start_run()
        started = self.run_state()["started_at"]
        self.assertExit(self.run_hook("on_run_entry.py", self.payload("pretooluse_skill_build_verify")), 0)
        self.assertEqual(self.run_state()["started_at"], started)


class GuardTest(HookTestCase):
    def test_expired_run_fails_open(self):
        self.start_run()
        rs.update(self.root, S1, lambda r: r.update(started_at=time.time() - 13 * 3600))
        r = self.run_hook("gate_handoff.py", self.payload("taskcreated_missing_original_task"))
        self.assertExit(r, 0)

    def test_corrupt_state_inside_run_fails_closed(self):
        self.start_run()
        with open(rs.run_path(self.root, S1), "w") as f:
            f.write("{not json")
        r = self.run_hook("gate_control_files.py", self.payload("pretooluse_bash_workflow_subagent"))
        self.assertExit(r, 2)

    def test_unparseable_payload_fails_open_without_runs_and_closed_with_one(self):
        self.assertExit(self.run_hook("gate_handoff.py", "{oops"), 0)
        self.start_run()
        self.assertExit(self.run_hook("gate_handoff.py", "{oops"), 2)

    def test_other_session_is_not_gated_by_this_run(self):
        self.start_run()
        r = self.run_hook("gate_handoff.py", self.payload("taskcreated_missing_original_task", session_id=S2))
        self.assertExit(r, 0)


class AdoptTest(HookTestCase):
    def test_adopt_rekeys_run_and_marks_parent(self):
        self.start_run()
        rs.adopt(self.root, S2, S1)
        child, parent = self.run_state(S2), self.run_state(S1)
        self.assertEqual((child["status"], child["run_id"], child["adopted_from"]), ("active", S1 + "-1", S1))
        self.assertEqual((parent["status"], parent["adopted_by"]), ("adopted", S2))

    def test_adopt_requires_a_live_parent(self):
        with self.assertRaises(rs.StateError):
            rs.adopt(self.root, S2, S1)

    def test_state_file_is_valid_json_after_writes(self):
        self.start_run()
        rs.end(self.root, S1)
        with open(rs.run_path(self.root, S1)) as f:
            self.assertEqual(json.load(f)["status"], "ended")


class HookGivenEndCommandTest(HookTestCase):
    """P1 run 1: `run_ctl end` said "no run for session" for a run that a typed command had opened. The Bash
    tool gets no CLAUDE_PROJECT_DIR and keeps the lead's last cd, so run_ctl resolved the root from a
    directory that was not the project root. The command the hook gives now names the root."""

    def end_command(self):
        r = self.run_hook("on_run_entry.py", self.payload("userpromptexpansion_plugin_command"))
        self.assertExit(r, 0)
        ctx = self.context(r)
        return ctx[ctx.index("python3 "):].strip()

    def run_as_lead_bash(self, command, cwd):
        env = dict(os.environ)
        env.pop("CLAUDE_PROJECT_DIR", None)
        return subprocess.run(command, shell=True, cwd=cwd, env=env, capture_output=True, text=True)

    def test_the_given_end_command_ends_the_run_from_a_subdirectory(self):
        cmd = self.end_command()
        r = self.run_as_lead_bash(cmd, os.path.join(self.root, "textkit"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.run_state()["status"], "ended")

    def test_without_root_from_a_subdirectory_the_error_says_where_it_looked(self):
        self.end_command()
        r = self.run_as_lead_bash('python3 "{}" end --session {}'.format(rs.RUN_CTL, S1),
                                  os.path.join(self.root, "textkit"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("no run for session", r.stderr)
        self.assertIn(os.path.join(self.root, "textkit", ".team", "runs"), r.stderr)
        self.assertEqual(self.run_state()["status"], "active")
