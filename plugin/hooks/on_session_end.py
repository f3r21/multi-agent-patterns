#!/usr/bin/env python3
"""SessionEnd: end this session's active run. It does not fire on a crash or kill; the TTL is the backstop."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import run_state as rs  # noqa: E402

payload = rs.read_payload()
try:
    if payload.get("session_id") and rs.active_run(payload):
        rs.end(rs.project_root(payload), payload["session_id"])
except rs.StateError:
    pass  # the session is ending; nothing left to gate
