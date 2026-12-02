"""Pattern 3: Best of N as two workflows with a hook checkpoint between them (ADR-0003).

best-of-n (Generate): launch_problem() runs at PreToolUse(Workflow); the launch hook then creates
one worktree per live candidate. process_generate() runs at its notification: it freezes each
candidate as a commit, writes the cases into a scratch directory, creates one evaluation copy per
candidate at its frozen sha and removes the candidate worktrees.

best-of-n-select (Evaluate + select): select_problem() refuses a launch whose args differ from the
hook's record. process_select() runs at its notification: it checks that every copy, the cases and
the main tree are intact, re-checks the winner against the per-case results, and applies the
winner's frozen commit, never a working tree."""
import hashlib
import json
import os
import re

from lib import worktrees as wt
from lib.diff_hash import ALWAYS

GEN = "best-of-n"
SEL = "best-of-n-select"
MODELS = ("opus", "sonnet", "haiku", "fable")
DEFAULT_MODELS = ["opus", "sonnet", "sonnet"]
MIN_CANDIDATES, MAX_CANDIDATES = 2, 6
MAX_CASES, MAX_CASE_BYTES = 16, 256 * 1024
CASE_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}$")
# The args best-of-n-select must receive, exactly as the hook recorded them.
SELECT_KEYS = ("original_task", "decisions", "base_sha", "seed", "test_command", "case_command",
               "candidates", "cases", "cases_source", "cases_sha")
VERIFY_NOTE = ("The applied winner is not verified: the diff changed, so any earlier PASS is stale. "
               "Launch multi-agent-patterns:verify on the diff before completing [IMPL] tasks.")


def cases_path(base_sha):
    return wt.worktree_path(base_sha, "cases")


def copy_path(base_sha, label):
    return wt.worktree_path(base_sha, "eval-" + label)


def _nonempty(value):
    return isinstance(value, str) and value.strip()


def hidden_problem(root, base_sha, rel):
    """None if rel may serve as a hidden test file; otherwise the reason. The hook reads only paths
    that pass this check: never an arbitrary path an agent names (hooks run outside the sandbox)."""
    if not _nonempty(rel) or os.path.isabs(rel):
        return "must be a repo-relative path"
    norm = os.path.normpath(rel)
    parts = norm.split(os.sep)
    if parts[0] in ("..", ".git") + ALWAYS:
        return "must not be outside the repo or under .git/, .team/ or .claude/"
    real_root = os.path.realpath(root)
    real = os.path.realpath(os.path.join(root, norm))
    if os.path.commonpath([real_root, real]) != real_root:
        return "resolves outside the repo"
    if os.path.relpath(real, real_root).split(os.sep)[0] in (".git",) + ALWAYS:
        return "resolves under .git/, .team/ or .claude/"
    if not os.path.isfile(real):
        return "is not a regular file"
    if os.path.getsize(real) > MAX_CASE_BYTES:
        return "is larger than {} bytes".format(MAX_CASE_BYTES)
    if not CASE_NAME.match(os.path.basename(norm)):
        return "file name must match {}".format(CASE_NAME.pattern)
    if wt.git(root, "ls-files", "--error-unmatch", "--", norm).returncode == 0:
        return "is tracked: candidates would see it in their worktree"
    if wt.git(root, "cat-file", "-e", "{}:{}".format(base_sha, norm)).returncode == 0:
        return "exists in base_sha: candidates would see it in their worktree"
    if wt.git(root, "check-ignore", "-q", "--", norm).returncode != 0:
        return "must be gitignored (the main tree has to stay clean)"
    return None


