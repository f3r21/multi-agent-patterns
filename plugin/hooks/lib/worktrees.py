"""Worktree plumbing shared by the worktree workflows (lanes, ADR-0002; Best of N, ADR-0003).

The hook, not the agents, owns every git write:
- At launch (PreToolUse(Workflow)) it creates one worktree per lane, detached at base_sha, at a path
  the workflow can compute from its args: .claude/worktrees/map-<base_sha[:12]>-<name>.
- Agents only edit files inside their worktree.
- At the notification the hook commits each worktree (minus generated artifacts), checks and applies
  the commits, and removes exactly the worktrees it created.
Claude Code's own `isolation: worktree` is not used: the plugin eval harness disables it."""
import fnmatch
import hashlib
import os
import re
import shutil
import subprocess

from lib.diff_hash import ALWAYS, ROOT_FILES, _excluded, _pathspec, _patterns, changed_files

SHA = re.compile(r"^[0-9a-f]{40}$")
WORKTREES = os.path.join(".claude", "worktrees")
PREFIX = "map-"
COMMITTER = ["-c", "user.name=multi-agent-patterns", "-c", "user.email=multi-agent-patterns@localhost",
             "-c", "commit.gpgsign=false"]


def git(root, *args, stdin=None):
    return subprocess.run(["git", *args], cwd=root, capture_output=True, input=stdin)


def head(root):
    res = git(root, "rev-parse", "HEAD")
    return res.stdout.decode().strip() if res.returncode == 0 else None


def tree_problem(root, base_sha):
    """None if the main tree is clean and HEAD is base_sha; otherwise the reason."""
    current = head(root)
    if current != base_sha:
        return "HEAD is {} but the run's base_sha is {}".format((current or "none")[:12], str(base_sha)[:12])
    changed = changed_files(root)
    if changed:
        return "uncommitted changes in the main tree: {}".format(", ".join(changed[:10]))
    return None


def launch_problem(root, args):
    """Reason to refuse a worktree workflow launch, or None."""
    base = args.get("base_sha")
    if not isinstance(base, str) or not SHA.match(base):
        return "args.base_sha must be the full 40-character sha of HEAD (git rev-parse HEAD)"
    problem = tree_problem(root, base)
    if problem:
        return problem + ". Commit or stash first, then pass the new HEAD as base_sha."
    return None


def worktree_path(base_sha, name):
    """Repo-relative path of a lane's worktree. plugin/workflows/*.js compute the same path."""
    return os.path.join(WORKTREES, "{}{}-{}".format(PREFIX, base_sha[:12], name))


def remove(root, paths):
    """Remove the given repo-relative worktrees (whatever state they are in). Returns those removed."""
    removed = []
    for rel in paths:
        full = os.path.join(root, rel)
        git(root, "worktree", "remove", "--force", "--force", full)
        if os.path.isdir(full):
            shutil.rmtree(full, ignore_errors=True)
        removed.append(rel)
    git(root, "worktree", "prune")
    return removed


def exists_problem(root, rel):
    if os.path.exists(os.path.join(root, rel)):
        return ("{} already exists: a run with this base_sha is still open or crashed. Finish it or "
                "end it with run_ctl end; for a crashed run, remove it with "
                "`git worktree remove --force {}`".format(rel, rel))
    return None


def add(root, rel, sha):
    """None, or the reason a detached worktree at sha could not be created at rel (an existing path
    is refused). On failure nothing is left at rel."""
    problem = exists_problem(root, rel)
    if problem:
        return problem
    res = git(root, "worktree", "add", "--detach", rel, sha)
    if res.returncode != 0:
        remove(root, [rel])
        return "could not create the worktree {}: {}".format(rel, res.stderr.decode().strip()[:300])
    return None


def create(root, base_sha, names):
    """({name: path}, problem). Creates one detached worktree per name; all or nothing."""
    created = {}
    for name in names:
        rel = worktree_path(base_sha, name)
        problem = add(root, rel, base_sha)
        if problem:
            remove(root, list(created.values()))
            return None, problem
        created[name] = rel
    return created, None


def commit_worktree(root, rel, base_sha):
    """(sha, problem): commit everything in the worktree except generated artifacts (hash_exclude).
    sha is None when the lane changed nothing."""
    path = os.path.join(root, rel)
    if not os.path.isdir(path):
        return None, "worktree {} is missing".format(rel)
    git(path, "add", "-A", "--", ".", *_pathspec(*_patterns()))
    if git(path, "diff", "--cached", "--quiet").returncode != 0:
        res = git(path, *COMMITTER, "commit", "-q", "--no-verify", "-m", "lane work")
        if res.returncode != 0:
            return None, "could not commit the worktree: {}".format(res.stderr.decode().strip()[:300])
    sha = head(path)
    if sha == base_sha:
        return None, None
    return sha, commit_problem(root, base_sha, sha)


