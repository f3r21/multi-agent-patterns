"""Shared harness for the hook unit tests (ADR-0009 layer b): no LLM, real payload format.

Each test gets a throwaway git repo. Fixture payloads use /workspace/textkit-fixture as cwd; it is
rewritten to the temp repo, which is also passed as CLAUDE_PROJECT_DIR. Hooks run as subprocesses,
exactly as Claude Code runs them. Run state is seeded through lib/run_state.py."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HOOKS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HOOKS)
from lib import run_state as rs  # noqa: E402
from lib import trigger  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "payloads")
FIXTURE_CWD = "/workspace/textkit-fixture"
S1 = "00000000-0000-4000-8000-000000000001"  # session with an active run
S2 = "00000000-0000-4000-8000-000000000002"  # session with no run
S3 = "00000000-0000-4000-8000-000000000003"  # forked session

GIT = ["git", "-c", "user.name=test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false"]

# JS for the workflow stubs: like the real harness, agent({schema}) validates the output itself and, when
# the output breaks a length or count constraint, retries and then throws (run wf_45c234f9-11e:
# "StructuredOutput retry cap (5) exceeded"). It never hands the over-long value to the script.
SCHEMA_STUB_JS = """
function schemaError(schema, value, path) {
  if (!schema || value === null || value === undefined) return null
  if (typeof value === 'string') {
    const n = Array.from(value).length
    if (schema.maxLength !== undefined && n > schema.maxLength) return `${path}: more than ${schema.maxLength} characters`
    if (schema.minLength !== undefined && n < schema.minLength) return `${path}: fewer than ${schema.minLength} characters`
  }
  if (Array.isArray(value)) {
    if (schema.maxItems !== undefined && value.length > schema.maxItems) return `${path}: more than ${schema.maxItems} items`
    for (let i = 0; i < value.length; i++) {
      const e = schemaError(schema.items, value[i], `${path}/${i}`)
      if (e) return e
    }
  } else if (typeof value === 'object') {
    for (const [k, sub] of Object.entries(schema.properties || {})) {
      const e = schemaError(sub, value[k], `${path}/${k}`)
      if (e) return e
    }
  }
  return null
}
function harnessResult(schema, value) {
  const e = schemaError(schema, value, '')
  if (e) throw new Error('StructuredOutput retry cap (5) exceeded: ' + e)
  return value
}
"""


def run_node(harness, script, stub):
    """Run a workflow `script` under a Node `harness` and return its JSON output. The stub goes in on
    stdin, never as an argument: Linux caps one argument at 128 KiB (MAX_ARG_STRLEN), macOS does not.
    The harness reads it with JSON.parse(require('fs').readFileSync(0, 'utf8'))."""
    out = subprocess.run(["node", "-e", harness, script], input=json.dumps(stub),
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


class HookTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        self.root = os.path.realpath(os.path.join(tmp, "repo"))
        os.makedirs(os.path.join(self.root, "textkit"))
        self.write("textkit/slug.py", "def slugify(text):\n    return text\n")
        self.write(".gitignore", ".team/\n")
        subprocess.run(GIT + ["init", "-q"], cwd=self.root, check=True)
        # No background `git maintenance` or auto gc in the throwaway repo: on macOS runners a detached
        # maintenance process deleted .git/objects/maintenance.lock while cleanup's rmtree walked the tree.
        subprocess.run(["git", "config", "maintenance.auto", "false"], cwd=self.root, check=True)
        subprocess.run(["git", "config", "gc.auto", "0"], cwd=self.root, check=True)
        subprocess.run(GIT + ["add", "-A"], cwd=self.root, check=True)
        subprocess.run(GIT + ["commit", "-q", "-m", "base"], cwd=self.root, check=True)

    def write(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def payload(self, name, **overrides):
        with open(os.path.join(FIXTURES, name + ".json")) as f:
            data = json.loads(f.read().replace(FIXTURE_CWD, self.root))
        data.update(overrides)
        return data

    def run_hook(self, script, payload, env=None, hooks=HOOKS):
        """Run a hook script. `env` overrides variables (None removes one). User settings come from an
        empty CLAUDE_CONFIG_DIR so the sandbox check never reads the real ~/.claude/settings.json."""
        full = dict(os.environ, CLAUDE_PROJECT_DIR=self.root,
                    CLAUDE_CONFIG_DIR=os.path.join(os.path.dirname(self.root), "claude-config"))
        for key, value in (env or {}).items():
            if value is None:
                full.pop(key, None)
            else:
                full[key] = value
        raw = payload if isinstance(payload, str) else json.dumps(payload)
        return subprocess.run([sys.executable, os.path.join(hooks, script)], input=raw,
                              capture_output=True, text=True, env=full)

    def assertExit(self, result, code):
        self.assertEqual(result.returncode, code, "stdout={!r} stderr={!r}".format(result.stdout, result.stderr))

    def context(self, result):
        return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"] if result.stdout.strip() else ""

    def projects_dir(self):
        """Stand-in for ~/.claude/projects/<project>, outside the repo like the real one."""
        path = os.path.join(os.path.dirname(self.root), "projects")
        os.makedirs(path, exist_ok=True)
        return path

    def write_journal(self, wf_run_id, verdict="PASS", findings=(), sid=S1, label="verifier", mtime=None):
        """A workflow journal in the format observed in v2.1.333 (see lib/journal.py)."""
        d = os.path.join(self.projects_dir(), sid, "subagents", "workflows", wf_run_id)
        os.makedirs(d, exist_ok=True)
        key = "v2:" + wf_run_id
        entries = [{"type": "launched"},
                   {"type": "started", "key": key, "agentId": "a1", "label": label, "phase": "Verify"},
                   {"type": "result", "key": key, "agentId": "a1", "sessionId": sid,
                    "result": {"verdict": verdict, "findings": list(findings)}, "toolsUsed": ["Bash", "StructuredOutput"]}]
        path = os.path.join(d, "journal.jsonl")
        with open(path, "w") as f:
            f.write("".join(json.dumps(e) + "\n" for e in entries))
        if mtime is not None:
            os.utime(path, (mtime, mtime))

    def confirm(self, *patterns, sid=S1):
        """Record, as on_verdict.py does, that the user's latest prompt named these patterns (all by default),
        so a launch outside a run passes the confirmation gate (ADR-0011)."""
        rs.note_prompt(self.root, sid, patterns or set(trigger.GATED.values()))

    def start_run(self, sid=S1, pattern="build-verify"):
        return rs.start(self.root, sid, pattern, self.root)

    def run_state(self, sid=S1):
        """The session's run, or None. An idle record (ADR-0011) holds no run, so it reads as None."""
        run = rs.load_run(self.root, sid)
        return None if run is not None and run.get("status") == rs.IDLE else run
