#!/usr/bin/env python3
"""Pattern 6 (ADR-0006): every handoff inside a run carries <original_task> and <decisions>.

TaskCreated: checks task_description (TaskCreated has no creator, so it applies to every task).
PreToolUse(Agent): checks the spawn prompt, but only for handoffs: plugin agents
(subagent_type multi-agent-patterns:*) or named spawns (teammates). Utility subagents such as
Explore are exempt."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import run_state as rs  # noqa: E402

BLOCKS = ("<original_task>", "<decisions>")

payload = rs.read_payload()
run = rs.guarded_run(payload)
if run is None or run.get("pattern") == rs.EPHEMERAL:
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
