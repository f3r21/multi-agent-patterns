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

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "payloads")
FIXTURE_CWD = "/workspace/textkit-fixture"
S1 = "00000000-0000-4000-8000-000000000001"  # session with an active run
S2 = "00000000-0000-4000-8000-000000000002"  # session with no run
S3 = "00000000-0000-4000-8000-000000000003"  # forked session

GIT = ["git", "-c", "user.name=test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false"]


class HookTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        self.root = os.path.realpath(os.path.join(tmp, "repo"))
        os.makedirs(os.path.join(self.root, "textkit"))
        self.write("textkit/slug.py", "def slugify(text):\n    return text\n")
        self.write(".gitignore", ".team/\n")
        subprocess.run(GIT + ["init", "-q"], cwd=self.root, check=True)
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

    def start_run(self, sid=S1, pattern="build-verify"):
        return rs.start(self.root, sid, pattern, self.root)

    def run_state(self, sid=S1):
        return rs.load_run(self.root, sid)
