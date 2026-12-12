#!/usr/bin/env python3
"""Stop: in a run with team lanes, refuse the lead's stop once every lane has been sent its shutdown request and
the run is still open, and give it the exact run_ctl end command (lib/lanes_end.py, ADR-0002 amendment
2026-12-12). A no-op outside such a run, and never twice in a row (stop_hook_active), so it cannot loop."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import run_state as rs  # noqa: E402
from lib import lanes_end  # noqa: E402

payload = rs.read_payload()
run = rs.guarded_run(payload)
if run:
    root = rs.project_root(payload)
    problem = lanes_end.stop_problem(run, payload, rs.run_ctl_command(root, "end", "--session", payload["session_id"]))
    if problem:
        rs.block(problem)
sys.exit(0)
