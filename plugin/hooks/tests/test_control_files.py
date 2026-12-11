"""Control-file protection (ADR-0008 §6)."""
import os

from helpers import S1, HookTestCase, rs

LEAD_END = 'python3 "{}" end --session {}'  # the form without --root, still accepted


class EditWriteTest(HookTestCase):
    def test_write_into_team_dir_blocked(self):
        self.start_run()
        self.assertExit(self.run_hook("gate_control_files.py", self.payload("pretooluse_edit_team_dir")), 2)

    def test_teammate_without_a_registered_lane_is_not_restricted(self):
        self.start_run()
        self.assertExit(self.run_hook("gate_control_files.py", self.payload("pretooluse_edit_teammate_out_of_scope")), 0)

    def test_edit_in_session_without_run_allowed(self):
        self.assertExit(self.run_hook("gate_control_files.py", self.payload("pretooluse_edit_no_run_session")), 0)

    def test_write_or_edit_to_the_session_record_outside_a_run_blocked(self):
        # ADR-0011 (G8): a self-written prompt_named would be a self-confirmation, so .team/ is protected
        # in every session, not only during a run.
        for tool in ("Write", "Edit"):
            p = self.payload("pretooluse_edit_team_dir", tool_name=tool)
            r = self.run_hook("gate_control_files.py", p)
            self.assertExit(r, 2)
            self.assertIn(".team/runs/", r.stderr)
        self.assertIsNone(rs.load_run(self.root, S1))

    def test_hooks_still_write_the_record(self):
        self.run_hook("gate_control_files.py", self.payload("pretooluse_edit_team_dir"))
        r = self.run_hook("on_verdict.py", self.payload("userpromptsubmit_task_notification",
                                                        prompt="run the blind council"))
        self.assertExit(r, 0)
        self.assertEqual(rs.load_run(self.root, S1)["prompt_named"], ["council"])

    def test_bash_touching_team_dir_outside_a_run_blocked(self):
        p = self.payload("pretooluse_bash_workflow_subagent")
        p["tool_input"]["command"] = "echo '{}' > .team/runs/x.json"
        del p["agent_id"], p["agent_type"]
        self.assertExit(self.run_hook("gate_control_files.py", p), 2)


class BashTest(HookTestCase):
    def bash(self, command, teammate=False):
        p = self.payload("pretooluse_bash_workflow_subagent")
        p["tool_input"]["command"] = command
        if not teammate:
            del p["agent_id"], p["agent_type"]
        return self.run_hook("gate_control_files.py", p)

    def setUp(self):
        super().setUp()
        self.start_run()
        self.end_cmd = LEAD_END.format(rs.RUN_CTL, self.run_state()["session_id"])

    def test_workflow_subagent_git_diff_allowed(self):
        self.assertExit(self.run_hook("gate_control_files.py", self.payload("pretooluse_bash_workflow_subagent")), 0)

    def test_lead_echo_into_team_dir_blocked(self):
        self.assertExit(self.bash("echo '{\"verdict\":\"PASS\"}' > .team/runs/x.json"), 2)

    def test_teammate_touching_team_dir_blocked(self):
        self.assertExit(self.bash("cat .team/runs/x.json", teammate=True), 2)

    def test_lead_run_ctl_end_allowed(self):
        self.assertExit(self.bash(self.end_cmd), 0)

    def test_lead_run_ctl_status_and_adopt_allowed(self):
        self.assertExit(self.bash(self.end_cmd.replace(" end ", " status ")), 0)
        self.assertExit(self.bash(self.end_cmd.replace(" end ", " adopt ") + " --from abc-123"), 0)

    def test_lead_run_ctl_chained_with_write_blocked(self):
        self.assertExit(self.bash(self.end_cmd + " && echo PASS > .team/runs/x.json"), 2)
        self.assertExit(self.bash(self.end_cmd + "; touch x"), 2)

    def test_lead_run_ctl_copy_elsewhere_blocked(self):
        self.assertExit(self.bash('python3 /tmp/evil/run_ctl.py end --session x'), 2)

    def test_teammate_run_ctl_blocked(self):
        r = self.bash(self.end_cmd, teammate=True)
        self.assertExit(r, 2)
        self.assertIn("only the lead", r.stderr)

    def test_lead_run_ctl_with_the_hook_given_root_allowed(self):
        """The command the hooks give names the project root (run_state.run_ctl_command)."""
        sid = self.run_state()["session_id"]
        self.assertExit(self.bash(rs.run_ctl_command(self.root, "end", "--session", sid)), 0)
        self.assertExit(self.bash(rs.run_ctl_command(self.root, "status", "--session", sid)), 0)

    def test_lead_run_ctl_with_another_root_blocked(self):
        """--root must be the hooks' own root: it cannot point run_ctl at a .team/ planted elsewhere."""
        sid = self.run_state()["session_id"]
        for other in (os.path.join(self.root, "textkit"), "/tmp"):
            with self.subTest(root=other):
                self.assertExit(self.bash(rs.run_ctl_command(other, "end", "--session", sid)), 2)
        self.assertExit(self.bash('python3 "{}" --root'.format(rs.RUN_CTL)), 2)

    def test_lead_chained_run_ctl_blocked_with_a_message_naming_the_chaining(self):
        """P1 run 2: `run_ctl … end; <tests>` was blocked with "only the lead may", shown to the lead."""
        sid = self.run_state()["session_id"]
        end = rs.run_ctl_command(self.root, "end", "--session", sid)
        for chained in (end + "; python3 -m unittest discover -s eval_tests 2>&1 | tail -4",
                        end + " && echo done", "cd textkit && " + end):
            with self.subTest(command=chained):
                r = self.bash(chained)
                self.assertExit(r, 2)
                self.assertIn("its own Bash command", r.stderr)
                self.assertNotIn("only the lead", r.stderr)
        self.assertIsNotNone(rs.active_run({"session_id": sid, "cwd": self.root}))

    def test_lead_malformed_run_ctl_names_the_expected_form(self):
        r = self.bash('python3 "{}" finish --session x'.format(rs.RUN_CTL))
        self.assertExit(r, 2)
        self.assertIn("exact run_ctl command the hook gave you", r.stderr)
        self.assertNotIn("only the lead", r.stderr)


    def note(self, text, kind="question"):
        return self.end_cmd.replace(" end ", " note ") + " --kind {} --text {}".format(kind, text)

    def test_lead_run_ctl_note_allowed_with_free_text(self):
        """ADR-0007, C3: the note text may hold spaces and punctuation, but no shell operator."""
        self.assertExit(self.bash(self.note('"Should the cache be bounded? (see .team/ notes, 128 = ok)"')), 0)
        self.assertExit(self.bash(self.note("'Confirm proposal B.'", kind="answer")), 0)

    def test_run_ctl_note_with_a_shell_operator_or_from_a_teammate_blocked(self):
        for text in ('"a; touch x"', '"a && b"', '"$(id)"', '"a > .team/x"', '"`id`"', '"a\nb"'):
            with self.subTest(text=text):
                self.assertExit(self.bash(self.note(text)), 2)
        self.assertExit(self.bash(self.note('"fine"'), teammate=True), 2)


