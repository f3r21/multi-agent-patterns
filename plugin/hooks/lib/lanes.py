"""Pattern 2 fallback: the lanes workflow (ADR-0002, Decision 2).

launch_problem() runs at PreToolUse(Workflow): unique lane names, valid and pairwise disjoint
scopes, base_sha == HEAD and a clean main tree. The launch hook then creates one worktree per lane.
process() runs at the workflow's notification: it re-checks the main tree, commits each lane's
worktree, checks the commit against that lane's scope, applies the accepted lanes and removes the
worktrees. No agent text decides what is applied: the lane's worktree is known because the hook
created it, and its changes come from git."""
import re

from lib import ownership
from lib import worktrees as wt

NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
VERIFY_NOTE = ("Applied lanes are not verified: the diff changed, so any earlier PASS is stale. "
               "Launch multi-agent-patterns:verify on the combined diff before completing [IMPL] tasks.")


def owners_from_args(root, args):
    """(owners, problem). owners maps lane name -> scope patterns."""
    lanes = args.get("lanes")
    if not isinstance(lanes, list) or not lanes:
        return None, "args.lanes must be a non-empty list of {name, scope, task}"
    owners = {}
    for lane in lanes:
        if not isinstance(lane, dict):
            return None, "every lane must be an object {name, scope, task}"
        name, scope = lane.get("name"), lane.get("scope")
        if not isinstance(name, str) or not NAME.match(name):
            return None, "lane name {!r} must match {}".format(name, NAME.pattern)
        if name in owners:
            return None, "lane name {!r} is used twice".format(name)
        if not isinstance(scope, list) or not scope or not all(ownership.valid_pattern(p) for p in scope):
            return None, "lane {!r} needs a scope: a non-empty list of repo-relative paths or globs".format(name)
        if not isinstance(lane.get("task"), str) or not lane["task"].strip():
            return None, "lane {!r} needs a task".format(name)
        owners[name] = [ownership.normalize(p) for p in scope]
    files = ownership.tracked_files(root)
    names = list(owners)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            shared = ownership.overlap(owners[a], owners[b], files)
            if shared:
                return None, "lanes {!r} and {!r} overlap: {}".format(a, b, ", ".join(shared[:5]))
    return owners, None


def launch_problem(root, args):
    owners, problem = owners_from_args(root, args)
    return owners, problem or wt.launch_problem(root, args)


def summaries(result, lane_names):
    """Each lane's summary from the workflow result (informational only), keyed by lane name."""
    out = {}
    lanes = result.get("lanes") if isinstance(result, dict) else None
    for lane in lanes if isinstance(lanes, list) else []:
        if isinstance(lane, dict) and lane.get("name") in lane_names and isinstance(lane.get("summary"), str):
            out[lane["name"]] = lane["summary"]
    return out


def describe(name, entry):
    if entry["status"] == "applied":
        return "{}: applied".format(name)
    detail = entry.get("reason") or ", ".join(entry.get("outside") or [])
    return "{}: {}{}".format(name, entry["status"], " ({})".format(detail) if detail else "")


def process(root, run, pending, completed, result):
    """(record, message). Always removes the launch's worktrees, whatever the outcome."""
    base, owners = pending["base_sha"], run.get("owners") or {}
    trees = pending.get("worktrees") or {}
    notes = summaries(result, list(trees))
    record = {"base_sha": base, "lanes": {}, "applied": 0, "status": "done"}
    if not completed:
        record["status"] = "not_completed"
        message = None
    else:
        for name, rel in trees.items():
            sha, problem = wt.commit_worktree(root, rel, base)
            entry = {"commit_sha": sha, "summary": notes.get(name)}
            control = wt.control_paths(root, rel, base, sha if problem is None else None)
            if control:
                entry.update(status="invalid", reason="wrote control paths inside its worktree: {}".format(
                    ", ".join(control[:10])), control_paths=control)
            elif problem:
                entry.update(status="invalid", reason=problem)
            elif sha is None:
                entry.update(status="unchanged")
            else:
                files = wt.changed_paths(root, base, sha)
                outside = [f for f in files if not ownership.owns(owners.get(name, []), f)]
                entry.update(files=files, outside=outside, status="rejected" if outside else "accepted")
            record["lanes"][name] = entry
        problem = wt.tree_problem(root, base)
        if problem:
            record["status"] = "main_tree_modified"
            for name, entry in record["lanes"].items():
                if entry["status"] in ("accepted", "rejected"):
                    entry["patch"] = wt.save_patch(root, run["run_id"], name, base, entry["commit_sha"])
            message = ("Lanes: main tree modified during run ({}). Nothing applied; the lane patches are kept "
                       "in .team/runs/artifacts/{}/.".format(problem, run["run_id"]))
        else:
            for name, entry in record["lanes"].items():
                if entry["status"] != "accepted":
                    continue
                error = wt.apply(root, base, entry["commit_sha"])
                if error:
                    entry.update(status="conflict", reason=error,
                                 patch=wt.save_patch(root, run["run_id"], name, base, entry["commit_sha"]))
                else:
                    entry["status"] = "applied"
                    record["applied"] += 1
            message = "Lanes: {} of {} applied. {}.".format(
                record["applied"], len(trees), "; ".join(describe(n, e) for n, e in record["lanes"].items()))
            if record["applied"]:
                message += " " + VERIFY_NOTE
    record["removed_worktrees"] = wt.remove(root, list(trees.values()))
    return record, message
