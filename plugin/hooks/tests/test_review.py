"""Pattern 5 (ADR-0005): /review launch capture, result persistence and run_state integration."""
import json
import os

from helpers import S1, HookTestCase, rs
from lib.diff_hash import diff_hash

APPROVE = '{"verdict":"APPROVE","findings":[],"refuted":[],"unverified":0,"capped":0,"capped_blocking":0}'
EVIDENCE = "textkit/files.py:7 joins root with a slug that has no '/' in it"


def finding(severity, status="confirmed", verifier_severity=None, verifier_evidence=EVIDENCE):
    verifier_severity = severity if verifier_severity is None and status != "unverified" else verifier_severity
    return {"dimension": "edge-case", "file": "textkit/files.py", "line": 7, "issue": "empty slug collides",
            "evidence": "slug_path(root, '!!!') == root + '/.md'", "finder_severity": severity,
            "verifier_severity": verifier_severity, "verifier_evidence": verifier_evidence,
            "status": status, "severity": severity}


def review(verdict="APPROVE", findings=(), refuted=(), capped=0, capped_blocking=0):
    return json.dumps({"verdict": verdict, "findings": list(findings), "refuted": list(refuted),
                       "unverified": sum(1 for f in findings if f["status"] == "unverified"),
                       "capped": capped, "capped_blocking": capped_blocking})