def launch_problem(root, args):
    """(plan, problem). plan = {live: {key: model}, planted: [{ref, sha}], hidden: [paths]}."""
    if not _nonempty(args.get("original_task")):
        return None, "args.original_task is required: the user request, verbatim"
    problem = wt.launch_problem(root, args)
    if problem:
        return None, problem
    base = args["base_sha"]
    if not isinstance(args.get("seed"), int) or isinstance(args.get("seed"), bool):
        return None, "args.seed must be an integer"
    if not _nonempty(args.get("test_command")):
        return None, "args.test_command is required: the command that runs the visible tests"
    if not _nonempty(args.get("case_command")) or "{case}" not in args["case_command"]:
        return None, "args.case_command is required and must contain {case} (the path of one case file)"
    if args.get("decisions") is not None and not isinstance(args.get("decisions"), str):
        return None, "args.decisions must be a string"
    models = args.get("models", DEFAULT_MODELS)
    if not isinstance(models, list) or not all(m in MODELS for m in models):
        return None, "args.models must be a list of {}".format(", ".join(MODELS))
    planted, seen = [], set()
    refs = args.get("extra_candidates", [])
    if not isinstance(refs, list) or not all(_nonempty(r) for r in refs):
        return None, "args.extra_candidates must be a list of git refs"
    for ref in refs:
        res = wt.git(root, "rev-parse", "--verify", "--quiet", "--end-of-options", ref + "^{commit}")
        sha = res.stdout.decode().strip()
        if res.returncode != 0 or not sha:
            return None, "extra candidate {!r} is not a commit".format(ref)
        problem = wt.commit_problem(root, base, sha)
        if problem or sha == base or sha in seen:
            return None, "extra candidate {!r}: {}".format(
                ref, problem or ("it is base_sha itself" if sha == base else "same commit as another candidate"))
        seen.add(sha)
        planted.append({"ref": ref, "sha": sha})
    total = len(models) + len(planted)
    if not MIN_CANDIDATES <= total <= MAX_CANDIDATES:
        return None, "Best of N needs {} to {} candidates in total, got {}".format(MIN_CANDIDATES, MAX_CANDIDATES, total)
    hidden = args.get("hidden_tests")
    if hidden is not None:
        if not isinstance(hidden, list) or not 1 <= len(hidden) <= MAX_CASES:
            return None, "args.hidden_tests must be a list of 1 to {} repo-relative files".format(MAX_CASES)
        names = set()
        for rel in hidden:
            problem = hidden_problem(root, base, rel)
            if problem:
                return None, "hidden test {!r} {}".format(rel, problem)
            name = os.path.basename(os.path.normpath(rel))
            if name in names:
                return None, "two hidden tests share the file name {!r}".format(name)
            names.add(name)
    return {"live": {"cand-{}".format(i): m for i, m in enumerate(models)}, "planted": planted,
            "hidden": [os.path.normpath(h) for h in hidden or []]}, None


def paths_problem(root, base_sha):
    """None unless a cases directory or evaluation copy for this base_sha is left from another run.
    Checked after the launch hook removed this run's own unreported worktrees."""
    for rel in [cases_path(base_sha)] + [os.path.join(wt.WORKTREES, n) for n in _listdir(root, wt.WORKTREES)
                                         if n.startswith(os.path.basename(copy_path(base_sha, "")))]:
        problem = wt.exists_problem(root, rel)
        if problem:
            return problem
    return None


def _listdir(root, rel):
    path = os.path.join(root, rel)
    return sorted(os.listdir(path)) if os.path.isdir(path) else []


def generate_pending(tool_use_id, args, plan, trees):
    return {"tool_use_id": tool_use_id, "base_sha": args["base_sha"], "worktrees": trees,
            "live": plan["live"], "planted": plan["planted"], "hidden_tests": plan["hidden"],
            "frozen": {"original_task": args["original_task"], "decisions": args.get("decisions") or "",
                       "seed": args["seed"], "test_command": args["test_command"],
                       "case_command": args["case_command"]}}


def labels(seed, run_id, count):
    """Opaque, seed-derived labels: never the candidate's index or model."""
    width = 6
    while True:
        out = ["c" + hashlib.sha256("{}:{}:{}".format(seed, run_id, i).encode()).hexdigest()[:width]
               for i in range(count)]
        if len(set(out)) == count:
            return out
        width += 2


def generated_cases(result):
    """(cases, problem): the case-writer's files from the workflow result, all valid or none."""
    cases = result.get("cases") if isinstance(result, dict) else None
    if not isinstance(cases, list) or not cases:
        return [], "the case-writer returned no cases"
    if len(cases) > MAX_CASES:
        return [], "the case-writer returned more than {} cases".format(MAX_CASES)
    out, names = [], set()
    for case in cases:
        if not (isinstance(case, dict) and isinstance(case.get("name"), str) and CASE_NAME.match(case["name"])
                and isinstance(case.get("content"), str)
                and len(case["content"].encode()) <= MAX_CASE_BYTES and case["name"] not in names):
            return [], "the case-writer returned an invalid case (bad or duplicate name, or too large)"
        names.add(case["name"])
        out.append((case["name"], case["content"].encode()))
    return out, None


