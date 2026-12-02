"""plugin/workflows/lanes.js run under Node with stubbed workflow globals (no LLM).

agent() answers from a map keyed by the call's label (a missing label returns null, like a dead
subagent) and records each call's prompt and options (except the schema)."""
import json
import os
import shutil
import subprocess
import unittest

from helpers import HOOKS

WORKFLOWS = os.path.join(os.path.dirname(HOOKS), "workflows")
HARNESS = """
const body = require('fs').readFileSync(process.argv[1], 'utf8').replace('export const meta', 'const meta')
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
const run = new AsyncFunction('args', 'agent', 'phase', 'log', 'parallel', 'pipeline', body)
const stub = JSON.parse(process.argv[2])
const calls = []
const agent = async (prompt, opts) => {
  const { schema, ...rest } = opts || {}
  calls.push({ prompt, ...rest })
  const r = stub.results[rest.label]
  return r === undefined ? null : r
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
BASE = "a" * 40


def run_workflow(script, args, results):
    stub = json.dumps({"args": args, "results": results})
    out = subprocess.run(["node", "-e", HARNESS, os.path.join(WORKFLOWS, script), stub],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class LanesWorkflowTest(unittest.TestCase):
    def args(self, **overrides):
        args = {"original_task": "Implement slugify and word_freq.", "decisions": "- keep signatures", "base_sha": BASE,
                "lanes": [{"name": "lane-a", "scope": ["textkit/slug.py"], "task": "slugify"},
                          {"name": "lane-b", "scope": ["textkit/counts.py", "tests/test_counts.py"], "task": "word_freq"}]}
        args.update(overrides)
        return args

    def test_one_agent_per_lane_in_the_hook_worktree_with_verbatim_task_and_scope(self):
        out = run_workflow("lanes.js", self.args(), {"lane:lane-a": {"summary": "done"}})
        wt = ".claude/worktrees/map-aaaaaaaaaaaa-"
        self.assertEqual(out["result"]["lanes"], [
            {"name": "lane-a", "worktree": wt + "lane-a", "summary": "done"},
            {"name": "lane-b", "worktree": wt + "lane-b", "summary": "the lane agent returned no result"}])
        # Claude Code's isolation is not used (the eval harness disables it); the hook owns the worktrees.
        self.assertTrue(all("isolation" not in c for c in out["calls"]))
        prompt = out["calls"][1]["prompt"]
        for text in ("<original_task>\nImplement slugify and word_freq.\n</original_task>", "- keep signatures",
                     "<lane_scope>\n- textkit/counts.py\n- tests/test_counts.py\n</lane_scope>",
                     wt + "lane-b/textkit/counts.py", "Do not commit"):
            self.assertIn(text, prompt)

    def test_worktree_path_matches_the_hook(self):
        from lib.worktrees import worktree_path
        out = run_workflow("lanes.js", self.args(), {})
        self.assertEqual(out["result"]["lanes"][0]["worktree"], worktree_path(BASE, "lane-a"))

    def test_refusals(self):
        cases = {
            "original_task": self.args(original_task=" "),
            "base_sha": self.args(base_sha="HEAD"),
            "args.lanes": self.args(lanes=[]),
            "used twice": self.args(lanes=[{"name": "a", "scope": ["x"], "task": "t"}, {"name": "a", "scope": ["y"], "task": "t"}]),
            "both claim": self.args(lanes=[{"name": "a", "scope": ["x"], "task": "t"}, {"name": "b", "scope": ["x"], "task": "t"}]),
            "non-empty scope": self.args(lanes=[{"name": "a", "scope": [], "task": "t"}]),
            "must match": self.args(lanes=[{"name": "../x", "scope": ["x"], "task": "t"}]),
        }
        for needle, args in cases.items():
            with self.subTest(needle):
                out = run_workflow("lanes.js", args, {})
                self.assertIn(needle, out["error"])
                self.assertEqual(out["calls"], [])

    def test_long_summary_is_clipped(self):
        out = run_workflow("lanes.js", self.args(), {"lane:lane-a": {"summary": "x" * 1000}})
        self.assertEqual(len(out["result"]["lanes"][0]["summary"]), 400)