class ReviewFlowTest(HookTestCase):
    def setUp(self):
        super().setUp()
        self.confirm()

    def launch(self):
        self.assertExit(self.run_hook("on_run_entry.py", self.payload("pretooluse_workflow_review")), 0)
        self.assertExit(self.run_hook("on_workflow_launched.py", self.payload("posttooluse_workflow_review_launched")), 0)

    def notify(self, result=None, **changes):
        p = self.payload("userpromptsubmit_review_notification")
        if result is not None:
            p["prompt"] = p["prompt"].replace(APPROVE, result)
        for old, new in changes.items():
            p["prompt"] = p["prompt"].replace(old, new)
        return self.run_hook("on_verdict.py", p)

    def test_pending_review_captured_with_hash_and_launch_ids(self):
        self.start_run()
        self.write("textkit/files.py", "x = 1\n")
        self.launch()
        pending = self.run_state()["pending_review"]
        self.assertEqual((pending["tool_use_id"], pending["diff_sha"]), ("toolu_fixture_07", diff_hash(self.root)))
        self.assertEqual((pending["task_id"], pending["wf_run_id"]), ("wfixture02", "wf_fixture-0002"))
        self.assertIsNone(self.run_state()["pending_verify"])

    def test_approve_persisted_by_hook(self):
        self.start_run()
        self.launch()
        r = self.notify()
        self.assertExit(r, 0)
        run = self.run_state()
        self.assertEqual((run["review"]["verdict"], run["review"]["diff_sha"]), ("APPROVE", diff_hash(self.root)))
        self.assertEqual(run["review"]["wf_run_id"], "wf_fixture-0002")
        self.assertIsNone(run["pending_review"])
        self.assertIn("Review APPROVE recorded", self.context(r))
        self.assertNotIn("has ended on its own", self.context(r))  # a pattern run is ended by its lead

    def test_review_does_not_touch_pattern_1_state(self):
        self.start_run()
        self.launch()
        self.notify(review("CHANGES_REQUESTED", [finding("major")]))
        run = self.run_state()
        self.assertEqual((run["verdict"], run["iterations"], run["status"]), (None, 0, "active"))
        self.assertEqual(run["review"]["verdict"], "CHANGES_REQUESTED")

    def test_approve_with_blocking_finding_is_coerced(self):
        for status in ("confirmed", "unverified"):
            with self.subTest(status=status):
                self.start_run()
                self.launch()
                r = self.notify(review("APPROVE", [finding("blocker", status=status)]))
                rec = self.run_state()["review"]
                self.assertEqual((rec["verdict"], rec["coerced"]), ("CHANGES_REQUESTED", True))
                self.assertIn("makes it CHANGES_REQUESTED", self.context(r))
                rs.end(self.root, S1)

    def test_approve_with_capped_blocking_is_coerced(self):
        self.start_run()
        self.launch()
        self.notify(review("APPROVE", capped=2, capped_blocking=2))
        self.assertEqual(self.run_state()["review"]["verdict"], "CHANGES_REQUESTED")

    def test_refutation_without_evidence_becomes_unverified(self):
        self.start_run()
        self.launch()
        weak = dict(finding("major", status="refuted", verifier_severity="nit", verifier_evidence="looks fine"))
        self.notify(review("APPROVE", refuted=[weak]))
        rec = self.run_state()["review"]
        self.assertEqual((rec["verdict"], rec["refuted"], rec["unverified"]), ("CHANGES_REQUESTED", [], 1))
        self.assertEqual((rec["findings"][0]["status"], rec["findings"][0]["severity"]), ("unverified", "major"))

    def test_refutation_with_evidence_stays_refuted(self):
        self.start_run()
        self.launch()
        self.notify(review("APPROVE", refuted=[finding("major", status="refuted", verifier_severity="nit")]))
        rec = self.run_state()["review"]
        self.assertEqual((rec["verdict"], len(rec["refuted"]), rec["findings"]), ("APPROVE", 1, []))

    def test_nits_only_stay_approve(self):
        self.start_run()
        self.launch()
        self.notify(review("APPROVE", [finding("nit"), finding("nit", status="unverified")]))
        rec = self.run_state()["review"]
        self.assertEqual(rec["verdict"], "APPROVE")
        self.assertNotIn("coerced", rec)

    def test_changes_requested_with_only_nits_is_kept(self):
        """The hook only ever coerces toward the stricter verdict: it never loosens one."""
        self.start_run()
        self.launch()
        self.notify(review("CHANGES_REQUESTED", [finding("nit")]))
        rec = self.run_state()["review"]
        self.assertEqual(rec["verdict"], "CHANGES_REQUESTED")
        self.assertNotIn("coerced", rec)

    def test_notification_with_other_task_id_ignored(self):
        self.start_run()
        self.launch()
        self.notify(**{"<task-id>wfixture02": "<task-id>wforged"})
        run = self.run_state()
        self.assertNotIn("review", run)
        self.assertIsNotNone(run["pending_review"])

    def test_failed_status_records_nothing(self):
        self.start_run()
        self.launch()
        r = self.notify(**{"<status>completed": "<status>failed"})
        self.assertNotIn("review", self.run_state())
        self.assertIn("did not complete", self.context(r))

    def test_invalid_results_rejected(self):
        upgraded = dict(finding("nit", verifier_severity="blocker"), severity="blocker")
        unverified_lowered = dict(finding("major", status="unverified"), severity="nit")
        cases = {
            "bad verdict": '{"verdict":"LGTM","findings":[],"refuted":[],"capped":0,"capped_blocking":0}',
            "missing refuted": '{"verdict":"APPROVE","findings":[],"capped":0,"capped_blocking":0}',
            "verifier upgraded severity": review("CHANGES_REQUESTED", [upgraded]),
            "unverified lowered severity": review("APPROVE", [unverified_lowered]),
            "unknown dimension": review("APPROVE", [dict(finding("nit"), dimension="style")]),
            "capped_blocking over capped": review("CHANGES_REQUESTED", capped=1, capped_blocking=2),
        }
        for label, result in cases.items():
            with self.subTest(label):
                self.start_run()
                self.launch()
                r = self.notify(result)
                self.assertNotIn("review", self.run_state())
                self.assertIn("schema", self.context(r))
                rs.end(self.root, S1)

    def test_code_changed_during_review_discards_it(self):
        self.start_run()
        self.launch()
        self.write("textkit/slug.py", "def slugify(text):\n    return 'changed'\n")
        r = self.notify()
        self.assertNotIn("review", self.run_state())
        self.assertIn("changed during review", self.context(r))

    def test_notification_for_other_tool_use_ignored(self):
        self.start_run()
        self.launch()
        self.notify(toolu_fixture_07="toolu_forged_99")
        self.assertIsNotNone(self.run_state()["pending_review"])

    def test_review_outside_run_opens_and_closes_ephemeral_run(self):
        self.launch()
        self.assertEqual(self.run_state()["pattern"], "review")
        r = self.notify()
        run = self.run_state()
        self.assertEqual((run["status"], run["review"]["verdict"]), ("ended", "APPROVE"))
        # The lead is told the run ended on its own, so it does not look for a way to end it.
        self.assertIn("has ended on its own", self.context(r))

    def test_ephemeral_run_ends_only_after_verify_and_review_report(self):
        self.launch()
        self.assertExit(self.run_hook("on_run_entry.py", self.payload("pretooluse_workflow_verify")), 0)
        self.assertExit(self.run_hook("on_workflow_launched.py", self.payload("posttooluse_workflow_launched")), 0)
        self.assertNotIn("has ended on its own", self.context(self.notify()))
        self.assertEqual(self.run_state()["status"], "active")
        r = self.run_hook("on_verdict.py", self.payload("userpromptsubmit_task_notification"))
        self.assertIn("has ended on its own", self.context(r))
        run = self.run_state()
        self.assertEqual((run["status"], run["review"]["verdict"], run["verdict"]["verdict"]), ("ended", "APPROVE", "PASS"))

    def test_typed_review_command_does_not_open_run(self):
        p = self.payload("userpromptexpansion_plugin_command", command_name="multi-agent-patterns:review")
        self.assertExit(self.run_hook("on_run_entry.py", p), 0)
        self.assertIsNone(self.run_state())

    def test_review_journal_does_not_satisfy_completion_gate(self):
        self.start_run()
        rs.update(self.root, S1, lambda r: r.update(verdict={
            "verdict": "PASS", "findings": [], "diff_sha": diff_hash(self.root), "wf_run_id": "wf_review"}))
        self.write_journal("wf_review", label="check:security:0")
        p = self.payload("taskcompleted_impl", transcript_path=os.path.join(self.projects_dir(), S1 + ".jsonl"))
        self.assertExit(self.run_hook("gate_task_completed.py", p), 2)


