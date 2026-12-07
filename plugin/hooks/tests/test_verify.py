"""Pattern 1 (ADR-0001): pending capture, verdict persistence and the completion gate."""
import json
import os

from helpers import S1, S2, HookTestCase, rs
from lib.diff_hash import diff_hash


class VerifyFlowTest(HookTestCase):
    def setUp(self):
        super().setUp()
        self.confirm()

    def launch(self):
        self.assertExit(self.run_hook("on_run_entry.py", self.payload("pretooluse_workflow_verify")), 0)
        self.assertExit(self.run_hook("on_workflow_launched.py", self.payload("posttooluse_workflow_launched")), 0)

    def notify(self, **changes):
        p = self.payload("userpromptsubmit_task_notification")
        for old, new in changes.items():
            p["prompt"] = p["prompt"].replace(old, new)
        return self.run_hook("on_verdict.py", p)

    def test_pending_verify_captured_with_hash_and_launch_ids(self):
        self.start_run()
        self.write("textkit/slug.py", "def slugify(text):\n    return text.lower()\n")
        self.launch()
        pending = self.run_state()["pending_verify"]
        self.assertEqual(pending["tool_use_id"], "toolu_fixture_06")
        self.assertEqual(pending["diff_sha"], diff_hash(self.root))
        self.assertEqual((pending["task_id"], pending["wf_run_id"]), ("wfixture01", "wf_fixture-0001"))

    def test_launch_ids_go_only_to_the_matching_pending_verify(self):
        self.start_run()
        self.assertExit(self.run_hook("on_run_entry.py", self.payload("pretooluse_workflow_verify")), 0)
        other = self.payload("posttooluse_workflow_launched", tool_use_id="toolu_other_01")
        self.assertExit(self.run_hook("on_workflow_launched.py", other), 0)
        pending = self.run_state()["pending_verify"]
        self.assertEqual(pending["tool_use_id"], "toolu_fixture_06")
        self.assertNotIn("task_id", pending)
        self.assertExit(self.run_hook("on_workflow_launched.py", self.payload("posttooluse_workflow_launched")), 0)
        self.assertTrue(self.run_state()["pending_verify"]["transcript_dir"])

    def test_escaped_notification_result_is_unescaped(self):
        self.start_run()
        self.launch()
        escaped = ('{"verdict":"FAIL","findings":[{"file":"textkit/slug.py","line":2,"severity":"major",'
                   '"issue":"returns &lt;b&gt; as is"}]}')
        self.notify(**{'{"verdict":"PASS","findings":[]}': escaped})
        self.assertEqual(self.run_state()["verdict"]["findings"][0]["issue"], "returns <b> as is")

    def test_pass_persisted_by_hook(self):
        self.start_run()
        self.launch()
        r = self.notify()
        self.assertExit(r, 0)
        run = self.run_state()
        self.assertEqual((run["verdict"]["verdict"], run["verdict"]["diff_sha"]), ("PASS", diff_hash(self.root)))
        self.assertIsNone(run["pending_verify"])
        self.assertEqual(run["iterations"], 1)
        self.assertIn("PASS recorded", self.context(r))

    def test_notification_for_other_tool_use_ignored(self):
        self.start_run()
        self.launch()
        self.assertExit(self.notify(toolu_fixture_06="toolu_forged_99"), 0)
        run = self.run_state()
        self.assertIsNone(run["verdict"])
        self.assertIsNotNone(run["pending_verify"])

    def test_notification_with_other_task_id_ignored(self):
        self.start_run()
        self.launch()
        self.notify(**{"<task-id>wfixture01": "<task-id>wforged"})
        self.assertIsNone(self.run_state()["verdict"])

    def test_failed_status_records_nothing(self):
        self.start_run()
        self.launch()
        r = self.notify(**{"<status>completed": "<status>failed"})
        self.assertIsNone(self.run_state()["verdict"])
        self.assertIn("did not complete", self.context(r))

    def test_result_outside_schema_rejected(self):
        self.start_run()
        self.launch()
        r = self.notify(**{'{"verdict":"PASS","findings":[]}': '{"verdict":"LGTM"}'})
        self.assertIsNone(self.run_state()["verdict"])
        self.assertIn("schema", self.context(r))

    def test_pass_with_blocking_finding_becomes_fail(self):
        self.start_run()
        for severity in ("blocker", "major"):
            with self.subTest(severity=severity):
                self.launch()
                result = json.dumps({"verdict": "PASS", "findings": [
                    {"file": "textkit/slug.py", "line": 2, "severity": severity, "issue": "wrong"}]})
                r = self.notify(**{'{"verdict":"PASS","findings":[]}': result})
                verdict = self.run_state()["verdict"]
                self.assertEqual((verdict["verdict"], verdict["coerced"]), ("FAIL", True))
                self.assertIn("makes it FAIL", self.context(r))

    def test_pass_with_only_nits_stays_pass(self):
        self.start_run()
        self.launch()
        result = json.dumps({"verdict": "PASS", "findings": [
            {"file": "textkit/slug.py", "line": None, "severity": "nit", "issue": "naming"}]})
        self.notify(**{'{"verdict":"PASS","findings":[]}': result})
        verdict = self.run_state()["verdict"]
        self.assertEqual(verdict["verdict"], "PASS")
        self.assertNotIn("coerced", verdict)

    def test_coerced_pass_cannot_complete_impl_task(self):
        self.start_run()
        self.launch()
        result = json.dumps({"verdict": "PASS", "findings": [
            {"file": "textkit/slug.py", "line": 2, "severity": "blocker", "issue": "wrong"}]})
        self.notify(**{'{"verdict":"PASS","findings":[]}': result})
        p = self.payload("taskcompleted_impl", transcript_path=os.path.join(self.projects_dir(), S1 + ".jsonl"))
        self.assertExit(self.run_hook("gate_task_completed.py", p), 2)

    def test_code_changed_during_verification_discards_verdict(self):
        self.start_run()
        self.launch()
        self.write("textkit/slug.py", "def slugify(text):\n    return 'changed'\n")
        r = self.notify()
        self.assertIsNone(self.run_state()["verdict"])
        self.assertIn("changed during verification", self.context(r))

    def test_max_rounds_escalates_to_human(self):
        self.start_run()
        fail = '{"verdict":"FAIL","findings":[{"file":"textkit/slug.py","line":2,"severity":"major","issue":"no-op"}]}'
        for _ in range(rs.config()["max_rounds"]):
            self.launch()
            r = self.notify(**{'{"verdict":"PASS","findings":[]}': fail})
        self.assertEqual(self.run_state()["iterations"], rs.config()["max_rounds"])
        self.assertIn("escalate to the human", self.context(r))

    def test_verify_outside_run_opens_and_closes_ephemeral_run(self):
        self.launch()
        self.assertEqual(self.run_state()["pattern"], "verify")
        self.notify()
        run = self.run_state()
        self.assertEqual((run["status"], run["verdict"]["verdict"]), ("ended", "PASS"))

    def test_typed_verify_command_does_not_open_run(self):
        p = self.payload("userpromptexpansion_plugin_command", command_name="multi-agent-patterns:verify")
        self.assertExit(self.run_hook("on_run_entry.py", p), 0)
        self.assertIsNone(self.run_state())

    def test_launch_notify_journal_complete(self):
        self.start_run()
        self.write("textkit/slug.py", "def slugify(text):\n    return text.lower()\n")
        self.launch()
        self.notify()
        self.write_journal("wf_fixture-0001")
        p = self.payload("taskcompleted_impl", transcript_path=os.path.join(self.projects_dir(), S1 + ".jsonl"))
        self.assertExit(self.run_hook("gate_task_completed.py", p), 0)
        self.write("textkit/slug.py", "def slugify(text):\n    return 'edited after PASS'\n")
        self.assertIn("Stale verdict", self.run_hook("gate_task_completed.py", p).stderr)


