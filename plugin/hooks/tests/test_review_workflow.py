"""plugin/workflows/review.js run under Node with stubbed workflow globals (no LLM).

agent() answers from a map keyed by the call's label (a missing label returns null, like a dead
subagent) and records every call. Like the real harness, it throws instead of returning a value that
breaks the schema's length constraints (helpers.SCHEMA_STUB_JS). parallel() and pipeline() follow the documented semantics:
a throwing thunk or stage resolves to null instead of rejecting."""
import json
import os
import shutil
import subprocess
import unittest

from helpers import HOOKS, SCHEMA_STUB_JS

REVIEW_JS = os.path.join(os.path.dirname(HOOKS), "workflows", "review.js")
HARNESS = SCHEMA_STUB_JS + """
const body = require('fs').readFileSync(process.argv[1], 'utf8').replace('export const meta', 'const meta')
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
const run = new AsyncFunction('args', 'agent', 'phase', 'log', 'parallel', 'pipeline', body)
const stub = JSON.parse(process.argv[2])
const calls = []
const agent = async (prompt, opts) => {
  calls.push({ prompt, label: opts.label, agentType: opts.agentType })
  const r = stub.results[opts.label]
  return r === undefined ? null : harnessResult(opts.schema, r)
}
const parallel = thunks => Promise.all(thunks.map(t => Promise.resolve().then(t).catch(() => null)))
const pipeline = (items, ...stages) => Promise.all(items.map(async (item, i) => {
  let value = item
  try {
    for (const stage of stages) value = await stage(value, item, i)
    return value
  } catch (e) {
    return null
  }
}))
run(stub.args, agent, () => {}, () => {}, parallel, pipeline)
  .then(r => console.log(JSON.stringify({ result: r, calls })))
  .catch(e => console.log(JSON.stringify({ error: e.message, calls })))
"""
EVIDENCE = "textkit/files.py:7 returns os.path.join(root, slug + '.md')"


def finding(severity, issue="x", line=3):
    return {"file": "textkit/files.py", "line": line, "severity": severity, "issue": issue, "evidence": "line 3"}


