#!/usr/bin/env python3
"""Pattern 6 (ADR-0006): every handoff inside a run carries <original_task> and <decisions>.
Pattern 2 (ADR-0002): a named spawn with a <lane_scope> block registers that lane's ownership,
and a scope that overlaps another lane is rejected. The hook writes owners, never the lane.

TaskCreated: checks task_description (TaskCreated has no creator, so it applies to every task).
PreToolUse(Agent): checks the spawn prompt, but only for handoffs: plugin agents
(subagent_type multi-agent-patterns:*) or named spawns (teammates). Utility subagents such as
Explore are exempt."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import ownership  # noqa: E402
from lib import run_state as rs  # noqa: E402
from lib import super_team  # noqa: E402

BLOCKS = ("<original_task>", "<decisions>")

payload = rs.read_payload()
run = rs.guarded_run(payload)
if run is None or run.get("pattern") in rs.EPHEMERAL:
    sys.exit(0)
if payload.get("hook_event_name") == "TaskCreated":
    text, what = payload.get("task_description") or "", "task description"
else:
    tool_input = payload.get("tool_input") or {}
    if not ((tool_input.get("subagent_type") or "").startswith(rs.PREFIX) or tool_input.get("name")):
        sys.exit(0)
    text, what = tool_input.get("prompt") or "", "agent prompt"
missing = [b for b in BLOCKS if b not in text]
if missing:
    rs.block("the {} lacks {}. Every handoff in a pattern run must include the user's request verbatim "
             "inside <original_task>...</original_task> and the choices already made inside "
             "<decisions>...</decisions> (Pattern 6).".format(what, " and ".join(missing)))
if super_team.active(run):
    problem = super_team.handoff_problem(run, text)
    if problem:
        rs.block("the {}: {}".format(what, problem))
if payload.get("hook_event_name") == "TaskCreated":
    if super_team.active(run) and super_team.IMPL in (payload.get("task_subject") or "") and payload.get("task_id"):
        # Register the [IMPL] task for the lanes' progress in COORDINATOR.md (lib/super_team.py).
        try:
            rs.update(rs.project_root(payload), payload["session_id"],
                      lambda r: super_team.note_impl_task(r, payload["task_id"]))
        except rs.StateError as e:
            rs.block(str(e))
    sys.exit(0)
name, scope = tool_input.get("name"), ownership.parse_scope(text)
if not name or scope is None:
    sys.exit(0)
if super_team.active(run):
    problem = super_team.lanes_problem(run, rs.run_setting(run, "max_rounds"))
    if problem:
        rs.block("lane {!r} not spawned: {}".format(name, problem))
if not scope or not all(ownership.valid_pattern(p) for p in scope):
    rs.block("the <lane_scope> of {!r} needs one repo-relative path or glob per line.".format(name))
root = rs.project_root(payload)
files = ownership.tracked_files(root)
for other, patterns in (run.get("owners") or {}).items():
    shared = ownership.overlap(scope, patterns, files) if other != name else []
    if shared:
        rs.block("the <lane_scope> of {!r} overlaps lane {!r}: {}. Lanes must own disjoint files; "
                 "reassign the scope.".format(name, other, ", ".join(shared[:5])))
try:
    rs.update(root, payload["session_id"], lambda r: r.update(owners=dict(r.get("owners") or {}, **{name: scope})))
except rs.StateError as e:
    rs.block(str(e))