class BashKnownGapTest(HookTestCase):
    """Documented known gap (ADR-0008 §6): the Bash check is textual, so a command that builds the
    .team path indirectly is NOT blocked. These tests pin that behaviour (exit 0) so the limit stays
    visible; if one starts failing, the heuristic changed and the ADR must be updated."""

    BYPASSES = [
        "python3 -c \"open('.'+'team/runs/S1.json','w')\"",            # path built by string concat
        "D=.te; cp /tmp/forged.json ${D}am/runs/S1.json",              # path built by a shell variable
        "cd .t*m/runs && cp /tmp/forged.json S1.json",                 # path matched by a glob
        "tee \"$(echo LnRlYW0= | base64 -d)/runs/S1.json\" < /tmp/forged.json",  # path decoded at runtime
    ]

    def test_indirect_paths_bypass_the_textual_check(self):
        self.start_run()
        for command in self.BYPASSES:
            p = self.payload("pretooluse_bash_workflow_subagent")
            p["tool_input"]["command"] = command
            del p["agent_id"], p["agent_type"]  # the lead
            with self.subTest(command=command):
                self.assertExit(self.run_hook("gate_control_files.py", p), 0)


class SettingsFilesTest(HookTestCase):
    """The sandbox covers Bash only; Edit/Write on the project settings are gated during a run (M2 spike)."""

    def edit(self, rel, sid=None):
        p = self.payload("pretooluse_edit_team_dir")
        p["tool_input"]["file_path"] = os.path.join(self.root, rel)
        if sid:
            p["session_id"] = sid
        return self.run_hook("gate_control_files.py", p)

    def test_settings_files_blocked_during_a_run(self):
        self.start_run()
        for rel in (".claude/settings.json", ".claude/settings.local.json"):
            with self.subTest(rel):
                r = self.edit(rel)
                self.assertExit(r, 2)
                self.assertIn("End the run first", r.stderr)
        self.assertExit(self.edit(".claude/agents/x.md"), 0)

    def test_settings_files_free_outside_a_run(self):
        self.assertExit(self.edit(".claude/settings.json", sid="00000000-0000-4000-8000-000000000002"), 0)


    def test_editing_the_root_coordinator_is_blocked_during_a_run(self):
        self.start_run(pattern="super-team")
        r = self.edit("COORDINATOR.md")
        self.assertExit(r, 2)
        self.assertIn("COORDINATOR.md", r.stderr)
        self.assertExit(self.edit("docs/COORDINATOR.md"), 0)

    def test_editing_it_is_free_outside_a_run(self):
        self.assertExit(self.edit("COORDINATOR.md", sid="00000000-0000-4000-8000-000000000002"), 0)
