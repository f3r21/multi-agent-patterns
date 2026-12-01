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

    def run_hook(self, script, payload):
        env = dict(os.environ, CLAUDE_PROJECT_DIR=self.root)
        raw = payload if isinstance(payload, str) else json.dumps(payload)
        return subprocess.run([sys.executable, os.path.join(HOOKS, script)], input=raw,
                              capture_output=True, text=True, env=env)

    def assertExit(self, result, code):
        self.assertEqual(result.returncode, code, "stdout={!r} stderr={!r}".format(result.stdout, result.stderr))

    def context(self, result):
        return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"] if result.stdout.strip() else ""

    def start_run(self, sid=S1, pattern="build-verify"):
        return rs.start(self.root, sid, pattern, self.root)

    def run_state(self, sid=S1):
        return rs.load_run(self.root, sid)
