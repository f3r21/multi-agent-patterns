#!/usr/bin/env python3
"""Run the pre-registered dogfooding protocol (docs/milestones/dogfooding.md).

    dogfood.py start  --repo PATH --pattern P1 --task "..." [--reason "..."] [--test-cmd "..."] [--replay SHA]
                      [--setup "..."] [--no-launch]
    dogfood.py blind  PAIR_ID [--no-push] [--a-output FILE --b-output FILE]
    dogfood.py judge  PAIR_ID --correct-a y|n --correct-b y|n --better A|B|tie --why "..." [--real N --false N]
    dogfood.py close  PAIR_ID [--keep A|B|none] [--not-counted "plugin bug: ..."]
    dogfood.py list
    dogfood.py report [--force]

Each arm runs in its own full clone of the repository ($DOGFOOD_WORK/<pair>/a and /b, default ~/dogfood), on a
branch named dogfood/<pair>/a or /b; which arm is A comes from a seeded shuffle, so the branch and session names
say nothing about the arm. Full clones, not worktrees: the plugin's hooks resolve a linked worktree to its main
checkout, so a pattern run inside a worktree would hash and gate the wrong tree. Your own checkout is never
touched. `start` launches both arms as background sessions (`claude --bg`, worktree isolation off, the plugin
turned off for SOLO), which you follow in `claude agents`. `blind` squashes each arm's work into one neutrally
named commit, pushes both branches to the repository's origin and prints GitHub compare links; the winning
branch becomes the real pull request and `close` deletes the other branch and both clones. P5 (review) is
compared to native /code-review: both review the same commit, their outputs are saved to files and passed to
`blind`, and nothing is pushed.

The log lives outside this public repository ($DOGFOOD_DIR, default ~/dogfood/log): task texts
come from private repos. Only `report`'s aggregate table is meant to be committed."""
import argparse
import datetime
import json
import os
import random
import shlex
import shutil
import subprocess
import sys
import tempfile

PLUGIN_ID = "multi-agent-patterns@f3r21-agents"
# A background session moves into its own worktree before editing unless isolation is off; the clone is the isolation.
_NO_ISOLATION = {"worktree": {"bgIsolation": "none"}}
PATTERN_SETTINGS = json.dumps(_NO_ISOLATION, separators=(",", ":"))
SOLO_SETTINGS = json.dumps(dict(_NO_ISOLATION, enabledPlugins={PLUGIN_ID: False}), separators=(",", ":"))
# Never part of an arm's result: the plugin's run state would unblind the pair (as in plugin/hooks/lib/diff_hash.py).
EXCLUDED = (".team", ".claude/worktrees")
# A super-team run copies its COORDINATOR.md to the root; left out unless the base already tracks one.
ROOT_FILES = ("COORDINATOR.md",)
# Pattern -> the typed command that starts it. P6 has no entry point: it is assessed inside P1, P2 and P7 pairs.
COMMANDS = {
    "P1": "/multi-agent-patterns:build-verify",
    "P2": "/multi-agent-patterns:parallel-lanes",
    "P3": "/multi-agent-patterns:best-of-n-pattern",
    "P4": "/multi-agent-patterns:council",
    "P5": "/multi-agent-patterns:review",
    "P7": "/multi-agent-patterns:super-team",
}
QUOTA = 5
WINDOW_DAYS = 21


class Error(Exception):
    pass


def log_dir():
    return os.environ.get("DOGFOOD_DIR") or os.path.expanduser("~/dogfood/log")


def work_dir():
    return os.environ.get("DOGFOOD_WORK") or os.path.expanduser("~/dogfood")


def pair_path(pair_id):
    return os.path.join(log_dir(), "pairs", pair_id, "pair.json")


def load(pair_id):
    try:
        with open(pair_path(pair_id)) as f:
            return json.load(f)
    except FileNotFoundError:
        raise Error("no pair {}".format(pair_id))


def save(pair):
    path = pair_path(pair["id"])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(pair, f, indent=2, sort_keys=True)
    os.replace(tmp, path)


def all_pairs():
    root = os.path.join(log_dir(), "pairs")
    return [load(p) for p in sorted(os.listdir(root))] if os.path.isdir(root) else []


def git(repo, *args, env=None):
    res = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True,
                         env=dict(os.environ, **(env or {})))
    if res.returncode != 0:
        raise Error("git {}: {}".format(" ".join(args), res.stderr.strip()))
    return res.stdout


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def order(pair_id):
    """Which arm is A: seeded by the pair id, so it is stable and not chosen by anyone."""
    return ["PATTERN", "SOLO"] if random.Random(pair_id).random() < 0.5 else ["SOLO", "PATTERN"]


