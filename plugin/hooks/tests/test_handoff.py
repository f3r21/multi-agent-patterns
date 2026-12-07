"""Pattern 6 gate (ADR-0006): TaskCreated and PreToolUse(Agent)."""
from helpers import S2, HookTestCase

BOTH = "<original_task>Do X.</original_task>\n<decisions>\n- none\n</decisions>\nDo X."


class TaskCreatedTest(HookTestCase):
    def test_missing_blocks_rejected_inside_run(self):
        self.start_run()
        r = self.run_hook("gate_handoff.py", self.payload("taskcreated_missing_original_task"))
        self.assertExit(r, 2)
        self.assertIn("<original_task>", r.stderr)

    def test_missing_blocks_allowed_without_run(self):
        r = self.run_hook("gate_handoff.py", self.payload("taskcreated_missing_original_task", session_id=S2))
        self.assertExit(r, 0)

    def test_original_task_without_decisions_rejected(self):
        self.start_run()
        p = self.payload("taskcreated_missing_original_task", task_description="<original_task>Do X.</original_task>")
        r = self.run_hook("gate_handoff.py", p)
        self.assertExit(r, 2)
        self.assertIn("<decisions>", r.stderr)

    def test_both_blocks_accepted(self):
        self.start_run()
        p = self.payload("taskcreated_missing_original_task", task_description=BOTH)
        self.assertExit(self.run_hook("gate_handoff.py", p), 0)

    def test_decisions_without_original_task_rejected(self):
        self.start_run()
        p = self.payload("taskcreated_missing_original_task", task_description="<decisions>\n- none\n</decisions>")
        r = self.run_hook("gate_handoff.py", p)
        self.assertExit(r, 2)
        self.assertIn("<original_task>", r.stderr)

    def test_ephemeral_verify_run_does_not_gate_tasks(self):
        self.start_run(pattern="verify")
        self.assertExit(self.run_hook("gate_handoff.py", self.payload("taskcreated_missing_original_task")), 0)


class AgentSpawnTest(HookTestCase):
    def test_teammate_spawn_with_blocks_accepted(self):
        self.start_run()
        self.assertExit(self.run_hook("gate_handoff.py", self.payload("pretooluse_agent_lead_spawn_lane")), 0)

    def test_named_teammate_spawn_without_blocks_rejected(self):
        self.start_run()
        p = self.payload("pretooluse_agent_lead_spawn_lane")
        p["tool_input"]["prompt"] = "Implement slugify."
        self.assertExit(self.run_hook("gate_handoff.py", p), 2)

    def test_plugin_agent_without_blocks_rejected(self):
        self.start_run()
        p = self.payload("pretooluse_agent_lead_spawn_lane")
        p["tool_input"] = {"description": "Verify", "prompt": "Check the diff.",
                           "subagent_type": "multi-agent-patterns:verifier"}
        self.assertExit(self.run_hook("gate_handoff.py", p), 2)

    def test_utility_subagent_without_blocks_exempt(self):
        self.start_run()
        p = self.payload("pretooluse_agent_lead_spawn_lane")
        p["tool_input"] = {"description": "Find callers", "prompt": "Find callers of slugify.",
                           "subagent_type": "Explore"}
        self.assertExit(self.run_hook("gate_handoff.py", p), 0)

    def test_plugin_agent_with_both_blocks_accepted(self):
        self.start_run()
        p = self.payload("pretooluse_agent_lead_spawn_lane")
        p["tool_input"] = {"description": "Verify", "prompt": BOTH, "subagent_type": "multi-agent-patterns:verifier"}
        self.assertExit(self.run_hook("gate_handoff.py", p), 0)

    def test_decisions_without_original_task_rejected(self):
        self.start_run()
        p = self.payload("pretooluse_agent_lead_spawn_lane")
        p["tool_input"]["prompt"] = "<decisions>\n- none\n</decisions>\nImplement slugify."
        r = self.run_hook("gate_handoff.py", p)
        self.assertExit(r, 2)
        self.assertIn("lacks <original_task>.", r.stderr)

    def test_spawn_inside_an_ephemeral_run_is_not_gated(self):
        """The six workflow runs are ephemeral: their workflows put the blocks in every prompt in code."""
        self.start_run(pattern="review")
        p = self.payload("pretooluse_agent_lead_spawn_lane")
        p["tool_input"]["prompt"] = "Implement slugify."
        self.assertExit(self.run_hook("gate_handoff.py", p), 0)
