"""SessionStart fork/resume handling, SessionEnd and run_ctl (ADR-0008 §3, §3b)."""
import importlib.util
import json
import os
import subprocess
import sys

from helpers import HOOKS, S1, S2, S3, HookTestCase, rs


def load_session_start():
    spec = importlib.util.spec_from_file_location("on_session_start", os.path.join(HOOKS, "on_session_start.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ForkTest(HookTestCase):
    def setUp(self):
        super().setUp()
        self.projects = os.path.join(self.root, "..", "projects")
        os.makedirs(self.projects)

    def fork_payload(self):
        return self.payload("sessionstart_fork", transcript_path=os.path.join(self.projects, S3 + ".jsonl"))

    def touch_transcripts(self, *sids):
        for i, sid in enumerate(sids):
            path = os.path.join(self.projects, sid + ".jsonl")
            open(path, "w").close()
            os.utime(path, (1000 + i, 1000 + i))

    def test_parent_from_resume_argument_preferred(self):
        module = load_session_start()
        args = ["claude --session-id {} --fork-session --resume /p/{}.jsonl".format(S3, S1)]
        self.touch_transcripts(S2, S3)
        self.assertEqual(module.parent_candidates(self.fork_payload(), args)[:2], [S1, S2])

    def test_fork_suggests_adopt_for_parent_with_live_run(self):
        self.start_run()
        self.touch_transcripts(S1, S3)
        r = self.run_hook("on_session_start.py", self.fork_payload())
        self.assertExit(r, 0)
        self.assertIn("adopt --session {} --from {}".format(S3, S1), self.context(r))
        self.assertIsNone(self.run_state(S3))  # never re-links on its own

    def test_fork_falls_back_to_live_runs_with_same_cwd(self):
        self.start_run()
        self.touch_transcripts(S2, S3)  # most recent other transcript has no run
        r = self.run_hook("on_session_start.py", self.fork_payload())
        self.assertIn("--from {}".format(S1), self.context(r))

    def test_fork_without_parent_run_is_silent(self):
        self.touch_transcripts(S1, S3)
        r = self.run_hook("on_session_start.py", self.fork_payload())
        self.assertExit(r, 0)
        self.assertEqual(r.stdout.strip(), "")

    def test_startup_with_a_parent_run_gets_the_rule_not_the_adopt_hint(self):
        self.start_run()
        self.touch_transcripts(S1, S3)
        p = self.fork_payload()
        p["source"] = "startup"
        ctx = self.context(self.run_hook("on_session_start.py", p))
        self.assertEqual(ctx, load_session_start().RULE)
        self.assertNotIn("adopt", ctx)

    def test_resume_of_own_run_is_silent(self):
        self.start_run(sid=S3)
        p = self.fork_payload()
        p["source"] = "resume"
        self.assertEqual(self.run_hook("on_session_start.py", p).stdout.strip(), "")


class SessionRuleTest(HookTestCase):
    """G3 (ADR-0011): the routing rule is injected on startup, clear and compact, never on resume or fork."""

    def start_payload(self, source):
        p = self.payload("sessionstart_fork", session_id=S2,
                         transcript_path=os.path.join(self.root, "..", "no-projects", S2 + ".jsonl"))
        p["source"] = source
        return p

    def test_rule_is_short_and_names_the_skill(self):
        rule = load_session_start().RULE
        self.assertLessEqual(len(rule), 300)
        self.assertIn("multi-agent-patterns:multi-agent-patterns", rule)

    def test_startup_clear_and_compact_emit_the_rule(self):
        rule = load_session_start().RULE
        for source in ("startup", "clear", "compact"):
            with self.subTest(source=source):
                r = self.run_hook("on_session_start.py", self.start_payload(source))
                self.assertExit(r, 0)
                self.assertEqual(self.context(r), rule)

    def test_resume_and_fork_do_not_emit_the_rule(self):
        for source in ("resume", "fork"):
            with self.subTest(source=source):
                r = self.run_hook("on_session_start.py", self.start_payload(source))
                self.assertExit(r, 0)
                self.assertEqual(r.stdout.strip(), "")


class SessionEndAndRunCtlTest(HookTestCase):
    def run_ctl(self, *args):
        return subprocess.run([sys.executable, rs.RUN_CTL, "--root", self.root, *args], capture_output=True, text=True)

    def test_session_end_ends_run(self):
        self.start_run()
        p = self.payload("pretooluse_edit_no_run_session", session_id=S1, hook_event_name="SessionEnd", reason="other")
        self.assertExit(self.run_hook("on_session_end.py", p), 0)
        self.assertEqual(self.run_state()["status"], "ended")

    def test_run_ctl_end_and_status(self):
        self.start_run()
        self.assertEqual(self.run_ctl("end", "--session", S1).returncode, 0)
        out = self.run_ctl("status", "--session", S1)
        self.assertEqual(json.loads(out.stdout)["status"], "ended")

    def test_run_ctl_adopt(self):
        self.start_run()
        self.assertEqual(self.run_ctl("adopt", "--session", S3, "--from", S1).returncode, 0)
        self.assertEqual(self.run_state(S3)["run_id"], S1 + "-1")

    def test_run_ctl_has_no_verdict_command(self):
        help_text = self.run_ctl("--help").stdout
        self.assertNotIn("verdict", help_text.lower())
        self.assertNotEqual(self.run_ctl("verdict", "--session", S1).returncode, 0)
