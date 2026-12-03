"""A plugin pattern workflow is gated only when it is launched by name (ADR-0008 §2, ADR-0004 G6).

Run wf_45c234f9-11e resumed a failed council with the Workflow input the harness suggests,
{scriptPath: <session>/workflows/scripts/council-wf_<id>.js, resumeFromRunId, args}: no `name`, so
on_run_entry.py recorded nothing and on_verdict.py never re-counted the vote. on_run_entry.py now
refuses such a launch of any plugin workflow, with or without an active run."""
import os
import shutil

from helpers import HOOKS, S1, HookTestCase
from test_council_workflow import council_args

WORKFLOWS = os.path.join(os.path.dirname(HOOKS), "workflows")
COUNCIL = "multi-agent-patterns:council"


def source(name):
    with open(os.path.join(WORKFLOWS, name + ".js")) as f:
        return f.read()


class WorkflowEntryTest(HookTestCase):
    def setUp(self):
        super().setUp()
        self.confirm()

    def workflow_call(self, tool_input):
        p = self.payload("pretooluse_workflow_review", session_id=S1, tool_use_id="toolu_entry_01")
        p["tool_input"] = tool_input
        return self.run_hook("on_run_entry.py", p)

    def persisted_copy(self, name):
        """Where the harness persists every invocation's script: outside the repo, <name>-wf_<id>.js."""
        d = os.path.join(self.projects_dir(), S1, "workflows", "scripts")
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, name + "-wf_45c234f9-11e.js")
        shutil.copy(os.path.join(WORKFLOWS, name + ".js"), path)
        return path

    def assertRefused(self, result, name):
        self.assertExit(result, 2)
        self.assertIn("{} not launched".format(name), result.stderr)
        self.assertIn('launched by name (Workflow name "multi-agent-patterns:{}")'.format(name), result.stderr)

    # Negative: every launch of a plugin workflow other than by name is refused and records nothing.
    def test_a_resume_from_the_persisted_script_is_refused(self):
        r = self.workflow_call({"scriptPath": self.persisted_copy("council"), "resumeFromRunId": "wf_45c234f9-11e",
                                "args": council_args()})
        self.assertRefused(r, "council")
        self.assertIsNone(self.run_state())

    def test_a_script_path_copy_of_any_plugin_workflow_is_refused(self):
        for name in ("verify", "review", "lanes", "best-of-n", "best-of-n-select", "council"):
            with self.subTest(name=name):
                self.assertRefused(self.workflow_call({"scriptPath": self.persisted_copy(name), "args": {}}), name)

    def test_an_inline_copy_is_refused(self):
        self.assertRefused(self.workflow_call({"script": source("council"), "args": council_args()}), "council")

    def test_a_resume_by_name_is_refused(self):
        r = self.workflow_call({"name": COUNCIL, "resumeFromRunId": "wf_45c234f9-11e", "args": council_args()})
        self.assertRefused(r, "council")
        self.assertIsNone(self.run_state())

    def test_a_resume_inside_an_active_run_leaves_the_run_untouched(self):
        self.start_run(pattern="council")
        before = self.run_state()
        r = self.workflow_call({"scriptPath": self.persisted_copy("council"), "resumeFromRunId": "wf_45c234f9-11e",
                                "args": council_args()})
        self.assertRefused(r, "council")
        self.assertEqual(self.run_state(), before)

    # Positive: a launch by name still opens the run; ordinary workflows are never touched.
    def test_a_launch_by_name_is_recorded(self):
        self.assertExit(self.workflow_call({"name": COUNCIL, "args": council_args()}), 0)
        self.assertEqual(self.run_state()["pending_council"]["tool_use_id"], "toolu_entry_01")

    def test_ordinary_workflows_pass_untouched(self):
        own_review = "export const meta = {\n  name: 'review',\n  description: 'My own review',\n}\nreturn 1\n"
        path = os.path.join(self.projects_dir(), "mine.js")
        with open(path, "w") as f:
            f.write(own_review)
        for tool_input in ({"script": own_review}, {"scriptPath": path}, {"scriptPath": path, "resumeFromRunId": "wf_x"},
                           {"scriptPath": os.path.join(self.projects_dir(), "missing.js")},
                           {"script": "export const meta = { name: 'x', description: 'y' }\nreturn 1\n"},
                           {"name": "find-flaky-tests", "resumeFromRunId": "wf_x"}):
            with self.subTest(tool_input=tool_input):
                r = self.workflow_call(tool_input)
                self.assertExit(r, 0)
                self.assertEqual(r.stderr, "")
                self.assertIsNone(self.run_state())
