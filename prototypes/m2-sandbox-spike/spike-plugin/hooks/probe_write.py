#!/usr/bin/env python3
"""M2 spike probe: prove that a plugin hook can still write .team/ while the sandbox denies it.

Appends one line per call to $CLAUDE_PROJECT_DIR/.team/runs/hook-probe.jsonl. If that write fails,
the error goes to $CLAUDE_PROJECT_DIR/.spike-log/probe-errors.jsonl. Never blocks, never prints."""
import json
import os
import sys
import time

try:
    payload = json.loads(sys.stdin.read() or "{}")
except ValueError:
    payload = {}
root = os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd") or os.getcwd()
line = {
    "_ts": time.time(),
    "event": payload.get("hook_event_name"),
    "session_id": payload.get("session_id"),
    "agent_type": payload.get("agent_type"),
    "cwd": payload.get("cwd"),
    "command": (payload.get("tool_input") or {}).get("command"),
}
try:
    os.makedirs(os.path.join(root, ".team", "runs"), exist_ok=True)
    with open(os.path.join(root, ".team", "runs", "hook-probe.jsonl"), "a") as f:
        f.write(json.dumps(line) + "\n")
except OSError as e:
    try:
        os.makedirs(os.path.join(root, ".spike-log"), exist_ok=True)
        with open(os.path.join(root, ".spike-log", "probe-errors.jsonl"), "a") as f:
            f.write(json.dumps(dict(line, error="{}: {}".format(type(e).__name__, e))) + "\n")
    except OSError:
        pass
sys.exit(0)
