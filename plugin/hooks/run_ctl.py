#!/usr/bin/env python3
"""Lead-side control of a pattern run (ADR-0008): end, adopt, status.

It has no subcommand that writes a verdict; only the on_verdict.py hook does. The hooks inject
the exact command, with this session's id, into the lead's context."""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import run_state as rs  # noqa: E402
from lib import best_of_n as bon  # noqa: E402
from lib import worktrees as wt  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(prog="run_ctl.py")
    parser.add_argument("--root", help="project root (default: $CLAUDE_PROJECT_DIR or the current dir)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_end = sub.add_parser("end", help="mark this session's run as ended")
    p_end.add_argument("--session", required=True)
    p_adopt = sub.add_parser("adopt", help="re-key a parent session's active run to this (forked) session")
    p_adopt.add_argument("--session", required=True)
    p_adopt.add_argument("--from", dest="parent", required=True)
    p_status = sub.add_parser("status", help="print this session's run state")
    p_status.add_argument("--session", required=True)
    args = parser.parse_args(argv)
    root = args.root or rs.project_root()
    try:
        if args.cmd == "end":
            run = rs.end(root, args.session)
            removed = wt.remove(root, wt.pending_worktrees(run, rs.WORKTREE_WORKFLOWS))
            rs.update(root, args.session, bon.abandon)
            print("Run ended for session {}.{}".format(
                args.session, " Removed {} worktree(s) of a launch that never reported.".format(len(removed)) if removed else ""))
        elif args.cmd == "adopt":
            run = rs.adopt(root, args.session, args.parent)
            print("Session {} adopted run {} from {}.".format(args.session, run["run_id"], args.parent))
        else:
            print(json.dumps(rs.load_run(root, args.session), indent=2, sort_keys=True))
    except rs.StateError as e:
        print("run_ctl: {}".format(e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
