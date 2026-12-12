#!/usr/bin/env python3
"""SessionStart: inject the routing rule, or warn when a parent session's run would be orphaned.

On startup, clear and compact it injects RULE, which tells the model to load the recommender skill
before multi-file, multi-option, review or risky work (ADR-0011). On fork and resume it keeps the logic below
(ADR-0008 §3b).

A fork gets a new session_id with no parent field, so its gates would silently fail open. This
hook resolves parent candidates in order (the --resume argument of an ancestor claude process,
the most recent other transcript in the same project dir, live runs with the same cwd) and, for
the first one with a live run, suggests run_ctl adopt. It never re-links on its own."""
import glob
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import run_state as rs  # noqa: E402

RULE = ("Before multi-file, multi-option or review work, or a risky or hard-to-undo change (data, migrations, "
        "deletions) even in one file, load the skill multi-agent-patterns:multi-agent-patterns. It only recommends "
        "a pattern or a single agent; never launch a pattern the user has not named.")


def ancestor_args(max_depth=8):
    """Command lines of this hook's ancestor processes, nearest first."""
    out, pid = [], os.getppid()
    for _ in range(max_depth):
        if pid <= 1:
            break
        try:
            res = subprocess.run(["ps", "-o", "ppid=,args=", "-p", str(pid)], capture_output=True, text=True)
        except OSError:
            break  # ps unavailable (e.g. sandboxed): the transcript and cwd fallbacks still apply
        line = res.stdout.strip()
        if not line:
            break
        ppid, _, args = line.partition(" ")
        out.append(args.strip())
        try:
            pid = int(ppid)
        except ValueError:
            break
    return out


def parent_candidates(payload, proc_args):
    sid = payload.get("session_id")
    seen = []

    def add(cand):
        if cand and cand != sid and cand not in seen:
            seen.append(cand)

    for args in proc_args:
        tokens = args.split()
        for i, tok in enumerate(tokens[:-1]):
            if tok == "--resume" and tokens[i + 1].endswith(".jsonl"):
                add(os.path.basename(tokens[i + 1])[:-6])
    transcript = payload.get("transcript_path") or ""
    if transcript:
        others = [p for p in glob.glob(os.path.join(os.path.dirname(transcript), "*.jsonl"))
                  if os.path.basename(p)[:-6] != sid]
        if others:
            add(os.path.basename(max(others, key=os.path.getmtime))[:-6])
    try:
        for cand, run in rs.active_runs(rs.project_root(payload)):
            if run.get("cwd") == payload.get("cwd"):
                add(cand)
    except rs.StateError:
        pass
    return seen


def main(proc_args=None):
    payload = rs.read_payload()
    if payload.get("source") in ("startup", "clear", "compact"):
        if rs.config().get("routing_hint", True):  # the user can turn it off in /config
            rs.emit_context("SessionStart", RULE)
        return
    if payload.get("source") not in ("fork", "resume") or not payload.get("session_id"):
        return
    root, sid = rs.project_root(payload), payload["session_id"]
    try:
        if rs.active_run(payload):
            return  # resume of the run's own session: nothing to do
    except rs.StateError:
        return
    for cand in parent_candidates(payload, ancestor_args() if proc_args is None else proc_args):
        try:
            run = rs.load_run(root, cand)
        except rs.StateError:
            continue
        if rs.is_live(run):
            rs.emit_context("SessionStart", (
                "This session ({}) was forked from session {}, which has an active multi-agent-patterns run "
                "(pattern '{}', run_id {}). Its hook gates do not apply to this session yet. If you are "
                "continuing that run, adopt it with: {}").format(
                    sid, cand, run.get("pattern"), run.get("run_id"),
                    rs.run_ctl_command(root, "adopt", "--session", sid, "--from", cand)))
            return


if __name__ == "__main__":
    main()
