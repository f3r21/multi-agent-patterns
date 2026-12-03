"""Every schema the workflows pass to agent() is free of length caps (the bug class behind PR #11).

The harness validates schema constraints itself: an over-long answer is retried and then the call
throws after 5 retries, so a cap in a schema kills the agent instead of clipping its output (ADR-0004,
run wf_45c234f9-11e). Caps therefore live in code. Count constraints are allowed only where listed in
ALLOWED_COUNTS, with the reason.

Each workflow runs under Node with a stub agent() that records the schema and the line of the call.
Some schemas are built at run time (the council ballot, the best-of-n judge), so they are collected
from a real run rather than parsed. A call site the run did not reach fails the test, so a new
agent() call cannot slip past the check."""
import json
import os
import re
import shutil
import subprocess
import unittest

from test_best_of_n_workflow import LABELS, gen_args, report, sel_args
from test_council_workflow import council_args, three_proposals
from test_lanes_workflow import BASE, WORKFLOWS

RULE = ("caps live in code; the harness enforces schema constraints itself and throws after 5 retries "
        "(ADR-0004, run wf_45c234f9-11e)")
LENGTHS = ("maxLength", "minLength")
COUNTS = ("maxItems", "minItems")
# (file, label prefix, schema path) -> why a count constraint is allowed there.
ALLOWED_COUNTS = {
    ("council.js", "vote:", "/properties/ranking"):
        "a ballot ranks exactly the other proposals; the enum alone cannot say 'each one once'",
    ("best-of-n.js", "case-writer", "/properties/cases"):
        "MAX_CASES bounds how many generated cases every evaluator must run",
}

# The workflow body runs as an AsyncFunction whose two header lines precede it: a stack line N in
# <anonymous> is line N - 2 of the file.
HARNESS = """
const body = require('fs').readFileSync(process.argv[1], 'utf8').replace('export const meta', 'const meta')
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
const run = new AsyncFunction('args', 'agent', 'phase', 'log', 'parallel', 'pipeline', body)
const stub = JSON.parse(require('fs').readFileSync(0, 'utf8'))
const calls = []
const agent = async (prompt, opts) => {
  const frame = new Error().stack.split('\\n').find(l => l.includes('<anonymous>'))
  calls.push({ label: opts.label, schema: opts.schema, line: Number(frame.match(/<anonymous>:(\\d+):/)[1]) - 2 })
  const r = stub.results[opts.label]
  if (r && r.rank_by_title) {
    const shown = {}
    for (const m of prompt.matchAll(/<proposal label="([A-Z])">\\ntitle: (.*)/g)) shown[m[2]] = m[1]
    return { ranking: r.rank_by_title.filter(t => t in shown).map(t => shown[t]), reason: 'stub' }
  }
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
  .then(() => console.log(JSON.stringify({ calls })))
  .catch(e => console.log(JSON.stringify({ error: e.message, calls })))
"""

TASK = {"original_task": "Implement slugify.", "decisions": "- none"}
FINDING = {"file": "textkit/slug.py", "line": 2, "severity": "major", "issue": "x", "evidence": "y"}
# Args and answers that reach every agent() call of each workflow.
RUNS = {
    "verify.js": (TASK, {"verifier": {"verdict": "PASS", "findings": []}}),
    "lanes.js": (dict(TASK, base_sha=BASE, lanes=[{"name": "lane-a", "scope": ["textkit/slug.py"], "task": "slugify"}]), {}),
    # No answer from the first check, so its retry runs too.
    "review.js": (TASK, {"review:security": {"findings": [FINDING]}, "review:simplicity": {"findings": []},
                         "review:edge-case": {"findings": []}}),
    "best-of-n.js": (gen_args(), {}),
    # Every candidate passes every case: a tie, so the judge runs.
    "best-of-n-select.js": (sel_args(), {"evaluate:" + l: report({"test_a.py", "test_b.py"}) for l in LABELS}),
    "council.js": (council_args(), three_proposals()),
}


def run(script):
    args, results = RUNS[script]
    out = subprocess.run(["node", "-e", HARNESS, os.path.join(WORKFLOWS, script)],
                         input=json.dumps({"args": args, "results": results}),
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)["calls"]


def call_sites(script):
    """Lines of the file that call agent(), comments left out."""
    with open(os.path.join(WORKFLOWS, script)) as f:
        lines = f.read().splitlines()
    return {n for n, line in enumerate(lines, 1)
            if re.search(r"\bagent\(", line.split("//")[0]) and not line.lstrip().startswith("*")}


def violations(schema, path=""):
    """(path, keyword) for every length or count constraint in a JSON schema."""
    if not isinstance(schema, dict):
        return []
    found = [(path or "/", k) for k in LENGTHS + COUNTS if k in schema]
    for name, sub in (schema.get("properties") or {}).items():
        found += violations(sub, "{}/properties/{}".format(path, name))
    for key in ("items", "additionalProperties"):
        found += violations(schema.get(key), "{}/{}".format(path, key))
    for key in ("anyOf", "oneOf", "allOf"):
        for i, sub in enumerate(schema.get(key) or []):
            found += violations(sub, "{}/{}/{}".format(path, key, i))
    return found


def allowed(script, label, path, keyword):
    return keyword in COUNTS and any(
        f == script and label.startswith(prefix) and p == path for f, prefix, p in ALLOWED_COUNTS)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class WorkflowSchemaTest(unittest.TestCase):
    def test_every_workflow_is_covered(self):
        scripts = sorted(f for f in os.listdir(WORKFLOWS) if f.endswith(".js"))
        self.assertEqual(scripts, sorted(RUNS))

    def test_every_agent_call_is_reached(self):
        for script in RUNS:
            with self.subTest(script=script):
                reached = {c["line"] for c in run(script)}
                for line in sorted(call_sites(script) - reached):
                    self.fail("agent() call at {}:{} not exercised, so its schema is not checked".format(script, line))

    def test_no_caps_in_agent_schemas(self):
        for script in RUNS:
            with self.subTest(script=script):
                bad = sorted({"{} {} {}: {}".format(script, c["label"], path, keyword)
                              for c in run(script) for path, keyword in violations(c["schema"])
                              if not allowed(script, c["label"], path, keyword)})
                if bad:
                    self.fail("\n".join("{}. {}".format(b, RULE) for b in bad))

    def test_the_allowlist_is_still_needed(self):
        used = {(script, prefix, path) for script in RUNS for c in run(script)
                for path, keyword in violations(c["schema"])
                for s, prefix, p in ALLOWED_COUNTS if (s, p) == (script, path) and c["label"].startswith(prefix)}
        self.assertEqual(used, set(ALLOWED_COUNTS))

    def test_the_check_sees_a_cap(self):
        self.assertEqual(violations({"type": "object", "properties": {"d": {"type": "string", "maxLength": 9}}}),
                         [("/properties/d", "maxLength")])


if __name__ == "__main__":
    unittest.main()