def control_paths(root, rel, base_sha, sha=None):
    """Paths under .team/ or .claude/, or a root COORDINATOR.md (ROOT_FILES), that the agent wrote inside its worktree: uncommitted (ignored
    files included) or in commits since base_sha. The hook's own commit leaves these paths out, so
    without this check they would be dropped silently; a worker that writes them is rejected instead."""
    path = os.path.join(root, rel)
    out = git(path, "status", "--porcelain=v1", "-z", "--ignored=traditional", "--untracked-files=all",
              "--", *ALWAYS, *[":(literal){}".format(f) for f in ROOT_FILES]).stdout.decode()
    found = set()
    entries, i = out.split("\0"), 0
    while i < len(entries):
        entry = entries[i]
        i += 1
        if len(entry) < 4:
            continue
        if entry[0] in "RC":
            i += 1
        found.add(entry[3:])
    if sha:
        names = git(root, "diff", "--name-only", "-z", "--no-renames", base_sha, sha).stdout.decode()
        found.update(p for p in names.split("\0") if p and (p.split("/")[0] in ALWAYS or p in ROOT_FILES))
    return sorted(found)


def commit_problem(root, base_sha, sha):
    """None if sha is a commit that descends from base_sha; otherwise the reason."""
    if not isinstance(sha, str) or not SHA.match(sha):
        return "not a full commit sha"
    if git(root, "cat-file", "-e", sha + "^{commit}").returncode != 0:
        return "commit not found in the repository"
    if git(root, "merge-base", "--is-ancestor", base_sha, sha).returncode != 0:
        return "commit does not descend from base_sha"
    return None


def changed_paths(root, base_sha, sha):
    """Files the commit changes vs base, without generated artifacts (hash_exclude)."""
    dirs, files = _patterns()
    out = git(root, "diff", "--name-only", "-z", "--no-renames", base_sha, sha).stdout.decode()
    return sorted(p for p in out.split("\0") if p and not _excluded(p, dirs, files))


def patch(root, base_sha, sha):
    return git(root, "diff", "--binary", "--no-renames", base_sha, sha, "--", ".", *_pathspec(*_patterns())).stdout


def apply(root, base_sha, sha):
    """Apply base..sha to the main tree's working files. Atomic: on failure nothing changes."""
    diff = patch(root, base_sha, sha)
    if not diff:
        return None
    res = git(root, "apply", "--whitespace=nowarn", "-", stdin=diff)
    return None if res.returncode == 0 else (res.stderr.decode().strip() or "git apply failed")


def save_patch(root, run_id, name, base_sha, sha):
    """Keep a patch that was not applied, under .team/runs/artifacts/<run_id>/. Returns its repo path."""
    rel = os.path.join(".team", "runs", "artifacts", run_id, "{}.patch".format(name))
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(patch(root, base_sha, sha))
    return rel


def pending_worktrees(run, kinds):
    """Repo-relative worktrees recorded by launches that never reported (pending_<kind>)."""
    paths = []
    for kind in kinds:
        paths += list(((run or {}).get("pending_" + kind) or {}).get("worktrees", {}).values())
    return paths


def _generated(path):
    """True for a generated artifact (hash_exclude). Unlike _excluded, .team/ and .claude/ count as
    real changes: evaluation copies and case files must stay exactly as the hook made them."""
    dirs, files = _patterns()
    dirs = [d for d in dirs if d not in ALWAYS]
    parts = path.rstrip("/").split("/")
    return any(p in dirs for p in parts[:-1]) or parts[-1] in dirs or any(fnmatch.fnmatch(parts[-1], f) for f in files)


def copy_problem(root, rel, sha):
    """None if the worktree at rel is still exactly commit sha: HEAD unchanged and no tracked, untracked
    or ignored change except generated artifacts (hash_exclude). Otherwise the reason."""
    path = os.path.join(root, rel)
    if not os.path.isdir(path):
        return "{} is missing".format(rel)
    current = head(path)
    if current != sha:
        return "{} HEAD is {}, not {}".format(rel, (current or "none")[:12], sha[:12])
    out = git(path, "status", "--porcelain=v1", "-z", "--ignored=traditional", "--untracked-files=all").stdout.decode()
    changed, entries, i = [], out.split("\0"), 0
    while i < len(entries):
        entry = entries[i]
        i += 1
        if len(entry) < 4:
            continue
        if entry[0] in "RC":
            i += 1
        if not _generated(entry[3:]):
            changed.append(entry[3:])
    if changed:
        return "{} was modified: {}".format(rel, ", ".join(sorted(changed)[:10]))
    return None


def dir_hash(root, rel):
    """sha256 over the relative paths and bytes of the files below rel, without generated artifacts.
    Symlinks are hashed by their target, never followed."""
    base = os.path.join(root, rel)
    h = hashlib.sha256()
    found = []
    for d, subdirs, files in os.walk(base):
        subdirs.sort()
        for name in files + [s for s in subdirs if os.path.islink(os.path.join(d, s))]:
            found.append(os.path.relpath(os.path.join(d, name), base).replace(os.sep, "/"))
    for name in sorted(set(found)):
        if _generated(name):
            continue
        full = os.path.join(base, name)
        h.update(name.encode() + b"\0")
        if os.path.islink(full):
            h.update(b"link:" + os.readlink(full).encode())
        else:
            with open(full, "rb") as f:
                h.update(f.read())
        h.update(b"\0")
    return h.hexdigest()


def lines_changed(root, base_sha, sha):
    """Added plus deleted lines of base..sha, without generated artifacts (a binary file counts 1)."""
    out = git(root, "diff", "--numstat", "--no-renames", base_sha, sha, "--", ".", *_pathspec(*_patterns())).stdout.decode()
    total = 0
    for line in out.splitlines():
        added, deleted = line.split("\t")[:2]
        total += (int(added) + int(deleted)) if added.isdigit() and deleted.isdigit() else 1
    return total
