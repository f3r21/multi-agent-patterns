#!/usr/bin/env python3
"""Lead-side control of a pattern run (ADR-0008): end, adopt, status, and note (ADR-0007: the lead's
answers and open questions for COORDINATOR.md, kept only in a super-team run).

It has no subcommand that writes a verdict; only the on_verdict.py hook does. The hooks inject
the exact command, with this session's id, into the lead's context."""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import run_state as rs  # noqa: E402
from lib import best_of_n as bon  # noqa: E402
from lib import coordinator  # noqa: E402
from lib import super_team  # noqa: E402
from lib.diff_hash import diff_hash  # noqa: E402
from lib import worktrees as wt  # noqa: E402


def write_coordinator(root, run):
    return coordinator.write(root, run, diff_hash(root, super_team.diff_base(run)), rs.run_setting(run, "max_rounds"))


def coordinator_status(root, run):
    """The status COORDINATOR.md would have now, with its reasons, one per line."""
    state, reasons = coordinator.status(run, diff_hash(root, super_team.diff_base(run)), rs.run_setting(run, "max_rounds"))
    lines = ["COORDINATOR status: {}".format(state)]
    if coordinator.sandbox_line(run):
        lines.append(coordinator.sandbox_line(run))
    return "\n".join(lines + ["- {}".format(r) for r in reasons])


def add_note(run, kind, text):
    if not rs.is_live(run):
        raise rs.StateError("no active run for this session")
    problem = coordinator.note_problem(run, kind, text)
    if problem:
        raise rs.StateError("note not recorded: " + problem)
    run["notes"] = (run.get("notes") or []) + [{"kind": kind, "text": text}]


def main(argv=None):
    parser = argparse.ArgumentParser(prog="run_ctl.py")
    parser.add_argument("--root", help="project root; the commands the hooks give always pass it (default: $CLAUDE_PROJECT_DIR, "
                                       "else the current dir, which the lead's Bash cd moves)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_end = sub.add_parser("end", help="mark this session's run as ended")
    p_end.add_argument("--session", required=True)
    p_adopt = sub.add_parser("adopt", help="re-key a parent session's active run to this (forked) session")
    p_adopt.add_argument("--session", required=True)
    p_adopt.add_argument("--from", dest="parent", required=True)
    p_status = sub.add_parser("status", help="print this session's run state (in a super-team run, first the "
                                             "status COORDINATOR.md would have now)")
    p_status.add_argument("--session", required=True)
    p_note = sub.add_parser("note", help="add an answer or an open question to this super-team run's COORDINATOR.md")
    p_note.add_argument("--session", required=True)
    p_note.add_argument("--kind", required=True)
    p_note.add_argument("--text", required=True)
    args = parser.parse_args(argv)
    root = args.root or rs.project_root()
    try:
        if args.cmd == "end":
            run = rs.end(root, args.session)
            removed = wt.remove(root, wt.pending_worktrees(run, rs.WORKTREE_WORKFLOWS))
            run = rs.update(root, args.session, bon.abandon)
            print("Run ended for session {}.{}".format(
                args.session, " Removed {} worktree(s) of a launch that never reported.".format(len(removed)) if removed else ""))
            if super_team.active(run):
                path, text = write_coordinator(root, run)
                print("Wrote {}. Relay its status and open questions to the user:\n\n{}".format(path, text))
                if coordinator.sandbox_line(run):
                    print(coordinator.sandbox_line(run))
        elif args.cmd == "note":
            rs.update(root, args.session, lambda r: add_note(r, args.kind, args.text))
            print("Note recorded ({}).".format(args.kind))
        elif args.cmd == "adopt":
            run = rs.adopt(root, args.session, args.parent)
            print("Session {} adopted run {} from {}.".format(args.session, run["run_id"], args.parent))
        else:
            run = rs.load_run(root, args.session)
            if super_team.active(run):
                print(coordinator_status(root, run))
            print(json.dumps(run, indent=2, sort_keys=True))
    except rs.StateError as e:
        hint = ""
        if args.root is None and not os.path.exists(rs.run_path(root, args.session)):
            hint = (" (looked in {}; run the exact command the hook gave you, which passes --root)"
                    .format(rs.runs_dir(root)))
        print("run_ctl: {}{}".format(e, hint), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
