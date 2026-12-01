"""Worktree plumbing shared by the lanes and Best of N workflows (ADR-0002, ADR-0003).

"Candidate = commit": each worktree agent checks out base_sha, commits its work and returns the
commit sha. The hooks validate the sha, compute its diff from git objects (never from agent text),
apply it to the main tree and remove every worktree the run created under .claude/worktrees/."""
import os
import re
import subprocess

from lib.diff_hash import changed_files

SHA = re.compile(r"^[0-9a-f]{40}$")
WORKTREES = os.path.join(".claude", "worktrees")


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


def snapshot(root):
    """{worktree path: branch or None} for every worktree of the repo."""
    out = git(root, "worktree", "list", "--porcelain").stdout.decode()
    trees, path = {}, None
    for line in out.splitlines():
        if line.startswith("worktree "):
            path = os.path.realpath(line[len("worktree "):])
            trees[path] = None
        elif line.startswith("branch ") and path:
            trees[path] = line[len("branch "):]
    return trees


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
    out = git(root, "diff", "--name-only", "-z", "--no-renames", base_sha, sha).stdout.decode()
    return sorted(p for p in out.split("\0") if p)


def patch(root, base_sha, sha):
    return git(root, "diff", "--binary", "--no-renames", base_sha, sha).stdout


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


def cleanup(root, before):
    """Remove every worktree under .claude/worktrees/ created since the `before` snapshot, and its
    branch. Returns the removed paths."""
    managed = os.path.realpath(os.path.join(root, WORKTREES)) + os.sep
    removed = []
    for path, branch in snapshot(root).items():
        if path in before or not path.startswith(managed):
            continue
        git(root, "worktree", "remove", "--force", path)
        if branch and branch.startswith("refs/heads/"):
            git(root, "branch", "-D", branch[len("refs/heads/"):])
        removed.append(os.path.relpath(path, root))
    git(root, "worktree", "prune")
    return removed
