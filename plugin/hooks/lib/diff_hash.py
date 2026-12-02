"""sha256 of the current source changes: tracked diff vs HEAD plus untracked files.

Ported from prototypes/teams-lab/hooks/diff_hash.py. Always ignored: .team/ (run state) and
.claude/ (settings, worktrees; see the ADR-0008 hardening note), and the COORDINATOR.md that a
super-team run copies to the root when it ends (ADR-0007; that exact path only). Also ignored: generated artifacts
listed in config.json "hash_exclude" ("name/" = a directory at any depth, anything else = a file
name glob at any depth). Running the tests must not change the hash (ADR-0001), but a new source
file from the builder must, so untracked files are NOT ignored wholesale."""
import fnmatch
import hashlib
import os
import subprocess

from lib import run_state

ALWAYS = (".team", ".claude")
ROOT_FILES = ("COORDINATOR.md",)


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
    specs += [":(exclude,literal){}".format(f) for f in ROOT_FILES]
    specs += [":(exclude,glob)**/{}/**".format(d) for d in dirs if d not in ALWAYS]
    specs += [":(exclude,glob)**/{}".format(f) for f in files]
    return specs


def _excluded(path, dirs, files):
    parts = path.split("/")
    if parts[0] in ALWAYS or path in ROOT_FILES or any(p in dirs for p in parts[:-1]):
        return True
    return any(fnmatch.fnmatch(parts[-1], f) for f in files)


def changed_files(root):
    """Paths changed in the working tree vs HEAD (tracked and untracked), with the same exclusions as
    the hash. Used by the ownership backstop and the clean-tree checks of the worktree patterns."""
    dirs, files = _patterns()
    out = _git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all").decode()
    entries = out.split("\0")
    changed, i = [], 0
    while i < len(entries):
        entry = entries[i]
        i += 1
        if len(entry) < 4:
            continue
        if entry[0] in "RC":
            i += 1  # the next entry is the rename/copy source
        path = entry[3:]
        if not _excluded(path, dirs, files):
            changed.append(path)
    return sorted(set(changed))


def diff_hash(root, base="HEAD"):
    """The hash of the change from `base` to the working tree. `base` is HEAD except in a super-team run,
    where it is the run's base_sha, so commits made between rounds stay in the hashed change (ADR-0007).
    A base other than HEAD is part of the hash."""
    dirs, files = _patterns()
    h = hashlib.sha256()
    if base != "HEAD":
        h.update("base:{}\0".format(base).encode())
    h.update(_git(root, "diff", base, "--", ".", *_pathspec(dirs, files)))
    for f in sorted(_git(root, "ls-files", "--others", "--exclude-standard").decode().splitlines()):
        if _excluded(f, dirs, files):
            continue
        h.update(f.encode())
        with open(os.path.join(root, f), "rb") as fh:
            h.update(fh.read())
    return h.hexdigest()
