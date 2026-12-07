"""plugin/workflows/verify.js run under Node with a stubbed agent() (no LLM).

The workflow body is wrapped in an async function with the workflow globals (args, agent, phase)
stubbed, and its return value is printed as JSON."""
import os
import shutil
import unittest

from helpers import HOOKS, run_node

VERIFY_JS = os.path.join(os.path.dirname(HOOKS), "workflows", "verify.js")
HARNESS = """
const body = require('fs').readFileSync(process.argv[1], 'utf8').replace('export const meta', 'const meta')
const run = new (Object.getPrototypeOf(async function () {}).constructor)('args', 'agent', 'phase', 'log', body)
const stub = JSON.parse(require('fs').readFileSync(0, 'utf8'))
run(stub.args, async () => stub.result, () => {}, () => {})
  .then(r => console.log(JSON.stringify(r)))
  .catch(e => { console.log(JSON.stringify({ error: e.message })) })
"""

# Same, but agent() records each prompt (ADR-0007: the diff base the verifier is told to read).
PROMPT_HARNESS = HARNESS.replace("run(stub.args, async () => stub.result,",
                                 "const prompts = []\nrun(stub.args, async p => { prompts.push(p); return stub.result },").replace(
    "console.log(JSON.stringify(r))", "console.log(JSON.stringify({ result: r, prompts }))")

# Same, but agent() records its opts (ADR-0001: the TaskCompleted journal check finds the verifier by its label).
OPTS_HARNESS = HARNESS.replace("run(stub.args, async () => stub.result,",
                               "const calls = []\nrun(stub.args, async (p, o) => { calls.push(o); return stub.result },").replace(
    "console.log(JSON.stringify(r))", "console.log(JSON.stringify({ result: r, calls }))")
BASE = "b" * 40


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class VerifyWorkflowTest(unittest.TestCase):
    ARGS = {"original_task": "Implement slugify.", "decisions": "- none"}

    def run_workflow(self, result, args=None):
        return run_node(HARNESS, VERIFY_JS, {"args": self.ARGS if args is None else args, "result": result})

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

    def prompts(self, args):
        return run_node(PROMPT_HARNESS, VERIFY_JS, {"args": args, "result": {"verdict": "PASS", "findings": []}})

    def test_one_plugin_verifier_labelled_verifier_with_the_task_and_decisions_verbatim(self):
        calls = run_node(OPTS_HARNESS, VERIFY_JS, {"args": self.ARGS, "result": {"verdict": "PASS", "findings": []}})["calls"]
        self.assertEqual(len(calls), 1)
        self.assertEqual((calls[0]["agentType"], calls[0]["label"]), ("multi-agent-patterns:verifier", "verifier"))
        self.assertIn("schema", calls[0])
        prompt = self.prompts(self.ARGS)["prompts"][0]
        self.assertIn("<original_task>\nImplement slugify.\n</original_task>\n<decisions>\n- none\n</decisions>", prompt)

    def test_without_decisions_the_block_says_none_recorded(self):
        prompt = self.prompts({"original_task": "Implement slugify."})["prompts"][0]
        self.assertIn("<decisions>\n(none recorded)\n</decisions>", prompt)

    def test_the_verifier_reads_the_diff_against_head_by_default(self):
        prompt = self.prompts(self.ARGS)["prompts"][0]
        self.assertIn("`git diff HEAD`", prompt)

    def test_a_diff_base_makes_the_verifier_read_the_whole_run(self):
        """ADR-0007: in a super-team run the change is base_sha..working tree, commits between rounds included."""
        prompt = self.prompts(dict(self.ARGS, diff_base=BASE))["prompts"][0]
        self.assertIn("`git diff {}`".format(BASE), prompt)
        self.assertNotIn("git diff HEAD", prompt)

    def test_a_diff_base_that_is_not_a_full_sha_refuses_to_run(self):
        for bad in ("HEAD~1", "b" * 12, 7):
            with self.subTest(bad=bad):
                self.assertIn("diff_base", self.prompts(dict(self.ARGS, diff_base=bad))["error"])

