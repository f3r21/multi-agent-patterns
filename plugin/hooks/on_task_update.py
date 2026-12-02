#!/usr/bin/env python3
"""PreToolUse(TaskUpdate), super-team runs only (ADR-0007): when an [IMPL] task is given to a lane, record that
lane as the task's owner, so COORDINATOR.md can mark the lane completed even when the lead completes the task
(TaskCompleted names the completer, not the owner). It never blocks; the write goes through run_state's lock.
The only script for this event and tool (one script per event, hooks/README.md)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import run_state as rs  # noqa: E402
from lib import super_team  # noqa: E402

payload = rs.read_payload()
run = rs.guarded_run(payload)
tool_input = payload.get("tool_input") or {}
if not super_team.active(run) or not tool_input.get("owner") or not tool_input.get("taskId"):
    sys.exit(0)
try:
    rs.update(rs.project_root(payload), payload["session_id"],
              lambda r: super_team.assign_task(r, tool_input["taskId"], tool_input["owner"]))
except rs.StateError:
    pass  # recording an owner is bookkeeping: never block a task update on it
