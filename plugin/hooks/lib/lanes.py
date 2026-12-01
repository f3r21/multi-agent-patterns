"""Pattern 2 fallback: the lanes workflow (ADR-0002, Decision 2).

launch_problem() runs at PreToolUse(Workflow): unique lane names, valid and pairwise disjoint
scopes, base_sha == HEAD and a clean main tree. process() runs at the workflow's notification:
it re-checks the main tree, checks each lane's commit against that lane's scope, applies the
accepted lanes and removes every worktree the run created. Nothing here trusts agent text except
the commit sha, which is checked against git before use."""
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


def valid_result(result, lane_names):
    if not isinstance(result, dict) or not isinstance(result.get("lanes"), list):
        return False
    seen = set()
    for lane in result["lanes"]:
        if not (isinstance(lane, dict) and lane.get("name") in lane_names and lane["name"] not in seen
                and (lane.get("commit_sha") is None or isinstance(lane.get("commit_sha"), str))):
            return False
        seen.add(lane["name"])
    return True


def process(root, run, pending, result):
    """(record, message). Always removes the run's worktrees, whatever the outcome."""
    base, owners = pending["base_sha"], run.get("owners") or {}
    lane_names = pending.get("lanes") or []
    record = {"base_sha": base, "lanes": {}, "applied": 0, "status": "done"}
    if not valid_result(result, lane_names):
        record["status"] = "invalid_result"
        message = "Lanes result does not match the lanes schema. Nothing applied."
    else:
        reported = {lane["name"]: lane.get("commit_sha") for lane in result["lanes"]}
        seen_shas = set()
        for name in lane_names:
            sha = reported.get(name)
            entry = {"commit_sha": sha}
            problem = "no commit reported" if sha is None else wt.commit_problem(root, base, sha)
            if problem is None and sha in seen_shas:
                problem = "commit reported by another lane"
            if problem:
                entry.update(status="invalid", reason=problem)
            else:
                seen_shas.add(sha)
                files = wt.changed_paths(root, base, sha)
                outside = [f for f in files if not ownership.owns(owners.get(name, []), f)]
                entry.update(files=files, status="rejected" if outside else "accepted", outside=outside)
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
            message = "Lanes: {} of {} applied. {}".format(record["applied"], len(lane_names), "; ".join(
                "{}: {}{}".format(n, e["status"], " ({})".format(e.get("reason") or ", ".join(e.get("outside") or []))
                                  if e["status"] not in ("applied",) else "")
                for n, e in record["lanes"].items()))
            if record["applied"]:
                message += " " + VERIFY_NOTE
    record["removed_worktrees"] = wt.cleanup(root, set(pending.get("worktrees_before") or []))
    return record, message