def pathspec(tree, base):
    skip = list(EXCLUDED) + [f for f in ROOT_FILES
                             if subprocess.run(["git", "-C", tree, "cat-file", "-e", "{}:{}".format(base, f)],
                                               capture_output=True).returncode != 0]
    return ["--", "."] + [":(top,exclude){}".format(p) for p in skip]


def tree_diff(tree, base):
    """The tree's whole change against base, untracked files included, without touching its index."""
    with tempfile.TemporaryDirectory() as tmp:
        env = {"GIT_INDEX_FILE": os.path.join(tmp, "index")}
        git(tree, "read-tree", base, env=env)
        git(tree, "add", "-A", *pathspec(tree, base), env=env)
        return git(tree, "diff", "--cached", base, env=env)


def branch(pair_id, label):
    return "dogfood/{}/{}".format(pair_id, label.lower())


def arms(pair):
    """[(label, arm, clone)] in A/B order."""
    return [(label, arm, os.path.join(pair["work"], label.lower())) for label, arm in zip("AB", pair["order"])]


def squash(pair, label, clone):
    """One commit with a neutral message holds the arm's whole result, so the branch history cannot unblind it."""
    git(clone, "reset", "-q", "--soft", pair["base"])
    git(clone, "add", "-A", *pathspec(clone, pair["base"]))
    if git(clone, "diff", "--cached", "--name-only").strip():
        git(clone, "-c", "user.name=dogfood", "-c", "user.email=dogfood@localhost", "-c", "commit.gpgsign=false",
            "commit", "-q", "-m", pair["task"].splitlines()[0][:72])


def github_slug(url):
    for prefix in ("git@github.com:", "https://github.com/", "ssh://git@github.com/"):
        if url.startswith(prefix):
            slug = url[len(prefix):]
            return slug[:-4] if slug.endswith(".git") else slug
    return None


# --- commands -------------------------------------------------------------------------------------------------

def start(repo, pattern, task, reason="", test_cmd=None, replay=None, setup=None):
    if pattern not in COMMANDS:
        raise Error("pattern must be one of {}".format(", ".join(COMMANDS)))
    repo = os.path.realpath(repo)
    if git(repo, "status", "--porcelain").strip():
        raise Error("{} has uncommitted changes: both arms must start from the same commit".format(repo))
    base = git(repo, "rev-parse", (replay + "^") if replay else "HEAD").strip()
    head = git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
    try:
        origin = git(repo, "remote", "get-url", "origin").strip()
    except Error:
        origin = None
    if origin and not os.path.isabs(origin) and os.path.exists(os.path.join(repo, origin)):
        origin = os.path.realpath(os.path.join(repo, origin))  # a relative local remote, as seen from the clones
    pair_id = "{}-{}".format(datetime.date.today().isoformat(), base[:7])
    while os.path.exists(pair_path(pair_id)) or os.path.exists(os.path.join(work_dir(), pair_id)):
        pair_id += "x"
    pair = {"id": pair_id, "created": now(), "repo": repo, "base": base, "pattern": pattern, "task": task,
            "reason": reason, "test_cmd": test_cmd, "replay": replay, "origin": origin,
            "pr_base": None if replay or head == "HEAD" else head,
            "order": order(pair_id), "work": os.path.join(work_dir(), pair_id), "status": "running"}
    try:
        for label, _, clone in arms(pair):
            res = subprocess.run(["git", "clone", "-q", "--no-checkout", repo, clone], capture_output=True, text=True)
            if res.returncode != 0:
                raise Error("git clone: {}".format(res.stderr.strip()))
            git(clone, "switch", "-q", "-c", branch(pair_id, label), base)
            if origin:
                git(clone, "remote", "set-url", "origin", origin)
            if setup:
                res = subprocess.run(setup, shell=True, cwd=clone, capture_output=True, text=True)
                if res.returncode != 0:
                    raise Error("--setup failed in {}: {}".format(clone, (res.stdout + res.stderr)[-500:]))
    except Error:
        discard(pair)  # a pair that could not be set up leaves no clones behind
        raise
    save(pair)
    return pair