def summaries(result):
    out = {}
    entries = result.get("candidates") if isinstance(result, dict) else None
    for entry in entries if isinstance(entries, list) else []:
        if isinstance(entry, dict) and isinstance(entry.get("index"), int) and isinstance(entry.get("summary"), str):
            out[entry["index"]] = entry["summary"]
    return out


def _source(model, i):
    return "model:{}#{}".format(model, i)


def process_generate(root, run, pending, completed, result):
    """(record, message, select_pending). Removes the candidate worktrees whatever the outcome."""
    base, trees = pending["base_sha"], pending.get("worktrees") or {}
    record = {"base_sha": base, "status": "not_completed", "candidates": {}, "invalid": []}
    select = None
    if not completed:
        message = "Best of N (generate) did not complete. Nothing applied; worktrees removed."
        record["removed_worktrees"] = wt.remove(root, list(trees.values()))
        return record, message, None
    notes = summaries(result)
    frozen = []  # (index, source, sha)
    for key, model in sorted(pending["live"].items(), key=lambda kv: int(kv[0].split("-")[1])):
        index = int(key.split("-")[1])
        sha, problem = wt.commit_worktree(root, trees[key], base)
        control = wt.control_paths(root, trees[key], base, sha if problem is None else None)
        source = _source(model, index)
        if control:
            record["invalid"].append({"source": source, "control_paths": control,
                                      "reason": "wrote control paths inside its worktree: " + ", ".join(control[:10])})
        elif problem:
            record["invalid"].append({"source": source, "reason": problem})
        elif sha is None:
            record["invalid"].append({"source": source, "reason": "changed nothing"})
        else:
            frozen.append((index, source, sha))
    offset = len(pending["live"])
    for j, planted in enumerate(pending.get("planted") or []):
        frozen.append((offset + j, "ref:" + planted["ref"], planted["sha"]))
    problem = wt.tree_problem(root, base)
    if problem:
        record["status"] = "main_tree_modified"
        record["patches"] = [wt.save_patch(root, run["run_id"], "candidate-{}".format(i), base, sha)
                             for i, _, sha in frozen]
        record["removed_worktrees"] = wt.remove(root, list(trees.values()))
        return record, ("Best of N: main tree modified during run ({}). Nothing applied; the candidate patches are "
                        "kept in .team/runs/artifacts/{}/.".format(problem, run["run_id"])), None
    if pending.get("hidden_tests"):
        cases, cases_source, case_note = [], "user", None
        for rel in pending["hidden_tests"]:
            problem = hidden_problem(root, base, rel)
            if problem:
                case_note = "hidden test {} {} at the checkpoint".format(rel, problem)
                cases = []
                break
            with open(os.path.join(root, rel), "rb") as f:
                cases.append((os.path.basename(rel), f.read()))
    else:
        cases_source = "generated"
        cases, case_note = generated_cases(result)
    cases_rel = cases_path(base)
    if not frozen:
        record["status"] = "no_candidates"
        message = "Best of N: no valid candidate ({}). Nothing applied.".format(
            "; ".join("{}: {}".format(e["source"], e["reason"]) for e in record["invalid"]) or "none")
        record["removed_worktrees"] = wt.remove(root, list(trees.values()))
        return record, message, None
    os.makedirs(os.path.join(root, cases_rel))
    for name, content in cases:
        with open(os.path.join(root, cases_rel, name), "wb") as f:
            f.write(content)
    names = labels(pending["frozen"]["seed"], run["run_id"], len(frozen))
    copies, entries = {}, []
    for label, (index, source, sha) in zip(names, frozen):
        rel = copy_path(base, label)
        problem = wt.add(root, rel, sha)
        if problem:
            wt.remove(root, list(trees.values()) + list(copies.values()) + [cases_rel])
            record["status"] = "copy_failed"
            return record, "Best of N: {}. Nothing applied; worktrees removed.".format(problem), None
        copies[label] = rel
        lines = wt.lines_changed(root, base, sha)
        record["candidates"][label] = {"source": source, "sha": sha, "lines": lines, "summary": notes.get(index)}
        entries.append({"label": label, "sha": sha, "lines": lines})
    record["removed_worktrees"] = wt.remove(root, list(trees.values()))
    entries.sort(key=lambda e: e["label"])
    select_args = dict(pending["frozen"], base_sha=base, candidates=entries, cases=sorted(n for n, _ in cases),
                       cases_source=cases_source, cases_sha=wt.dir_hash(root, cases_rel))
    record.update(status="awaiting_select", cases_source=cases_source, cases=select_args["cases"], case_note=case_note)
    select = {"tool_use_id": None, "args": select_args, "worktrees": dict(copies, cases=cases_rel)}
    message = ("Best of N: {} candidate(s) frozen as commits{}{}. Cases: {} ({}).{} Now launch "
               "multi-agent-patterns:best-of-n-select with the Workflow tool and exactly these args (the hook "
               "refuses any other): {}".format(
                   len(entries), ", {} invalid".format(len(record["invalid"])) if record["invalid"] else "",
                   "" if not record["invalid"] else " ({})".format(
                       "; ".join("{}".format(e["reason"]) for e in record["invalid"])),
                   len(cases), cases_source, " Note: {}.".format(case_note) if case_note else "",
                   json.dumps(select_args, sort_keys=True)))
    return record, message, select