class TruncatedResultTest(HookTestCase):
    """The notification cuts <result> at ~8000 chars; the hook falls back to the workflow record."""
    SUFFIX = "\n... (truncated 182 chars, full result in /tmp/tasks/wfixture02.output)"

    def write_record(self, wf_run_id, result, task_id="wfixture02", status="completed"):
        d = os.path.join(self.projects_dir(), S1, "workflows")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, wf_run_id + ".json"), "w") as f:
            json.dump({"runId": wf_run_id, "taskId": task_id, "status": status, "result": result}, f)

    def notify_truncated(self, fixture="userpromptsubmit_review_notification", full=APPROVE):
        p = self.payload(fixture, transcript_path=os.path.join(self.projects_dir(), S1 + ".jsonl"))
        p["prompt"] = p["prompt"].replace(full, full[:40] + self.SUFFIX)
        return self.run_hook("on_verdict.py", p)

    def launch_review(self):
        self.run_hook("on_run_entry.py", self.payload("pretooluse_workflow_review"))
        self.run_hook("on_workflow_launched.py", self.payload("posttooluse_workflow_review_launched"))

    def test_truncated_review_read_from_record(self):
        self.start_run()
        self.launch_review()
        self.write_record("wf_fixture-0002", json.loads(review("CHANGES_REQUESTED", [finding("major")])))
        r = self.notify_truncated()
        self.assertEqual(self.run_state()["review"]["verdict"], "CHANGES_REQUESTED")
        self.assertIn("Review CHANGES_REQUESTED recorded", self.context(r))

    def test_truncated_without_record_says_so(self):
        self.start_run()
        self.launch_review()
        r = self.notify_truncated()
        self.assertNotIn("review", self.run_state())
        self.assertIn("truncated", self.context(r))

    def test_record_of_another_launch_is_ignored(self):
        self.start_run()
        self.launch_review()
        self.write_record("wf_fixture-0002", json.loads(APPROVE), task_id="wother")
        self.notify_truncated()
        self.assertNotIn("review", self.run_state())

    def test_truncated_verify_read_from_record(self):
        self.start_run()
        self.run_hook("on_run_entry.py", self.payload("pretooluse_workflow_verify"))
        self.run_hook("on_workflow_launched.py", self.payload("posttooluse_workflow_launched"))
        self.write_record("wf_fixture-0001", {"verdict": "PASS", "findings": []}, task_id="wfixture01")
        self.notify_truncated("userpromptsubmit_task_notification", '{"verdict":"PASS","findings":[]}')
        self.assertEqual(self.run_state()["verdict"]["verdict"], "PASS")

    def launch_verify(self):
        self.start_run()
        self.run_hook("on_run_entry.py", self.payload("pretooluse_workflow_verify"))
        self.run_hook("on_workflow_launched.py", self.payload("posttooluse_workflow_launched"))

    def test_truncated_verify_without_record_says_so(self):
        self.launch_verify()
        r = self.notify_truncated("userpromptsubmit_task_notification", '{"verdict":"PASS","findings":[]}')
        self.assertIsNone(self.run_state()["verdict"])
        self.assertIn("truncated", self.context(r))

    def test_verify_record_of_another_launch_is_ignored(self):
        self.launch_verify()
        for task_id, status in (("wother", "completed"), ("wfixture01", "running")):
            with self.subTest(task_id=task_id, status=status):
                self.write_record("wf_fixture-0001", {"verdict": "PASS", "findings": []}, task_id=task_id, status=status)
                self.notify_truncated("userpromptsubmit_task_notification", '{"verdict":"PASS","findings":[]}')
                self.assertIsNone(self.run_state()["verdict"])


