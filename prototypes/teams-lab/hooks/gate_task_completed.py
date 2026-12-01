#!/usr/bin/env python3
"""Completion gates.
1) Pattern 1: an [IMPL] task can't complete until .team/verdict.json says PASS.
2) Pattern 2 (backstop for Bash writes): if .team/owners.json defines lanes, every changed
   source file in the working tree must belong to some lane. Catches edits made by ANY route
   (Edit, Write, sed, heredoc...), because it looks at git, not at tool calls."""
import sys, subprocess, os, json, pathlib, fnmatch
raw = sys.stdin.read()
here = os.path.dirname(__file__)
subprocess.run([sys.executable, os.path.join(here, "log_event.py")], input=raw, text=True, capture_output=True)
root = pathlib.Path(os.environ.get("CLAUDE_PROJECT_DIR", "."))
problems = []

if "[IMPL]" in raw:
    v = root / ".team" / "verdict.json"
    try: verdict = json.loads(v.read_text() or "{}")
    except Exception: verdict = {}
    current = subprocess.run([sys.executable, os.path.join(here, "diff_hash.py"), str(root)], text=True, capture_output=True).stdout.strip()
    if verdict.get("verdict") != "PASS":
        problems.append("[IMPL] tasks need a PASS in .team/verdict.json from a FRESH verifier teammate before completion.")
    elif verdict.get("diff_sha") != current:
        problems.append(f"Stale verdict: the PASS was for diff {str(verdict.get('diff_sha'))[:12]} but the code is now {current[:12]}. Spawn a NEW verifier teammate to re-verify.")

owners_file = root / ".team" / "owners.json"
try: owners = json.loads(owners_file.read_text()) if owners_file.exists() else {}
except Exception: owners = {}
if owners:
    out = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=root, text=True, capture_output=True).stdout
    changed = [l[3:].split(" -> ")[-1].strip('"') for l in out.splitlines() if l.strip()]
    ignore = (".team/", ".claude/", ".gitignore", "RESULTS.md", "TEST_PLAN.md")
    owned = [p for pats in owners.values() for p in pats]
    stray = [f for f in changed if not f.startswith(ignore) and not any(fnmatch.fnmatch(f, p) for p in owned)]
    if stray:
        problems.append(f"Changed files outside every lane's ownership: {stray}. Revert them or have the lead reassign ownership in .team/owners.json.")

if problems:
    print("Blocked: " + " | ".join(problems), file=sys.stderr)
    sys.exit(2)
