"""Control-file protection (ADR-0008 §6)."""
from helpers import HookTestCase, rs

LEAD_END = 'python3 "{}" end --session {}'


class EditWriteTest(HookTestCase):
    def test_write_into_team_dir_blocked(self):
        self.start_run()
        self.assertExit(self.run_hook("gate_control_files.py", self.payload("pretooluse_edit_team_dir")), 2)

    def test_out_of_scope_teammate_edit_allowed_until_m2_ownership(self):
        self.start_run()
        self.assertExit(self.run_hook("gate_control_files.py", self.payload("pretooluse_edit_teammate_out_of_scope")), 0)

    def test_edit_in_session_without_run_allowed(self):
        self.assertExit(self.run_hook("gate_control_files.py", self.payload("pretooluse_edit_no_run_session")), 0)

    def test_write_into_team_dir_allowed_without_run(self):
        p = self.payload("pretooluse_edit_team_dir", session_id="00000000-0000-4000-8000-000000000002")
        self.assertExit(self.run_hook("gate_control_files.py", p), 0)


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
        self.assertExit(self.bash(self.end_cmd, teammate=True), 2)