def select_problem(run, args):
    pending = (run or {}).get("pending_" + SEL)
    if not pending:
        return "no Best of N run is waiting for selection: launch multi-agent-patterns:best-of-n first"
    if pending.get("tool_use_id"):
        return "best-of-n-select was already launched for this run; wait for its result or end the run"
    expected = pending["args"]
    wrong = [k for k in SELECT_KEYS if args.get(k) != expected.get(k)]
    extra = sorted(set(args) - set(SELECT_KEYS))
    if wrong or extra:
        return ("args differ from the hook's record ({}). Launch it with exactly the args the hook gave".format(
            ", ".join(wrong + ["unexpected " + k for k in extra])))
    return None


def score(args, result):
    """Eligibility, scores and the winners the rules allow, recomputed from the per-case results.
    A case missing from a candidate's results counts as failed. Generated cases that every candidate
    fails are suspect and left out; a user case never is."""
    by_label = {}
    entries = result.get("candidates") if isinstance(result, dict) else None
    for entry in entries if isinstance(entries, list) else []:
        if isinstance(entry, dict) and isinstance(entry.get("label"), str):
            by_label[entry["label"]] = entry
    labels_ = [c["label"] for c in args["candidates"]]
    passed = {}
    visible = {}
    for label in labels_:
        entry = by_label.get(label) or {}
        visible[label] = entry.get("visible_pass") is True
        cases = entry.get("cases") if isinstance(entry.get("cases"), dict) else {}
        passed[label] = {c for c in args["cases"] if cases.get(c) is True}
    suspect = []
    if args["cases_source"] == "generated":
        suspect = [c for c in args["cases"] if not any(c in passed[l] for l in labels_)]
    counted = [c for c in args["cases"] if c not in suspect]
    scores = {l: len(passed[l] - set(suspect)) for l in labels_}
    eligible = [l for l in labels_ if visible[l]]
    top = max((scores[l] for l in eligible), default=None)
    allowed = sorted(l for l in eligible if scores[l] == top)
    pairs = [(a, b) for i, a in enumerate(labels_) for b in labels_[i + 1:]]
    tie_rate = (sum(1 for a, b in pairs if scores[a] == scores[b]) / len(pairs)) if pairs else 0.0
    discriminating = sum(1 for c in counted if 0 < sum(1 for l in labels_ if c in passed[l]) < len(labels_))
    return {"visible": visible, "scores": scores, "eligible": eligible, "allowed": allowed,
            "suspect_cases": suspect, "tie_rate": round(tie_rate, 4), "discriminating_cases": discriminating,
            "counted_cases": len(counted)}


def _slug(text):
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-") or "none"


