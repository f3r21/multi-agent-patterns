#!/usr/bin/env python3
"""Protect control files (ADR-0008 §6).

In every session (ADR-0011): Edit/Write/MultiEdit/NotebookEdit into .team/, and Bash mentioning .team, are
blocked for everyone, the lead included (in single-agent mode the lead is the builder and must not write its
own PASS; outside a run .team/ holds what the user's prompt named for the confirmation gate). The only
exception: the lead running this plugin's run_ctl.py [--root <root>] end|adopt|status|note as one plain command. This Bash
check is a heuristic; verdict integrity rests on the diff-hash recheck (ADR-0001).
During a run, also: Edit/Write/MultiEdit/NotebookEdit onto .claude/settings.json and
.claude/settings.local.json -> blocked for everyone (the sandbox's denyWrite covers Bash only; the
M2 sandbox spike showed the file tools go through permissions alone, which bypassPermissions skips).
Teammates may not run run_ctl at all.
The root COORDINATOR.md is blocked too: it is outside the diff hash (ADR-0007).
Pattern 2 (ADR-0002): a teammate that owns a lane may Edit/Write only inside its scope."""
import os
import re
import shlex
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import ownership  # noqa: E402
from lib import run_state as rs  # noqa: E402

SHELL_OPERATORS = re.compile(r"[;&|<>`\n]|\$\(")
SAFE_ARG = re.compile(r"^[\w.:/=-]+$")
SETTINGS = (os.path.join(".claude", "settings.json"), os.path.join(".claude", "settings.local.json"))
COORDINATOR = "COORDINATOR.md"  # outside the diff hash (lib/diff_hash.ROOT_FILES), so no other gate sees it


def is_lead_run_ctl(command, root):
    """One plain `python3 <this plugin>/hooks/run_ctl.py [--root <this project's root>] <sub> ...` command.
    --root is accepted only when it names the root the hooks use, so it cannot point run_ctl at a forged .team/."""
    if SHELL_OPERATORS.search(command):
        return False
    try:
        tokens = shlex.split(command)
    except ValueError:
        return False
    if not (len(tokens) >= 3
            and os.path.basename(tokens[0]) in ("python", "python3")
            and os.path.realpath(tokens[1]) == os.path.realpath(rs.RUN_CTL)):
        return False
    sub = 2
    if tokens[2] == "--root":
        if len(tokens) < 5 or os.path.realpath(tokens[3]) != os.path.realpath(root):
            return False
        sub = 4
    if tokens[sub] not in ("end", "adopt", "status", "note"):
        return False
    # A note's text is free (ADR-0007), as long as the whole command has no shell operator (checked above).
    free = {i + 1 for i, t in enumerate(tokens) if tokens[sub] == "note" and t == "--text"}
    return all(SAFE_ARG.match(t) for i, t in enumerate(tokens[sub + 1:], start=sub + 1) if i not in free)


def run_ctl_problem(command):
    """Why the lead's run_ctl command is not allowed: the chaining, or else its form. The message must name
    the real cause, not the caller (P1 run 2: a chained end was told "only the lead may")."""
    if SHELL_OPERATORS.search(command):
        return ("run run_ctl.py as its own Bash command, not chained with `;`, `&&` or `|`, redirected, or "
                "inside `$(...)`. Run it alone, then run the other command separately.")
    return ("run the exact run_ctl command the hook gave you: `python3 <plugin>/hooks/run_ctl.py --root "
            "<project root> end|adopt|status|note --session <id> ...`, as one plain command.")


payload = rs.read_payload()
root = rs.project_root(payload)
tool_input = payload.get("tool_input") or {}
teammate = bool(payload.get("agent_type"))
command = (tool_input.get("command") or "") if payload.get("tool_name") == "Bash" else ""
target = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
path = os.path.realpath(os.path.join(payload.get("cwd") or root, target)) if target else ""

# .team/ is protected in every session, before the run guard: outside a run it holds the record of what
# the user's prompt named, and a self-written one would pass the confirmation gate (ADR-0011, G8).
if command and re.search(r"\.team\b", command) and not ("run_ctl" in command and not teammate
                                                        and is_lead_run_ctl(command, root)):
    rs.block(".team/ holds the plugin's control files and is written only by hooks. "
             "Do not read or write it from Bash.")
if path:
    team = os.path.realpath(os.path.join(root, ".team"))
    if path == team or path.startswith(team + os.sep):
        rs.block("'{}' is a plugin control file. Run state and verdicts are written only by hooks.".format(target))

run = rs.guarded_run(payload)
if run is None:
    sys.exit(0)

if payload.get("tool_name") == "Bash":
    if "run_ctl" in command:
        if teammate:
            rs.block("only the lead may run run_ctl.py. Message the lead instead.")
        if is_lead_run_ctl(command, root):
            sys.exit(0)
        rs.block(run_ctl_problem(command))
    sys.exit(0)

if target:
    if path in (os.path.realpath(os.path.join(root, f)) for f in SETTINGS):
        rs.block("'{}' configures the hooks and the sandbox that govern this run; it cannot be edited during "
                 "a pattern run. End the run first.".format(target))
    if path == os.path.realpath(os.path.join(root, COORDINATOR)):
        rs.block("'{}' is written by the hooks when a super-team run ends (ADR-0007). Add answers and open "
                 "questions with run_ctl note instead.".format(target))
    scope = (run.get("owners") or {}).get(payload.get("agent_type") or "")
    real_root = os.path.realpath(root)
    if scope is not None and path.startswith(real_root + os.sep):
        rel = os.path.relpath(path, real_root)
        if not ownership.owns(scope, rel):
            rs.block("lane {!r} owns only {}; '{}' is outside its scope. Message the lead instead of "
                     "editing it.".format(payload["agent_type"], scope, rel))
