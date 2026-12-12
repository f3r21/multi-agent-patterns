#!/usr/bin/env python3
"""PostToolUse(SendMessage), runs with lanes only (ADR-0002, amendment 2026-12-12): record each lane teammate the
lead has sent a shutdown request to, in run["shutdown_sent"]. on_stop.py uses it to make the lead end the run
instead of waiting for shutdown confirmations, which in a background session may never wake it (smoke test,
js-lanes and go-lanes). It never blocks; the write goes through run_state's lock. The only script for this event
and tool (one script per event, hooks/README.md)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import run_state as rs  # noqa: E402
from lib import lanes_end  # noqa: E402

payload = rs.read_payload()
run = rs.guarded_run(payload)
target = lanes_end.shutdown_target(run, payload.get("tool_input"))
if target is None:
    sys.exit(0)
try:
    rs.update(rs.project_root(payload), payload["session_id"], lambda r: lanes_end.note_shutdown(r, target))
except rs.StateError:
    pass  # bookkeeping only: never block a message on it
