#!/usr/bin/env python3
"""Print a sha256 of the current source changes (tracked diff vs HEAD + untracked files),
ignoring lab/meta paths. The verifier stores it in verdict.json; the completion gate recomputes it."""
import subprocess, hashlib, os, sys
root = os.environ.get("CLAUDE_PROJECT_DIR") or (sys.argv[1] if len(sys.argv) > 1 else ".")
IGNORE = (".team", ".claude", ".gitignore", "RESULTS.md", "TEST_PLAN.md")
def git(*a): return subprocess.run(["git", *a], cwd=root, capture_output=True).stdout
h = hashlib.sha256()
h.update(git("diff", "HEAD", "--", ".", *[f":(exclude){p}" for p in IGNORE]))
for f in sorted(git("ls-files", "--others", "--exclude-standard").decode().splitlines()):
    if not f.startswith(IGNORE):
        h.update(f.encode()); h.update(open(os.path.join(root, f), "rb").read())
print(h.hexdigest())
