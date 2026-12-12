"""Ending a run with team lanes (ADR-0002, amendment 2026-12-12): once every lane has been sent its shutdown
request, the lead's stop is refused once with the run_ctl end command; nothing changes outside such a run."""
from helpers import S1, HookTestCase, rs

LANES = {"lane-a": ["textkit/slug.py"], "lane-b": ["textkit/files.py"]}


class LanesEndTest(HookTestCase):
    def lanes_run(self, pattern="parallel-lanes", owners=LANES):
        run = self.start_run(pattern=pattern)
        rs.update(self.root, S1, lambda r: r.update(owners=dict(owners)))
        return run

    def send(self, to, kind="shutdown_request", session_id=S1):
        p = self.payload("pretooluse_edit_no_run_session", session_id=session_id, hook_event_name="PostToolUse",
                         tool_name="SendMessage", tool_input={"to": to, "message": {"type": kind, "reason": "done"}})
        return self.run_hook("on_send_message.py", p)

    def stop(self, session_id=S1, **extra):
        p = self.payload("pretooluse_edit_no_run_session", session_id=session_id, hook_event_name="Stop",
                         **dict({"stop_hook_active": False}, **extra))
        for key in ("tool_name", "tool_input", "tool_use_id"):
            p.pop(key, None)
        return self.run_hook("on_stop.py", p)

    def test_stop_is_refused_once_every_lane_was_sent_its_shutdown(self):
        self.lanes_run()
        self.assertExit(self.send("lane-a"), 0)
        self.assertExit(self.stop(), 0)  # lane-b still works: stopping to wait for it is fine
        self.assertExit(self.send("lane-b"), 0)
        self.assertEqual(self.run_state()["shutdown_sent"], ["lane-a", "lane-b"])
        r = self.stop()
        self.assertExit(r, 2)
        self.assertIn("run_ctl.py", r.stderr)
        self.assertIn(" end --session " + S1, r.stderr)
        self.assertIn("Do not wait for the shutdown confirmations", r.stderr)

    def test_it_never_loops_and_ends_with_the_run(self):
        self.lanes_run(pattern="super-team")
        for lane in LANES:
            self.send(lane)
        self.assertExit(self.stop(stop_hook_active=True), 0)
        rs.end(self.root, S1)
        self.assertExit(self.stop(), 0)

    def test_other_messages_patterns_and_sessions_do_nothing(self):
        self.lanes_run()
        self.send("lane-a", kind="message")
        self.send("someone-else")
        self.send("lane-b")
        self.assertEqual(self.run_state()["shutdown_sent"], ["lane-b"])
        self.assertExit(self.stop(), 0)
        self.assertExit(self.stop(agent_type="lane-a"), 0)  # a teammate's own stop is never refused

    def test_build_verify_and_no_run_are_untouched(self):
        self.assertExit(self.stop(), 0)
        self.start_run(pattern="build-verify")
        rs.update(self.root, S1, lambda r: r.update(owners=dict(LANES)))
        for lane in LANES:
            self.assertExit(self.send(lane), 0)
        self.assertNotIn("shutdown_sent", self.run_state())
        self.assertExit(self.stop(), 0)
