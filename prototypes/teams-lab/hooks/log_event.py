#!/usr/bin/env python3
"""Append every hook payload to .team/log/<event>.jsonl so we can learn the real fields."""
import json, os, sys, pathlib
raw = sys.stdin.read()
try: data = json.loads(raw)
except Exception: data = {"_raw": raw}
event = data.get("hook_event_name", "unknown")
d = pathlib.Path(os.environ.get("CLAUDE_PROJECT_DIR", ".")) / ".team" / "log"
d.mkdir(parents=True, exist_ok=True)
with open(d / f"{event}.jsonl", "a") as f:
    f.write(json.dumps(data, ensure_ascii=False) + "\n")
print(raw, end="")  # pass-through for chained gate scripts
