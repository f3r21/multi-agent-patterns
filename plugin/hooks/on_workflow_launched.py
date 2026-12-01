#!/usr/bin/env python3
"""PostToolUse(Workflow): add the launch ids to pending_verify (ADR-0001). No result arrives here."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import run_state as rs  # noqa: E402

payload = rs.read_payload()
run = rs.guarded_run(payload)
pending = (run or {}).get("pending_verify")
if not pending or pending.get("tool_use_id") != payload.get("tool_use_id"):
    sys.exit(0)
resp = payload.get("tool_response") or {}
try:
    rs.update(rs.project_root(payload), payload["session_id"], lambda r: r["pending_verify"].update(
        task_id=resp.get("taskId"), wf_run_id=resp.get("runId"), transcript_dir=resp.get("transcriptDir")))
except rs.StateError as e:
    rs.block(str(e))