def check(confirmed, severity, evidence=EVIDENCE):
    return {"confirmed": confirmed, "severity": severity, "evidence": evidence}


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class ReviewWorkflowTest(unittest.TestCase):
    ARGS = {"original_task": "Add slug_path.", "decisions": "- notes live in one flat directory"}

    def run_workflow(self, results, args=None):
        base = {"review:security": {"findings": []}, "review:simplicity": {"findings": []},
                "review:edge-case": {"findings": []}}
        base.update(results)
        stub = json.dumps({"args": self.ARGS if args is None else args, "results": base})
        out = subprocess.run(["node", "-e", HARNESS, REVIEW_JS, stub], capture_output=True, text=True, check=True)
        return json.loads(out.stdout)

    def test_no_findings_approves(self):
        out = self.run_workflow({})["result"]
        self.assertEqual(out, {"verdict": "APPROVE", "findings": [], "refuted": [], "unverified": 0,
                               "capped": 0, "capped_blocking": 0})

    def test_confirmed_blocker_requests_changes(self):
        out = self.run_workflow({"review:security": {"findings": [finding("blocker")]},
                                 "check:security:0": check(True, "blocker")})["result"]
        self.assertEqual(out["verdict"], "CHANGES_REQUESTED")
        self.assertEqual((out["findings"][0]["status"], out["findings"][0]["dimension"]), ("confirmed", "security"))

    def test_refuted_blocker_is_dropped(self):
        out = self.run_workflow({"review:security": {"findings": [finding("blocker")]},
                                 "check:security:0": check(False, "nit")})["result"]
        self.assertEqual((out["verdict"], out["findings"]), ("APPROVE", []))
        self.assertEqual(out["refuted"][0]["verifier_evidence"], EVIDENCE)

    def test_only_nits_approve(self):
        out = self.run_workflow({"review:simplicity": {"findings": [finding("nit")]},
                                 "check:simplicity:0": check(True, "nit")})["result"]
        self.assertEqual((out["verdict"], len(out["findings"])), ("APPROVE", 1))

    def test_severity_is_the_less_severe_and_both_are_kept(self):
        out = self.run_workflow({
            "review:edge-case": {"findings": [finding("blocker"), finding("nit", line=9)]},
            "check:edge-case:0": check(True, "nit"),      # verifier downgrades
            "check:edge-case:1": check(True, "blocker"),  # verifier cannot upgrade
        })["result"]
        self.assertEqual(out["verdict"], "APPROVE")
        self.assertEqual([(f["severity"], f["finder_severity"], f["verifier_severity"]) for f in out["findings"]],
                         [("nit", "blocker", "nit"), ("nit", "nit", "blocker")])

    def test_verifier_retry_that_answers_confirms(self):
        r = self.run_workflow({"review:security": {"findings": [finding("major")]},
                               "check:security:0:retry": check(True, "major")})
        self.assertEqual(r["result"]["findings"][0]["status"], "confirmed")
        self.assertIn("check:security:0:retry", [c["label"] for c in r["calls"]])

    def test_verifier_failing_twice_leaves_finding_unverified(self):
        for severity, verdict in (("major", "CHANGES_REQUESTED"), ("nit", "APPROVE")):
            with self.subTest(severity=severity):
                out = self.run_workflow({"review:security": {"findings": [finding(severity)]}})["result"]
                self.assertEqual((out["verdict"], out["unverified"]), (verdict, 1))
                f = out["findings"][0]
                self.assertEqual((f["status"], f["severity"], f["verifier_severity"]), ("unverified", severity, None))

    def test_confirmation_with_short_evidence_stays_confirmed(self):
        # A length constraint in CHECK_SCHEMA makes the harness throw here (run wf_45c234f9-11e);
        # the evidence minimum is enforced in code, and only for refutations.
        out = self.run_workflow({"review:security": {"findings": [finding("major")]},
                                 "check:security:0": check(True, "major", "yes")})
        self.assertEqual(out["result"]["findings"][0]["status"], "confirmed")
        self.assertNotIn("check:security:0:retry", [c["label"] for c in out["calls"]])

    def test_refutation_without_evidence_is_unverified(self):
        for evidence in ("", "   ", "looks fine"):
            with self.subTest(evidence=evidence):
                out = self.run_workflow({"review:security": {"findings": [finding("blocker")]},
                                         "check:security:0": check(False, "nit", evidence)})["result"]
                self.assertEqual((out["verdict"], out["refuted"], out["unverified"]), ("CHANGES_REQUESTED", [], 1))
                self.assertEqual(out["findings"][0]["severity"], "blocker")

    def test_cap_keeps_most_severe_and_capped_blocking_requests_changes(self):
        # 7 majors: 5 verified and refuted, 2 over the cap -> still CHANGES_REQUESTED.
        results = {"review:edge-case": {"findings": [finding("major", line=i) for i in range(7)]}}
        results.update({"check:edge-case:{}".format(i): check(False, "nit") for i in range(5)})
        r = self.run_workflow(results)
        out = r["result"]
        self.assertEqual((out["verdict"], len(out["refuted"]), out["capped"], out["capped_blocking"]),
                         ("CHANGES_REQUESTED", 5, 2, 2))
        self.assertEqual(len([c for c in r["calls"] if c["label"].startswith("check:")]), 5)

    def test_cap_drops_nits_before_majors(self):
        results = {"review:simplicity": {"findings": [finding("nit", line=i) for i in range(5)] + [finding("major", line=99)]}}
        results.update({"check:simplicity:{}".format(i): check(True, "nit") for i in range(5)})
        out = self.run_workflow(results)["result"]
        self.assertEqual((out["capped"], out["capped_blocking"]), (1, 0))
        self.assertEqual(out["findings"][0]["line"], 99)

    def test_missing_finder_throws(self):
        out = self.run_workflow({"review:simplicity": None})
        self.assertIn("simplicity", out["error"])

    def test_missing_original_task_refuses_to_run(self):
        self.assertIn("original_task", self.run_workflow({}, args={})["error"])

    def test_every_prompt_carries_the_task_and_no_label_is_verifier(self):
        r = self.run_workflow({"review:security": {"findings": [finding("major")]},
                               "check:security:0": check(True, "major")})
        self.assertEqual(len(r["calls"]), 4)
        for call in r["calls"]:
            self.assertIn("<original_task>\nAdd slug_path.\n</original_task>", call["prompt"])
            self.assertIn("<decisions>\n- notes live in one flat directory\n</decisions>", call["prompt"])
            self.assertNotEqual(call["label"], "verifier")
            self.assertTrue(call["agentType"].startswith("multi-agent-patterns:"))

    def test_fifteen_long_findings_fit_the_notification(self):
        long = "x" * 2000
        results = {}
        for dim in ("security", "simplicity", "edge-case"):
            results["review:" + dim] = {"findings": [
                dict(finding("major", line=i), issue=long, evidence=long, file="textkit/" + "d" * 60 + ".py")
                for i in range(5)]}
            results.update({"check:{}:{}".format(dim, i): check(True, "major", long) for i in range(5)})
        out = self.run_workflow(results)["result"]
        self.assertEqual(len(out["findings"]), 15)
        self.assertLessEqual(len(json.dumps(out, separators=(",", ":"), ensure_ascii=False)), 7000)
        self.assertTrue(all(f["issue"].endswith("…") for f in out["findings"]))

    def test_short_fields_are_not_clipped(self):
        out = self.run_workflow({"review:security": {"findings": [finding("major", issue="y" * 399)]},
                                 "check:security:0": check(True, "major", "e" * 400)})["result"]
        self.assertEqual((out["findings"][0]["issue"], out["findings"][0]["verifier_evidence"]), ("y" * 399, "e" * 400))

    def test_every_prompt_names_the_diff_against_head_by_default_or_the_diff_base(self):
        """ADR-0007: in a super-team run the change is base_sha..working tree."""
        results = {"review:security": {"findings": [finding("major")]}, "check:security:0": check(True, "major")}
        for args, wanted in ((self.ARGS, "`git diff HEAD`"), (dict(self.ARGS, diff_base="b" * 40), "`git diff " + "b" * 40 + "`")):
            calls = self.run_workflow(results, args=args)["calls"]
            self.assertEqual(len(calls), 4)
            for call in calls:
                self.assertIn(wanted, call["prompt"])
        self.assertIn("diff_base", self.run_workflow({}, args=dict(self.ARGS, diff_base="HEAD~1"))["error"])

