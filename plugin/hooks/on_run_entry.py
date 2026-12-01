#!/usr/bin/env python3
"""Start a pattern run (ADR-0008 §2) and capture the diff hash before /verify runs (ADR-0001).

Events: UserPromptExpansion (typed plugin command) and PreToolUse on Skill|Workflow (model call).
Only names with the multi-agent-patterns: prefix count; everything else exits 0 untouched."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import run_state as rs  # noqa: E402
from lib.diff_hash import diff_hash  # noqa: E402

payload = rs.read_payload()
event = payload.get("hook_event_name")
if event == "UserPromptExpansion":
    if payload.get("command_source") != "plugin":
        sys.exit(0)
    name = payload.get("command_name") or ""
else:
    tool_input = payload.get("tool_input") or {}
    name = (tool_input.get("skill") if payload.get("tool_name") == "Skill" else tool_input.get("name")) or ""
if not name.startswith(rs.PREFIX):
    sys.exit(0)
short = name[len(rs.PREFIX):]
# A typed /verify cannot bind a tool_use_id, so only the Workflow tool call opens a verify run.
if short == rs.EPHEMERAL and event == "UserPromptExpansion":
    sys.exit(0)

root, sid = rs.project_root(payload), payload.get("session_id")
run = rs.guarded_run(payload)
notes = []
try:
    if run is None:
        rs.start(root, sid, short, payload.get("cwd"))
        if short != rs.EPHEMERAL:
            notes.append(
                "Pattern run '{}' started (run_id {}). Hook gates are active for this session. "
                "When the pattern is done, end the run with: {}".format(
                    short, sid, rs.run_ctl_command("end", "--session", sid)))
    elif run.get("pattern") == rs.EPHEMERAL and short != rs.EPHEMERAL:
        # A real pattern takes over an ephemeral verify run.
        rs.update(root, sid, lambda r: r.update(pattern=short))
    if short == rs.EPHEMERAL and event == "PreToolUse":
        sha = diff_hash(root)
        rs.update(root, sid, lambda r: r.update(pending_verify={
            "tool_use_id": payload.get("tool_use_id"), "diff_sha": sha}))
except rs.StateError as e:
    rs.block(str(e))
if notes:
    rs.emit_context(event, " ".join(notes))
