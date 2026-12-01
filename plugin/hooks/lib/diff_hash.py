"""sha256 of the current source changes: tracked diff vs HEAD plus untracked files.

Ported from prototypes/teams-lab/hooks/diff_hash.py. Control and config dirs are ignored
(.team/ holds run state, .claude/ holds settings and worktrees; see ADR-0008 for the M2
hardening note about .claude/)."""
import hashlib
import os
import subprocess

IGNORE = (".team", ".claude")


def _git(root, *args):
    return subprocess.run(["git", *args], cwd=root, capture_output=True).stdout


def diff_hash(root):
    h = hashlib.sha256()
    h.update(_git(root, "diff", "HEAD", "--", ".", *[":(exclude){}".format(p) for p in IGNORE]))
    for f in sorted(_git(root, "ls-files", "--others", "--exclude-standard").decode().splitlines()):
        if f.split("/", 1)[0] in IGNORE:
            continue
        h.update(f.encode())
        with open(os.path.join(root, f), "rb") as fh:
            h.update(fh.read())
    return h.hexdigest()