def commands(pair):
    """[(label, clone, argv)]: one background session per arm, named only by pair and label."""
    task = pair["task"]
    out = []
    for label, arm, clone in arms(pair):
        if arm == "PATTERN":
            settings = PATTERN_SETTINGS
            prompt = COMMANDS[pair["pattern"]] + " " + task
        else:
            settings = SOLO_SETTINGS
            prompt = ("/code-review " + task) if pair["pattern"] == "P5" else task
        name = "dogfood-{}-{}".format(pair["id"], label.lower())
        out.append((label, clone, ["claude", "--bg", "--name", name, "--settings", settings, prompt]))
    return out


def launch(pair):
    """Each clone is a new folder: `claude --bg` shows the workspace trust dialog first, so the terminal is passed
    through (captured output would make it fail with "Workspace not trusted")."""
    for label, clone, argv in commands(pair):
        if subprocess.run(argv, cwd=clone).returncode != 0:
            raise Error("could not launch arm {} (dogfood.py start --no-launch prints the commands)".format(label))


def discard(pair):
    """Remove a pair that never started: its clones and its log folder."""
    if os.path.isdir(pair["work"]):
        shutil.rmtree(pair["work"])
    shutil.rmtree(os.path.dirname(pair_path(pair["id"])), ignore_errors=True)


def holdout_tests(pair, tree):
    """Replay: bring the real commit's test files into the tree after the agents are done."""
    files = [f for f in git(pair["repo"], "diff", "--name-only", pair["base"], pair["replay"]).split() if "test" in f]
    if files:
        git(tree, "checkout", pair["replay"], "--", *files)
    return files


def run_tests(pair, tree):
    if not pair.get("test_cmd"):
        return None
    res = subprocess.run(pair["test_cmd"], shell=True, cwd=tree, capture_output=True, text=True)
    return {"exit": res.returncode, "tail": (res.stdout + res.stderr)[-2000:]}


def blind(pair_id, a_output=None, b_output=None, push=True):
    pair = load(pair_id)
    if pair["status"] != "running":
        raise Error("pair {} is {}, not running".format(pair_id, pair["status"]))
    folder = os.path.dirname(pair_path(pair_id))
    if pair["pattern"] == "P5":
        if not (a_output and b_output):
            raise Error("P5: pass --a-output and --b-output (the reviews of sessions -a and -b, saved as files)")
        outputs = {}
        for arm, path in zip(pair["order"], (a_output, b_output)):
            with open(path) as f:
                outputs[arm] = f.read()
    else:
        outputs, tests, links = {}, {}, {}
        for label, arm, clone in arms(pair):
            outputs[arm] = tree_diff(clone, pair["base"])
            squash(pair, label, clone)
        if push:
            if not pair.get("origin"):
                raise Error("{} has no origin remote: run blind with --no-push".format(pair["repo"]))
            for label, _, clone in arms(pair):
                git(clone, "push", "-q", "--force", "origin", "HEAD:refs/heads/" + branch(pair_id, label))
            slug = github_slug(pair["origin"])
            if slug:
                links = {label: "https://github.com/{}/compare/{}...{}".format(slug, pair["base"],
                                                                             branch(pair_id, label))
                         for label in "AB"}
            pair["pushed"] = True
        pair["links"] = links
        for _, arm, clone in arms(pair):
            if pair.get("replay"):
                pair["holdout"] = holdout_tests(pair, clone)
            tests[arm] = run_tests(pair, clone)
        pair["tests"] = tests
    for label, arm in zip("AB", pair["order"]):
        with open(os.path.join(folder, "{}.txt".format(label)), "w") as f:
            f.write(outputs[arm])
    pair["status"] = "blinded"
    pair["blinded"] = now()
    save(pair)
    return pair, folder


def judge(pair_id, correct_a, correct_b, better, why, real=None, false=None):
    pair = load(pair_id)
    if pair["status"] != "blinded":
        raise Error("pair {} is {}: run blind first, and judge only once".format(pair_id, pair["status"]))
    yn = {"y": True, "n": False}
    if correct_a not in yn or correct_b not in yn or better not in ("A", "B", "tie"):
        raise Error("--correct-a/--correct-b take y or n; --better takes A, B or tie")
    a, b = pair["order"]
    pair["judgment"] = {"correct": {a: yn[correct_a], b: yn[correct_b]},
                        "better": {"A": a, "B": b, "tie": "tie"}[better], "why": why, "at": now()}
    if real is not None or false is not None:
        pair["judgment"]["findings"] = {"real": real or 0, "false": false or 0}
    pair["status"] = "judged"
    save(pair)
    return pair


def winner_label(pair):
    """The label whose branch becomes the pull request: the arm that won the pair, none on a tie."""
    result = outcome(pair)
    if result == "tie":
        return None
    arm = "PATTERN" if result == "win" else "SOLO"
    return "AB"[pair["order"].index(arm)]


