#!/usr/bin/env python3
"""Pattern 6 enforcement: every task must carry the verbatim <original_task> block."""
import sys, subprocess, os
raw = sys.stdin.read()
subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), "log_event.py")], input=raw, text=True, capture_output=True)
if "<original_task>" not in raw:
    print("Rejected: every task description must include the user's request verbatim inside <original_task>...</original_task> (Pattern 6).", file=sys.stderr)
    sys.exit(2)