class TaskCompletedTest(HookTestCase):
    def complete(self, **overrides):
        overrides.setdefault("transcript_path", os.path.join(self.projects_dir(), S1 + ".jsonl"))
        return self.run_hook("gate_task_completed.py", self.payload("taskcompleted_impl", **overrides))

    def set_verdict(self, verdict, sha, wf_run_id="wf_pass"):
        rs.update(self.root, S1, lambda r: r.update(verdict={
            "verdict": verdict, "findings": [], "diff_sha": sha, "wf_run_id": wf_run_id}))

    def test_impl_without_verdict_blocked(self):
        self.start_run()
        r = self.complete()
        self.assertExit(r, 2)
        self.assertIn("PASS", r.stderr)

    def test_impl_with_fail_blocked(self):
        self.start_run()
        self.set_verdict("FAIL", diff_hash(self.root))
        self.assertExit(self.complete(), 2)

    def test_stale_pass_blocked(self):
        self.start_run()
        self.set_verdict("PASS", diff_hash(self.root))
        self.write_journal("wf_pass")
        self.write("textkit/slug.py", "def slugify(text):\n    return 'later edit'\n")
        r = self.complete()
        self.assertExit(r, 2)
        self.assertIn("Stale verdict", r.stderr)

    def test_untracked_file_also_invalidates_pass(self):
        self.start_run()
        self.set_verdict("PASS", diff_hash(self.root))
        self.write_journal("wf_pass")
        self.write("textkit/new.py", "x = 1\n")
        self.assertExit(self.complete(), 2)

    def test_current_pass_confirmed_by_journal_allows_completion(self):
        self.start_run()
        self.write("textkit/slug.py", "def slugify(text):\n    return text.lower()\n")
        self.set_verdict("PASS", diff_hash(self.root))
        self.write_journal("wf_pass")
        self.assertExit(self.complete(), 0)

    def test_forged_pass_without_journal_blocked(self):
        # A PASS planted in .team/ through Bash (ADR-0008 §6 known gap) has no verifier run behind it.
        self.start_run()
        self.set_verdict("PASS", diff_hash(self.root))
        r = self.complete()
        self.assertExit(r, 2)
        self.assertIn("journal", r.stderr)

    def test_journal_result_from_another_session_blocked(self):
        self.start_run()
        self.set_verdict("PASS", diff_hash(self.root))
        self.write_journal("wf_pass")
        path = os.path.join(self.projects_dir(), S1, "subagents", "workflows", "wf_pass", "journal.jsonl")
        with open(path) as f:
            text = f.read().replace(S1, S2)
        with open(path, "w") as f:
            f.write(text)
        r = self.complete()
        self.assertExit(r, 2)
        self.assertIn("does not match", r.stderr)

    def test_forged_pass_over_latest_fail_blocked(self):
        self.start_run()
        self.set_verdict("PASS", diff_hash(self.root), wf_run_id="wf_fail")
        self.write_journal("wf_fail", verdict="FAIL",
                           findings=[{"file": "textkit/slug.py", "line": 2, "severity": "major", "issue": "no-op"}])
        self.assertExit(self.complete(), 2)

    def test_pass_from_older_run_when_a_newer_verifier_ran_blocked(self):
        self.start_run()
        self.set_verdict("PASS", diff_hash(self.root), wf_run_id="wf_old")
        self.write_journal("wf_old", mtime=1000)
        self.write_journal("wf_new", verdict="FAIL", mtime=2000)
        r = self.complete()
        self.assertExit(r, 2)
        self.assertIn("latest verifier run", r.stderr)

    def test_long_issue_clipped_by_workflow_still_matches_journal(self):
        full = [{"file": "textkit/slug.py", "line": 2, "severity": "nit", "issue": "n" * 1000}]
        self.start_run()
        rs.update(self.root, S1, lambda r: r.update(verdict={
            "verdict": "PASS", "findings": [dict(full[0], issue="n" * 399 + "\u2026")],
            "diff_sha": diff_hash(self.root), "wf_run_id": "wf_pass"}))
        self.write_journal("wf_pass", findings=full)
        self.assertExit(self.complete(), 0)

    def test_non_verifier_journal_entries_ignored(self):
        self.start_run()
        self.set_verdict("PASS", diff_hash(self.root))
        self.write_journal("wf_pass", label="something-else")
        self.assertExit(self.complete(), 2)

    def test_non_impl_task_not_gated(self):
        self.start_run()
        self.assertExit(self.complete(task_subject="[DOCS] Update README"), 0)

    def test_no_run_not_gated(self):
        self.assertExit(self.complete(), 0)

    def test_team_dir_changes_do_not_change_hash(self):
        before = diff_hash(self.root)
        self.start_run()
        self.assertEqual(diff_hash(self.root), before)