def close(pair_id, not_counted=None, keep=None):
    pair = load(pair_id)
    if pair["status"] != "judged" and not not_counted:
        raise Error("pair {} is {}: judge it first, or pass --not-counted with the reason".format(
            pair_id, pair["status"]))
    if keep is None:
        keep = winner_label(pair) if pair["status"] == "judged" else None
    elif keep == "none":
        keep = None
    if pair.get("pushed"):
        for label, _, clone in arms(pair):
            if label != keep:
                git(clone, "push", "-q", "origin", "--delete", branch(pair_id, label))
    for label, _, clone in arms(pair):
        if os.path.isdir(clone) and (pair.get("pushed") or pair["pattern"] == "P5" or label != keep):
            shutil.rmtree(clone)
    if os.path.isdir(pair.get("work", "")) and not os.listdir(pair["work"]):
        os.rmdir(pair["work"])
    pair["status"] = "not-counted" if not_counted else "closed"
    if not_counted:
        pair["not_counted"] = not_counted
    pair["kept"] = keep
    pair["closed"] = now()
    save(pair)
    return pair


def outcome(pair):
    """win, loss or tie for the pattern (protocol: preferred blind, or correct when SOLO was not)."""
    j = pair["judgment"]
    if j["correct"]["PATTERN"] and not j["correct"]["SOLO"]:
        return "win"
    if j["correct"]["SOLO"] and not j["correct"]["PATTERN"]:
        return "loss"
    return {"PATTERN": "win", "SOLO": "loss", "tie": "tie"}[j["better"]]


def decide(pattern, pairs):
    counted = [p for p in pairs if p["pattern"] == pattern and p["status"] == "closed"]
    results = [outcome(p) for p in counted]
    wins, losses, ties = results.count("win"), results.count("loss"), results.count("tie")
    solo_failed = any(r == "win" and not p["judgment"]["correct"]["SOLO"] for r, p in zip(results, counted))
    if len(counted) < QUOTA:
        verdict = "insufficient data"
    elif pattern == "P5":
        verdict = "opt-in, guide points to /code-review" if wins <= losses else "guide only"
    elif wins - losses >= 2 and solo_failed:
        verdict = "recommend for the task kinds it won"
    elif wins <= losses:
        verdict = "opt-in"
    else:
        verdict = "guide only"
    return {"pattern": pattern, "pairs": len(counted), "wins": wins, "losses": losses, "ties": ties,
            "verdict": verdict}


def window_closed(pairs, today=None):
    started = [p for p in pairs if p["status"] in ("closed", "judged", "blinded", "running")]
    if not started:
        return False
    first = min(datetime.datetime.fromisoformat(p["created"]).date() for p in started)
    full = all(sum(1 for p in pairs if p["pattern"] == k and p["status"] == "closed") >= QUOTA for k in COMMANDS)
    return full or (today or datetime.date.today()) >= first + datetime.timedelta(days=WINDOW_DAYS)


def report(force=False):
    pairs = all_pairs()
    if not window_closed(pairs) and not force:
        raise Error("the window is still open: the protocol forbids per-pattern totals before it closes "
                    "(--force only to check the tooling, never to look at results)")
    rows = [decide(k, pairs) for k in COMMANDS]
    lines = ["| Pattern | Pairs | Wins | Losses | Ties | Decision |", "|---|---|---|---|---|---|"]
    lines += ["| {pattern} | {pairs} | {wins} | {losses} | {ties} | {verdict} |".format(**r) for r in rows]
    skipped = sum(1 for p in pairs if p["status"] == "not-counted")
    return "\n".join(lines) + "\n\nNot counted (plugin bugs): {}\n".format(skipped)


