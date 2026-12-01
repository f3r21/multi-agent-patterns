"""plugin/workflows/verify.js run under Node with a stubbed agent() (no LLM).

The workflow body is wrapped in an async function with the workflow globals (args, agent, phase)
stubbed, and its return value is printed as JSON."""
import json
import os
import shutil
import subprocess
import unittest

from helpers import HOOKS

VERIFY_JS = os.path.join(os.path.dirname(HOOKS), "workflows", "verify.js")
HARNESS = """
const body = require('fs').readFileSync(process.argv[1], 'utf8').replace('export const meta', 'const meta')
const run = new (Object.getPrototypeOf(async function () {}).constructor)('args', 'agent', 'phase', 'log', body)
const stub = JSON.parse(process.argv[2])
run(stub.args, async () => stub.result, () => {}, () => {})
  .then(r => console.log(JSON.stringify(r)))
  .catch(e => { console.log(JSON.stringify({ error: e.message })) })
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class VerifyWorkflowTest(unittest.TestCase):
    ARGS = {"original_task": "Implement slugify.", "decisions": "- none"}

    def run_workflow(self, result, args=None):
        stub = json.dumps({"args": self.ARGS if args is None else args, "result": result})
        out = subprocess.run(["node", "-e", HARNESS, VERIFY_JS, stub], capture_output=True, text=True, check=True)
        return json.loads(out.stdout)

    def finding(self, severity):
        return {"file": "textkit/slug.py", "line": 2, "severity": severity, "issue": "x"}

    def test_pass_with_blocker_or_major_is_coerced_to_fail(self):
        for severity in ("blocker", "major"):
            with self.subTest(severity=severity):
                out = self.run_workflow({"verdict": "PASS", "findings": [self.finding(severity)]})
                self.assertEqual((out["verdict"], out["coerced"]), ("FAIL", True))

    def test_pass_with_only_nits_is_returned_as_is(self):
        out = self.run_workflow({"verdict": "PASS", "findings": [self.finding("nit")]})
        self.assertEqual(out, {"verdict": "PASS", "findings": [self.finding("nit")]})

    def test_model_fail_is_not_marked_coerced(self):
        out = self.run_workflow({"verdict": "FAIL", "findings": [self.finding("major")]})
        self.assertEqual(out, {"verdict": "FAIL", "findings": [self.finding("major")]})

    def test_missing_original_task_refuses_to_run(self):
        out = self.run_workflow({"verdict": "PASS", "findings": []}, args={})
        self.assertIn("original_task", out["error"])

    def test_no_verdict_throws(self):
        self.assertIn("no verdict", self.run_workflow(None)["error"])

    def test_long_issue_is_clipped_like_the_journal_check(self):
        from lib.journal import clipped_findings
        raw = [dict(self.finding("nit"), issue="\U0001F600" * 1000)]
        out = self.run_workflow({"verdict": "PASS", "findings": raw})
        self.assertEqual(len(out["findings"][0]["issue"]), 400)
        self.assertEqual(out["findings"], clipped_findings(raw))
