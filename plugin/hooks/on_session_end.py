#!/usr/bin/env python3
"""SessionEnd: end this session's active run and remove the worktrees of a worktree workflow that never
reported, and write the COORDINATOR.md of a super-team run (ADR-0007). It does not fire on a crash or kill; the TTL is the backstop, and a later launch with the same
base_sha is refused, naming the stale worktree, until it is removed."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import run_state as rs  # noqa: E402
from lib import best_of_n as bon  # noqa: E402
from lib import worktrees as wt  # noqa: E402
from lib import coordinator, super_team  # noqa: E402
from lib.diff_hash import diff_hash  # noqa: E402

payload = rs.read_payload()
try:
    if payload.get("session_id") and rs.active_run(payload):
        run = rs.end(rs.project_root(payload), payload["session_id"])
        wt.remove(rs.project_root(payload), wt.pending_worktrees(run, rs.WORKTREE_WORKFLOWS))
        run = rs.update(rs.project_root(payload), payload["session_id"], bon.abandon)
        if super_team.active(run):
            root = rs.project_root(payload)
            coordinator.write(root, run, diff_hash(root, super_team.diff_base(run)), rs.run_setting(run, "max_rounds"))
except rs.StateError:
    pass  # the session is ending; nothing left to gate
