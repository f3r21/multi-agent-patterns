#!/usr/bin/env python3
"""Pattern 2 enforcement: a teammate listed in .team/owners.json may only Edit/Write its owned paths.
owners.json example: {"lane-a": ["textkit/slug.py"], "lane-b": ["textkit/counts.py", "tests/test_counts.py"]}
Teammates not listed (lead, verifier, reviewers) are not restricted by this hook."""
import sys, json, os, fnmatch, subprocess
raw = sys.stdin.read()
subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), "log_event.py")], input=raw, text=True, capture_output=True)
d = json.loads(raw)
who = d.get("agent_type")  # in agent teams this carries the teammate NAME (e.g. lane-a)
root = os.environ.get("CLAUDE_PROJECT_DIR", d.get("cwd", "."))
owners_path = os.path.join(root, ".team", "owners.json")
if not who or not os.path.exists(owners_path):
    sys.exit(0)
owners = json.load(open(owners_path))
if who not in owners:
    sys.exit(0)
target = (d.get("tool_input") or {}).get("file_path") or (d.get("tool_input") or {}).get("notebook_path") or ""
rel = os.path.relpath(os.path.abspath(target), os.path.abspath(root))
if any(fnmatch.fnmatch(rel, pat) for pat in owners[who]):
    sys.exit(0)
print(f"Blocked: {who} owns only {owners[who]}; '{rel}' belongs to another lane. Message the lead instead of editing it.", file=sys.stderr)
sys.exit(2)