# --- CLI ------------------------------------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(prog="dogfood.py", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start")
    s.add_argument("--repo", required=True)
    s.add_argument("--pattern", required=True, choices=sorted(COMMANDS))
    s.add_argument("--task", required=True)
    s.add_argument("--reason", default="")
    s.add_argument("--test-cmd")
    s.add_argument("--replay", help="commit to replay: both arms start at its parent; its test files are held out")
    s.add_argument("--setup", help="command run in each clone before the arms start (e.g. installing dependencies)")
    s.add_argument("--no-launch", action="store_true", help="print the two commands instead of launching them")
    b = sub.add_parser("blind")
    b.add_argument("pair_id")
    b.add_argument("--no-push", action="store_true", help="keep both branches local")
    b.add_argument("--a-output", help="P5: the review written by session -a, saved as a file")
    b.add_argument("--b-output", help="P5: the review written by session -b, saved as a file")
    j = sub.add_parser("judge")
    j.add_argument("pair_id")
    j.add_argument("--correct-a", required=True)
    j.add_argument("--correct-b", required=True)
    j.add_argument("--better", required=True)
    j.add_argument("--why", required=True)
    j.add_argument("--real", type=int)
    j.add_argument("--false", type=int)
    c = sub.add_parser("close")
    c.add_argument("pair_id")
    c.add_argument("--keep", choices=["A", "B", "none"], help="branch to keep (default: the pair's winner)")
    c.add_argument("--not-counted")
    sub.add_parser("list")
    r = sub.add_parser("report")
    r.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "start":
            pair = start(a.repo, a.pattern, a.task, a.reason, a.test_cmd, a.replay, a.setup)
            print("Pair {} started at {} in {}.".format(pair["id"], pair["base"][:7], pair["work"]))
            if a.no_launch:
                print("Launch both arms now:\n")
                for label, clone, argv in commands(pair):
                    print("{}:\n  cd {} && {}\n".format(label, shlex.quote(clone), shlex.join(argv)))
            else:
                try:
                    launch(pair)
                except Error:
                    discard(pair)  # never ran: no record and no clones are left behind
                    raise
                print("Both arms are running in the background as dogfood-{0}-a and dogfood-{0}-b. Follow them with "
                      "`claude agents`; attach to one only to answer it.".format(pair["id"]))
            if pair["pattern"] == "P5":
                print("P5: save each session's review to a file, then: dogfood.py blind {} --a-output FILE "
                      "--b-output FILE".format(pair["id"]))
            else:
                print("When both are done: dogfood.py blind {}".format(pair["id"]))
        elif a.cmd == "blind":
            pair, folder = blind(a.pair_id, a.a_output, a.b_output, push=not a.no_push)
            for label, link in sorted((pair.get("links") or {}).items()):
                print("{}: {}".format(label, link))
            print("Compare A and B ({0}/A.txt and {0}/B.txt hold the same diffs), then:\n  dogfood.py judge {1} "
                  "--correct-a y|n --correct-b y|n --better A|B|tie --why \"...\"".format(folder, a.pair_id))
            if pair["pattern"] == "P5":
                print("P5: --better names the review with more real findings that the other one missed; "
                      "--correct-* says whether each review is free of false blockers.")
            if any((pair.get("tests") or {}).values()):
                print("Tests ran on both arms; their results stay hidden until you judge.")
        elif a.cmd == "judge":
            pair = judge(a.pair_id, a.correct_a, a.correct_b, a.better, a.why, a.real, a.false)
            print("Recorded. A was {}, B was {}.".format(*pair["order"]))
            for arm, t in (pair.get("tests") or {}).items():
                if t:
                    print("{} tests: exit {}".format(arm, t["exit"]))
            win = winner_label(pair)
            if pair["pattern"] != "P5" and win and pair.get("pushed") and pair.get("pr_base"):
                print("Branch {} won. Open it as the pull request:".format(win))
                print("  gh pr create --repo {} --base {} --head {}".format(
                    github_slug(pair["origin"]) or pair["origin"], pair["pr_base"], branch(pair["id"], win)))
            elif pair["pattern"] != "P5" and win and pair.get("pr_base"):
                clone = os.path.join(pair["work"], win.lower())
                print("Branch {} won (kept local). Push it and open the pull request:".format(win))
                print("  git -C {} push -u origin {}".format(shlex.quote(clone), branch(pair["id"], win)))
                print("  gh pr create --repo {} --base {} --head {}".format(
                    github_slug(pair["origin"] or "") or pair["origin"], pair["pr_base"], branch(pair["id"], win)))
            elif pair["pattern"] != "P5" and not win:
                print("Tie: pick the branch to keep with close --keep A|B (or none).")
            print("Close it with: dogfood.py close {} (deletes the other branch and the clones)".format(a.pair_id))
        elif a.cmd == "close":
            pair = close(a.pair_id, a.not_counted, a.keep)
            print("Pair {} {}.".format(a.pair_id, pair["status"]) + (
                " Kept branch {}.".format(branch(pair["id"], pair["kept"])) if pair.get("kept") else ""))
        elif a.cmd == "list":
            for p in all_pairs():
                print("{id}  {pattern}  {status}".format(**p))
        else:
            print(report(a.force))
    except Error as e:
        print("dogfood: {}".format(e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