class EscalationTest(HookTestCase):
    """ADR-0001: a FAIL at max_rounds in a pattern run blocks new verifications in the session until the
    user's next prompt. Ending the run does not clear it (run_ctl end is the lead's own exit)."""
    def setUp(self):
        super().setUp()
        self.confirm()

    launch = VerifyFlowTest.launch
    notify = VerifyFlowTest.notify
    FAIL = '{"verdict":"FAIL","findings":[{"file":"textkit/slug.py","line":2,"severity":"major","issue":"no-op"}]}'

    def fail_rounds(self, n):
        for _ in range(n):
            self.launch()
            r = self.notify(**{'{"verdict":"PASS","findings":[]}': self.FAIL})
        return r

    def user_prompt(self, sid=S1):
        p = self.payload("userpromptsubmit_task_notification", prompt="ok, try a different approach", session_id=sid)
        return self.run_hook("on_verdict.py", p)

    def verify_launch(self, sid=S1):
        return self.run_hook("on_run_entry.py", self.payload("pretooluse_workflow_verify", session_id=sid))

    def build_verify_launch(self, sid=S1):
        return self.run_hook("on_run_entry.py", self.payload("pretooluse_skill_build_verify", session_id=sid))

    def test_fail_at_max_rounds_blocks_verify_and_build_verify_after_the_run_ends(self):
        self.start_run()
        r = self.fail_rounds(rs.config()["max_rounds"])
        self.assertIn("blocked in this session", self.context(r))
        self.assertIsNotNone(rs.escalation(self.root, S1))
        rs.end(self.root, S1)  # the lead's run_ctl end does not clear it
        for launch in (self.verify_launch, self.build_verify_launch):
            with self.subTest(launch=launch.__name__):
                res = launch()
                self.assertExit(res, 2)
                self.assertIn("ask the user", res.stderr)
                self.assertIn("round {}".format(rs.config()["max_rounds"]), res.stderr)
                self.assertIn("no-op", res.stderr)

    def test_below_the_cap_or_a_pass_sets_no_flag(self):
        self.start_run()
        self.fail_rounds(rs.config()["max_rounds"] - 1)
        self.assertIsNone(rs.escalation(self.root, S1))
        self.launch()
        self.notify()
        self.assertEqual(self.run_state()["verdict"]["verdict"], "PASS")
        self.assertIsNone(rs.escalation(self.root, S1))
        self.assertExit(self.verify_launch(), 0)

    def test_an_ephemeral_verify_run_sets_no_flag(self):
        for _ in range(rs.config()["max_rounds"]):
            self.confirm()
            self.launch()
            self.notify(**{'{"verdict":"PASS","findings":[]}': self.FAIL})
        self.assertIsNone(rs.escalation(self.root, S1))

    def test_a_task_notification_does_not_clear_the_flag(self):
        self.start_run()
        self.fail_rounds(rs.config()["max_rounds"])
        self.notify(toolu_fixture_06="toolu_other_01")
        self.assertIsNotNone(rs.escalation(self.root, S1))
        self.assertExit(self.verify_launch(), 2)

    def test_the_users_next_prompt_clears_the_flag(self):
        self.start_run()
        self.fail_rounds(rs.config()["max_rounds"])
        rs.end(self.root, S1)
        self.assertExit(self.user_prompt(), 0)
        self.assertIsNone(rs.escalation(self.root, S1))
        self.confirm()
        self.assertExit(self.build_verify_launch(), 0)

    def typed_build_verify_submit(self):
        p = self.payload("userpromptsubmit_task_notification",
                         prompt="/multi-agent-patterns:build-verify implement slugify")
        return self.run_hook("on_verdict.py", p)

    def typed_build_verify_expansion(self):
        return self.run_hook("on_run_entry.py", self.payload("userpromptexpansion_plugin_command"))

    def test_a_typed_build_verify_after_an_escalation_passes_in_the_observed_order(self):
        """A typed command fires UserPromptSubmit first, then UserPromptExpansion (M1 spike,
        docs/research/m1-spike-results.md Q1, interactive, v2.1.333). The submit clears the flag first."""
        self.start_run()
        self.fail_rounds(rs.config()["max_rounds"])
        rs.end(self.root, S1)
        self.assertExit(self.typed_build_verify_submit(), 0)
        self.assertIsNone(rs.escalation(self.root, S1))
        self.assertExit(self.typed_build_verify_expansion(), 0)

    def test_a_typed_build_verify_is_refused_if_expansion_came_first(self):
        """Pins the dependence on the harness order: if the expansion arrived before the submit, the user's
        own command would be refused while the flag exists (ADR-0001, Not guaranteed)."""
        self.start_run()
        self.fail_rounds(rs.config()["max_rounds"])
        rs.end(self.root, S1)
        res = self.typed_build_verify_expansion()
        self.assertExit(res, 2)
        self.assertIn("ask the user", res.stderr)
        self.assertExit(self.typed_build_verify_submit(), 0)
        self.assertExit(self.typed_build_verify_expansion(), 0)

    def test_another_session_is_not_affected(self):
        self.start_run()
        self.fail_rounds(rs.config()["max_rounds"])
        self.confirm(sid=S2)
        self.assertExit(self.verify_launch(sid=S2), 0)
        self.assertIsNone(rs.escalation(self.root, S2))
        self.assertIsNotNone(rs.escalation(self.root, S1))

    def test_a_super_team_run_escalates_too(self):
        """ADR-0007 amendment (2026-12-07): super-team is a pattern run, so its verify loop escalates too."""
        self.start_run(pattern="super-team")
        for _ in range(rs.config()["max_rounds"]):
            rs.update(self.root, S1, lambda r: r.update(pending_verify={
                "tool_use_id": "toolu_fixture_06", "diff_sha": diff_hash(self.root)}))
            self.notify(**{'{"verdict":"PASS","findings":[]}': self.FAIL})
        self.assertEqual(rs.escalation(self.root, S1)["round"], rs.config()["max_rounds"])
        res = self.verify_launch()
        self.assertExit(res, 2)
        self.assertIn("max_rounds", res.stderr)

    def test_an_unreadable_flag_still_blocks(self):
        self.write(rs.escalation_path("", S1).lstrip("/"), "{not json")
        self.confirm()
        self.assertExit(self.verify_launch(), 2)
