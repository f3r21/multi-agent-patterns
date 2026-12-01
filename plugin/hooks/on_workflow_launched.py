#!/usr/bin/env python3
"""PostToolUse(Workflow): add the launch ids to the matching pending_verify or pending_review
(ADR-0001, ADR-0005). No result arrives here."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import run_state as rs  # noqa: E402

payload = rs.read_payload()
run = rs.guarded_run(payload) or {}
tool_use_id = payload.get("tool_use_id")
key = next(("pending_" + k for k in rs.EPHEMERAL
            if tool_use_id and (run.get("pending_" + k) or {}).get("tool_use_id") == tool_use_id), None)
if key is None:
    sys.exit(0)
resp = payload.get("tool_response") or {}
try:
    rs.update(rs.project_root(payload), payload["session_id"], lambda r: r[key].update(
        task_id=resp.get("taskId"), wf_run_id=resp.get("runId"), transcript_dir=resp.get("transcriptDir")))
except rs.StateError as e:
    rs.block(str(e))
