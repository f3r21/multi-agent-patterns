"""sha256 of the current source changes: tracked diff vs HEAD plus untracked files.

Ported from prototypes/teams-lab/hooks/diff_hash.py. Always ignored: .team/ (run state) and
.claude/ (settings, worktrees; see the ADR-0008 hardening note). Also ignored: generated artifacts
listed in config.json "hash_exclude" ("name/" = a directory at any depth, anything else = a file
name glob at any depth). Running the tests must not change the hash (ADR-0001), but a new source
file from the builder must, so untracked files are NOT ignored wholesale."""
import fnmatch
import hashlib
import os
import subprocess

from lib import run_state

ALWAYS = (".team", ".claude")


def _git(root, *args):
    return subprocess.run(["git", *args], cwd=root, capture_output=True).stdout


def _patterns():
    dirs = list(ALWAYS)
    files = []
    for pat in run_state.config().get("hash_exclude", []):
        (dirs if pat.endswith("/") else files).append(pat.rstrip("/"))
    return dirs, files


def _pathspec(dirs, files):
    specs = [":(exclude,glob){}/**".format(d) for d in ALWAYS]
    specs += [":(exclude,glob)**/{}/**".format(d) for d in dirs if d not in ALWAYS]
    specs += [":(exclude,glob)**/{}".format(f) for f in files]
    return specs


def _excluded(path, dirs, files):
    parts = path.split("/")
    if parts[0] in ALWAYS or any(p in dirs for p in parts[:-1]):
        return True
    return any(fnmatch.fnmatch(parts[-1], f) for f in files)


def diff_hash(root):
    dirs, files = _patterns()
    h = hashlib.sha256()
    h.update(_git(root, "diff", "HEAD", "--", ".", *_pathspec(dirs, files)))
    for f in sorted(_git(root, "ls-files", "--others", "--exclude-standard").decode().splitlines()):
        if _excluded(f, dirs, files):
            continue
        h.update(f.encode())
        with open(os.path.join(root, f), "rb") as fh:
            h.update(fh.read())
    return h.hexdigest()
