#!/usr/bin/env python3
"""Run the pre-registered dogfooding protocol (docs/milestones/dogfooding.md).

    dogfood.py start  --repo PATH --pattern P1 --task "..." [--reason "..."] [--test-cmd "..."] [--replay SHA]
    dogfood.py blind  PAIR_ID [--pattern-output FILE --solo-output FILE]
    dogfood.py judge  PAIR_ID --correct-a y|n --correct-b y|n --better A|B|tie --why "..." [--real N --false N]
    dogfood.py close  PAIR_ID [--not-counted "plugin bug: ..."]
    dogfood.py list
    dogfood.py report [--force]

PATTERN runs in the repository's own checkout: the plugin's hooks resolve linked worktrees to the main checkout,
so a pattern run inside a worktree would hash and gate the wrong tree. SOLO runs in a git worktree at the same
base commit, with the plugin turned off for that session. P5 (review) is compared to native /code-review: both
review the same checkout, and their outputs are saved to files and passed to `blind`.

The log lives outside this public repository ($DOGFOOD_DIR, default ~/.multi-agent-patterns/dogfood): task texts
come from private repos. Only `report`'s aggregate table is meant to be committed."""
import argparse
import datetime
import json
import os
import random
import shlex
import subprocess
import sys
import tempfile

PLUGIN_ID = "multi-agent-patterns@f3r21-agents"
SOLO_SETTINGS = json.dumps({"enabledPlugins": {PLUGIN_ID: False}}, separators=(",", ":"))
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
    return os.environ.get("DOGFOOD_DIR") or os.path.expanduser("~/.multi-agent-patterns/dogfood")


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


def tree_diff(tree, base):
    """The tree's whole change against base, untracked files included, without touching its index."""
    with tempfile.TemporaryDirectory() as tmp:
        env = {"GIT_INDEX_FILE": os.path.join(tmp, "index")}
        git(tree, "read-tree", base, env=env)
        git(tree, "add", "-A", env=env)
        return git(tree, "diff", "--cached", base, env=env)


# --- commands -------------------------------------------------------------------------------------------------

def start(repo, pattern, task, reason="", test_cmd=None, replay=None):
    if pattern not in COMMANDS:
        raise Error("pattern must be one of {}".format(", ".join(COMMANDS)))
    repo = os.path.realpath(repo)
    if git(repo, "status", "--porcelain").strip():
        raise Error("{} has uncommitted changes: both arms must start from the same commit".format(repo))
    if replay:
        base = git(repo, "rev-parse", replay + "^").strip()
        git(repo, "switch", "--detach", base)
    else:
        base = git(repo, "rev-parse", "HEAD").strip()
    pair_id = "{}-{}".format(datetime.date.today().isoformat(), base[:7])
    while os.path.exists(pair_path(pair_id)):
        pair_id += "x"
    solo = os.path.join(os.path.dirname(repo), "{}-solo-{}".format(os.path.basename(repo), pair_id))
    if pattern != "P5":
        git(repo, "worktree", "add", "--detach", solo, base)
    pair = {"id": pair_id, "created": now(), "repo": repo, "base": base, "pattern": pattern, "task": task,
            "reason": reason, "test_cmd": test_cmd, "replay": replay,
            "solo_tree": solo if pattern != "P5" else repo, "status": "running"}
    save(pair)
    return pair


def commands(pair):
    task = pair["task"]
    if pair["pattern"] == "P5":
        return [("PATTERN", pair["repo"], 'claude {}'.format(shlex.quote(COMMANDS["P5"]))),
                ("SOLO (/code-review)", pair["repo"],
                 "claude --settings {} {}".format(shlex.quote(SOLO_SETTINGS), shlex.quote("/code-review")))]
    return [("PATTERN", pair["repo"], "claude {}".format(shlex.quote(COMMANDS[pair["pattern"]] + " " + task))),
            ("SOLO", pair["solo_tree"], "claude --settings {} {}".format(shlex.quote(SOLO_SETTINGS), shlex.quote(task)))]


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


def blind(pair_id, pattern_output=None, solo_output=None):
    pair = load(pair_id)
    if pair["status"] != "running":
        raise Error("pair {} is {}, not running".format(pair_id, pair["status"]))
    if pair["pattern"] == "P5":
        if not (pattern_output and solo_output):
            raise Error("P5: pass --pattern-output and --solo-output (the two reviews, saved as files)")
        outputs = {}
        for arm, path in (("PATTERN", pattern_output), ("SOLO", solo_output)):
            with open(path) as f:
                outputs[arm] = f.read()
    else:
        trees = {"PATTERN": pair["repo"], "SOLO": pair["solo_tree"]}
        outputs = {arm: tree_diff(tree, pair["base"]) for arm, tree in trees.items()}
        tests = {}
        for arm, tree in trees.items():
            if pair.get("replay"):
                pair["holdout"] = holdout_tests(pair, tree)
            tests[arm] = run_tests(pair, tree)
        pair["tests"] = tests
    pair["order"] = order(pair_id)
    folder = os.path.dirname(pair_path(pair_id))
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


def close(pair_id, not_counted=None):
    pair = load(pair_id)
    if pair["status"] != "judged" and not not_counted:
        raise Error("pair {} is {}: judge it first, or pass --not-counted with the reason".format(
            pair_id, pair["status"]))
    if pair["solo_tree"] != pair["repo"] and os.path.isdir(pair["solo_tree"]):
        git(pair["repo"], "worktree", "remove", "--force", pair["solo_tree"])
    pair["status"] = "not-counted" if not_counted else "closed"
    if not_counted:
        pair["not_counted"] = not_counted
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
    b = sub.add_parser("blind")
    b.add_argument("pair_id")
    b.add_argument("--pattern-output")
    b.add_argument("--solo-output")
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
    c.add_argument("--not-counted")
    sub.add_parser("list")
    r = sub.add_parser("report")
    r.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "start":
            pair = start(a.repo, a.pattern, a.task, a.reason, a.test_cmd, a.replay)
            print("Pair {} started at {}. Run both arms now, in two terminals:\n".format(pair["id"], pair["base"][:7]))
            for arm, cwd, cmd in commands(pair):
                print("{}:\n  cd {} && {}\n".format(arm, shlex.quote(cwd), cmd))
            print("When both are done: dogfood.py blind {}".format(pair["id"]))
        elif a.cmd == "blind":
            pair, folder = blind(a.pair_id, a.pattern_output, a.solo_output)
            print("Compare {0}/A.txt and {0}/B.txt, then:\n  dogfood.py judge {1} --correct-a y|n --correct-b y|n "
                  "--better A|B|tie --why \"...\"".format(folder, a.pair_id))
            if pair["pattern"] == "P5":
                print("P5: --better names the review with more real findings that the other one missed; "
                      "--correct-* says whether each review is free of false blockers.")
            if pair.get("tests"):
                print("Tests ran on both arms; their results stay hidden until you judge.")
        elif a.cmd == "judge":
            pair = judge(a.pair_id, a.correct_a, a.correct_b, a.better, a.why, a.real, a.false)
            print("Recorded. A was {}, B was {}.".format(*pair["order"]))
            for arm, t in (pair.get("tests") or {}).items():
                if t:
                    print("{} tests: exit {}".format(arm, t["exit"]))
            print("Close it with: dogfood.py close {}".format(a.pair_id))
        elif a.cmd == "close":
            print("Pair {} {}.".format(a.pair_id, close(a.pair_id, a.not_counted)["status"]))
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