class PathInvalidTest(HookTestCase):
    def persisted(self, *findings):
        self.start_run()
        self.run_hook("on_run_entry.py", self.payload("pretooluse_workflow_review"))
        self.run_hook("on_workflow_launched.py", self.payload("posttooluse_workflow_review_launched"))
        p = self.payload("userpromptsubmit_review_notification")
        p["prompt"] = p["prompt"].replace(APPROVE, review("CHANGES_REQUESTED", list(findings)))
        r = self.run_hook("on_verdict.py", p)
        return self.run_state()["review"], r

    def test_file_line_checked_inside_repo_and_reported_not_dropped(self):
        outside = os.path.join(os.path.dirname(self.root), "outside.py")
        with open(outside, "w") as f:
            f.write("x = 1\n")
        cases = [("textkit/slug.py", 2, False),
                 (os.path.join(self.root, "textkit/slug.py"), 1, False),
                 ("textkit/slug.py", None, False),
                 ("tests/test_notes.py", 12, True),
                 ("textkit/slug.py", 99, True),
                 (outside, 1, True),
                 ("../outside.py", 1, True)]
        rec, r = self.persisted(*[dict(finding("major"), file=fl, line=ln) for fl, ln, _ in cases])
        self.assertEqual(len(rec["findings"]), len(cases))
        got = {(f["file"], f["line"]): f["path_invalid"] for f in rec["findings"]}
        # An absolute path inside the repo is stored relative; one outside it is kept as given.
        self.assertEqual(got, {(os.path.relpath(fl, self.root) if fl.startswith(self.root + os.sep) else fl, ln): bad
                               for fl, ln, bad in cases})
        self.assertEqual(rec["path_invalid"], 4)
        self.assertIn("4 finding(s) point to a file:line", self.context(r))
        self.assertNotIn(self.root, json.dumps([f["file"] for f in rec["findings"] if f["file"] != outside]))

    def test_findings_near_the_same_line_are_grouped_not_dropped(self):
        a = dict(finding("major"), file="textkit/slug.py", line=2, dimension="edge-case")
        b = dict(finding("nit"), file=os.path.join(self.root, "textkit/slug.py"), line=3, dimension="security")
        c = dict(finding("major"), file="textkit/slug.py", line=2, dimension="simplicity")
        far = dict(finding("major"), file="textkit/slug.py", line=9, dimension="edge-case")
        other = dict(finding("major"), file="textkit/files.py", line=2, dimension="edge-case")
        rec, r = self.persisted(a, b, c, far, other)
        self.assertEqual(len(rec["findings"]), 5)
        self.assertEqual(rec["verdict"], "CHANGES_REQUESTED")
        groups = [(f["file"], f["line"], f.get("reported_by"), f.get("duplicate_of")) for f in rec["findings"]]
        self.assertEqual(groups, [("textkit/slug.py", 2, 3, None), ("textkit/slug.py", 2, None, 0),
                                  ("textkit/slug.py", 9, None, None), ("textkit/files.py", 2, None, None),
                                  ("textkit/slug.py", 3, None, 0)])
        self.assertEqual(rec["duplicates"], 2)
        ctx = self.context(r)
        self.assertIn("2 finding(s) repeat another one", ctx)
        self.assertIn("reported 3 times near this line", ctx)
        self.assertEqual(ctx.count("textkit/slug.py:2 "), 1)