def write_artifact(root, run_id, record):
    """The record under a name that says the outcome, for eval graders that only see created paths."""
    rel = os.path.join(".team", "runs", "artifacts", run_id, "best-of-n.{}.winner-{}.json".format(
        record.get("decided_by") or record["status"], _slug(record.get("winner_source") or "none")))
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(record, f, indent=2, sort_keys=True)
    return rel


def process_select(root, run, pending, completed, result):
    """(record, message). Always removes the copies and the cases directory."""
    args, copies = pending["args"], pending.get("worktrees") or {}
    base = args["base_sha"]
    record = dict(run.get("best_of_n") or {})
    candidates = record.get("candidates") or {}
    record.update(status="not_completed", decided_by=None, winner=None, winner_source=None)
    if not completed:
        message = "Best of N (select) did not complete. Nothing applied; copies removed."
    else:
        problems = [p for p in (wt.copy_problem(root, copies[c["label"]], c["sha"]) for c in args["candidates"]) if p]
        if wt.dir_hash(root, copies["cases"]) != args["cases_sha"]:
            problems.append("the cases in {} were modified".format(copies["cases"]))
        tree = wt.tree_problem(root, base)
        if tree:
            problems.append("main tree modified during run ({})".format(tree))
        if problems:
            record.update(status="void", problems=problems, patches=[
                wt.save_patch(root, run["run_id"], c["label"], base, c["sha"]) for c in args["candidates"]])
            message = ("Best of N: selection void, nothing applied: {}. The candidate patches are kept in "
                       ".team/runs/artifacts/{}/.".format("; ".join(problems), run["run_id"]))
        else:
            facts = score(args, result)
            record.update({k: facts[k] for k in ("scores", "eligible", "suspect_cases", "tie_rate",
                                                 "discriminating_cases", "counted_cases")})
            if facts["discriminating_cases"] == 0:
                record["warning"] = "evaluator did not discriminate"
            winner = result.get("winner") if isinstance(result, dict) else None
            decided_by = result.get("decided_by") if isinstance(result, dict) else None
            allowed = facts["allowed"]
            # One top candidate is decided by the cases; a tie by the judge, or by changed lines if it failed.
            by_ok = decided_by == "cases" if len(allowed) == 1 else decided_by in ("judge", "lines")
            if not allowed and winner is None:
                record.update(status="no_winner", decided_by="none")
                message = "Best of N: no candidate passed the visible tests. Nothing applied."
            elif winner not in allowed or not by_ok:
                record.update(status="rejected", reported_winner=winner, reported_decided_by=decided_by)
                message = ("Best of N: the reported winner {!r} ({}) is not allowed by the per-case results "
                           "(allowed: {}). Nothing applied.".format(winner, decided_by, ", ".join(allowed) or "none"))
            else:
                sha = next(c["sha"] for c in args["candidates"] if c["label"] == winner)
                record.update(winner=winner, winner_source=candidates.get(winner, {}).get("source"), decided_by=decided_by)
                error = wt.apply(root, base, sha)
                if error:
                    record.update(status="conflict", reason=error,
                                  patch=wt.save_patch(root, run["run_id"], winner, base, sha))
                    message = "Best of N: winner {} did not apply ({}). Its patch is kept.".format(winner, error)
                else:
                    record["status"] = "applied"
                    # The selection is over, so naming the source no longer unblinds anyone.
                    message = "Best of N: winner {} ({}) applied (decided by {}; scores {}).{} {}".format(
                        winner, record["winner_source"], decided_by, json.dumps(facts["scores"], sort_keys=True),
                        " Warning: evaluator did not discriminate." if record.get("warning") else "", VERIFY_NOTE)
    record["removed_copies"] = wt.remove(root, list(copies.values()))
    record["artifact"] = write_artifact(root, run["run_id"], record)
    return record, message


def abandon(run):
    """Mark a Best of N run whose select never reported as incomplete, and drop its pending launches.
    The caller removes their worktrees first (wt.pending_worktrees)."""
    if run.get("pending_" + GEN) or run.get("pending_" + SEL):
        run["best_of_n"] = dict(run.get("best_of_n") or {}, status="incomplete")
        run["pending_" + GEN] = None
        run["pending_" + SEL] = None
    return run
