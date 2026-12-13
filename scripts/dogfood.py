#!/usr/bin/env python3
"""Run the pre-registered dogfooding protocol (docs/milestones/dogfooding.md).

    dogfood.py start  --repo PATH --pattern P1 --task "..." [--reason "..."] [--test-cmd "..."] [--replay SHA]
                      [--setup "..."] [--branch NAME] [--mcp approve|deny] [--checkable-here y|n]
                      [--oracle DIR --oracle-cmd "..."] [--mutation-cmd "..."] [--no-launch]
    dogfood.py oracle PAIR_ID DIR --oracle-cmd "..."
    dogfood.py score  PAIR_ID [--adapter A=DIR B=DIR] [--oracle-check "..."]
    dogfood.py blind  PAIR_ID [--no-push] [--a-output FILE --b-output FILE]
    dogfood.py judge  PAIR_ID --correct-a y|n --correct-b y|n --better A|B|tie --why "..." [--real N --false N]
                      [--followed-score y|n] [--margin near|clear]
                      [--tag robustness=A ...] [--salvage "..." ...] [--criteria A=1101 B=1111]
    dogfood.py findings PAIR_ID [--real N ... --false N ...] [--real-count N --false-count N]
    dogfood.py close  PAIR_ID [--keep A|B|none] [--not-counted "plugin bug: ..."]
    dogfood.py cost   PAIR_ID
    dogfood.py list
    dogfood.py report [--force]

Each arm runs in its own full clone of the repository ($DOGFOOD_WORK/<pair>/a and /b, default ~/dogfood), on a
branch named dogfood/<pair>/a or /b; which arm is A comes from a seeded shuffle, so the branch and session names
say nothing about the arm. Full clones, not worktrees: the plugin's hooks resolve a linked worktree to its main
checkout, so a pattern run inside a worktree would hash and gate the wrong tree. Your own checkout is never
touched. `start` launches both arms as background sessions (`claude --bg`, worktree isolation off, the plugin
turned off for SOLO, the repository's .mcp.json servers answered the same way for both), which you follow in
`claude agents`. `blind` squashes each arm's work into one neutrally
named commit, pushes both branches to the repository's origin, prints GitHub compare links and a checklist of the
task's numbered criteria, and records each arm's cost (tokens, wall time, sessions, pattern runs), shown only after
`judge`. Until `judge`, do not open `claude logs`, attach to an arm, or read its transcript or `.team/`: they show
which arm ran the pattern (`claude agents`' status list is fine). After `judge`, `findings` marks each of the
pattern's verifier findings real or false. From scoring version 1 on, `score` runs between `blind` and `judge`:
gates, a blind oracle, mutation testing on the diff, diff size; the first step that separates the arms leads,
shown as A/B. The winning branch becomes the real pull request (renamed to --branch at `close`, when given) and `close`
deletes the other branch and both clones. P5 (review) is
compared to native /code-review: both review the same commit, their outputs are saved to files and passed to
`blind`, and nothing is pushed.

The log lives outside this public repository ($DOGFOOD_DIR, default ~/dogfood/log): task texts
come from private repos. Only `report`'s aggregate table is meant to be committed."""
import argparse
import datetime
import hashlib
import json
import os
import random
import re
import shlex
import shutil
import statistics
import subprocess
import sys
import tempfile

PLUGIN_ID = "multi-agent-patterns@f3r21-agents"
# A background session moves into its own worktree before editing unless isolation is off; the clone is the isolation.
_NO_ISOLATION = {"worktree": {"bgIsolation": "none"}}
# Never part of an arm's result: the plugin's run state would unblind the pair (as in plugin/hooks/lib/diff_hash.py).
EXCLUDED = (".team", ".claude/worktrees")
# Plugin versions before 0.3.0 copied a super-team run's COORDINATOR.md to the root; left out unless the base already tracks one.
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
# The harness each pair ran under, recorded in pair.json (a pair without it ran under 1). Version 2 added HARNESS_NOTE,
# the same .mcp.json answer for both arms and the cost record (amendment of 2026-12-12 in dogfooding.md).
HARNESS = 2
# Appended to both arms' task (not P5's reviews): unattended background sessions must not stop to ask the user.
HARNESS_NOTE = ("Harness note: you run unattended, so finish without waiting for input. Stay on the current branch and "
                "leave your result in this checkout. Run the checks you can here; checks this environment cannot run "
                "(for example ones that need a GPU) are run by the harness on the host after you finish, so do not "
                "ask the user to run them.")
# Printed by start and blind: what unblinds a pair before judge (amendment of 2026-12-12, after pair d7469e6).
BLINDING = ("Until you judge, do not open `claude logs`, attach to an arm, or read its transcript or .team/: they show "
            "which arm ran the pattern. `claude agents`' status list is fine.")
# Mechanical score shown before judge (amendment of 2026-12-13, after pair 1e8cc04). A pair started with it records
# `scoring`; judge then needs the score, --followed-score and --margin.
SCORING = 1
SCORE_STEPS = ("gates", "oracle", "mutation", "diff")
DIFF_MARGIN = 0.10  # the smaller diff leads only when it is at least this much smaller
MARGINS = ("near", "clear")
# Run in each arm's tree with $BASE set; cargo-mutants writes mutants.out/{caught,missed}.txt, read afterwards.
CARGO_MUTANTS = 'git diff "$BASE" HEAD > .dogfood-diff && cargo mutants --in-diff .dogfood-diff'
# Why one arm was better, as `judge --tag NAME=A|B`: a fixed vocabulary, so pairs can be counted per pattern.
TAGS = ("robustness", "edge-cases", "structure", "tests", "ux", "scope")
USAGE = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")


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


def mcp_servers(repo, base):
    """Names of the project MCP servers in the base commit's .mcp.json: each would stop a background arm on an
    approval prompt that only an attached user can answer."""
    try:
        text = git(repo, "show", "{}:.mcp.json".format(base))
    except Error:
        return []
    try:
        servers = json.loads(text).get("mcpServers") or {}
    except (ValueError, AttributeError):
        raise Error(".mcp.json at {} is not a JSON object: fix it or start from another commit".format(base[:7]))
    return sorted(servers)


def settings(pair, arm):
    """The --settings JSON of one arm. Both arms get the same .mcp.json answer; only the plugin switch differs."""
    s = dict(_NO_ISOLATION)
    mcp = pair.get("mcp") or {}
    if mcp.get("servers"):
        key = "enabledMcpjsonServers" if mcp["answer"] == "approve" else "disabledMcpjsonServers"
        s[key] = mcp["servers"]
    if arm == "SOLO":
        s["enabledPlugins"] = {PLUGIN_ID: False}
    return json.dumps(s, separators=(",", ":"))


def parse_criteria(task):
    """The task's numbered acceptance criteria: the longest list numbered 1, 2, 3... (the last one on a tie)."""
    lists, current = [], []
    for line in task.splitlines():
        m = re.match(r"\s*(\d+)[.)]\s+(\S.*)$", line)
        if not m:
            continue
        n = int(m.group(1))
        if n == 1:
            current = []
            lists.append(current)
        if lists and n == len(current) + 1:
            current.append(m.group(2).strip())
    return max(reversed(lists), key=len) if lists else []


def checklist(criteria):
    width = 60
    lines = ["{:<{w}}  A    B".format("criterion", w=width)]
    for i, text in enumerate(criteria, 1):
        item = "{}. {}".format(i, text)
        item = item if len(item) <= width else item[:width - 3] + "..."
        lines.append("{:<{w}}  [ ]  [ ]".format(item, w=width))
    return "\n".join(lines)


# --- cost per arm ---------------------------------------------------------------------------------------------

def claude_dir():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")


def _session_cwd(folder):
    """The cwd recorded in the first transcript of a Claude project folder, if any."""
    for name in sorted(os.listdir(folder)):
        if name.endswith(".jsonl"):
            with open(os.path.join(folder, name), errors="replace") as f:
                for line in f:
                    try:
                        cwd = json.loads(line).get("cwd")
                    except (ValueError, AttributeError):
                        continue
                    if cwd:
                        return cwd
    return None


def transcript_dirs(clone):
    """Claude's project folders for sessions that ran in the clone (or in worktrees under it). Claude names a folder
    after the session's cwd with every other character than a letter or digit turned into '-'; when that guess finds
    nothing, every folder is matched by the cwd its transcripts record."""
    root = os.path.join(claude_dir(), "projects")
    if not os.path.isdir(root):
        return []
    names = sorted(os.listdir(root))
    dirs = []
    for path in dict.fromkeys((clone, os.path.realpath(clone))):
        guess = re.sub(r"[^A-Za-z0-9]", "-", path)
        dirs += [n for n in names if n == guess or n.startswith(guess + "--claude-worktrees-")]
    if not dirs:
        inside = tuple(dict.fromkeys((clone, os.path.realpath(clone))))
        for n in names:
            cwd = os.path.isdir(os.path.join(root, n)) and _session_cwd(os.path.join(root, n))
            if cwd and any(cwd == c or cwd.startswith(c + os.sep) for c in inside):
                dirs.append(n)
    return [os.path.join(root, n) for n in dict.fromkeys(dirs)]


def _seconds(stamp):
    return datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()


def session_cost(clone):
    """Tokens, model calls, sessions, sub-agents and wall time of every transcript that ran in the clone. A transcript
    in a subfolder, or marked as a sidechain, is a sub-agent's; one at the top of the folder is a session (the arm's
    own, or a teammate's)."""
    dirs = transcript_dirs(clone)
    if not dirs:
        return None
    usage, sessions, subagents, first, last = {}, 0, 0, None, None
    for top in dirs:
        for folder, _, files in os.walk(top):
            for name in sorted(f for f in files if f.endswith(".jsonl")):
                sidechain = False
                with open(os.path.join(folder, name), errors="replace") as f:
                    for line in f:
                        try:
                            e = json.loads(line)
                        except ValueError:
                            continue
                        if not isinstance(e, dict):
                            continue
                        sidechain = sidechain or bool(e.get("isSidechain"))
                        stamp = e.get("timestamp")
                        if isinstance(stamp, str):
                            try:
                                t = _seconds(stamp)
                            except ValueError:
                                t = None
                            if t is not None:
                                first = t if first is None else min(first, t)
                                last = t if last is None else max(last, t)
                        msg = e.get("message")
                        if e.get("type") != "assistant" or not isinstance(msg, dict):
                            continue
                        # A streamed reply is written as several lines with the same message id: count it once.
                        key = msg.get("id") or e.get("uuid") or len(usage)
                        u = msg.get("usage") or {}
                        seen = usage.setdefault(key, dict.fromkeys(USAGE, 0))
                        for k in USAGE:
                            seen[k] = max(seen[k], int(u.get(k) or 0))
                if folder != top or sidechain:
                    subagents += 1
                else:
                    sessions += 1
    tokens = {k: sum(u[k] for u in usage.values()) for k in USAGE}
    return {"tokens": tokens, "model_calls": len(usage), "sessions": sessions, "subagents": subagents,
            "wall_seconds": int(last - first) if first is not None else 0}


def pattern_runs(clone):
    """The plugin's run records in the clone (live and history): pattern, status, verify rounds and last verdict."""
    runs = []
    folder = os.path.join(clone, ".team", "runs")
    for sub in (folder, os.path.join(folder, "history")):
        if not os.path.isdir(sub):
            continue
        for name in sorted(n for n in os.listdir(sub) if n.endswith(".json")):
            try:
                with open(os.path.join(sub, name)) as f:
                    r = json.load(f)
            except (OSError, ValueError):
                continue
            if not isinstance(r, dict) or not r.get("run_id"):
                continue
            verdict = r.get("verdict")
            found = verdict.get("findings") if isinstance(verdict, dict) else None
            runs.append({"pattern": r.get("pattern"), "status": r.get("status"), "rounds": r.get("iterations"),
                         "verdict": verdict.get("verdict") if isinstance(verdict, dict) else verdict,
                         "findings": [{k: f.get(k) for k in ("severity", "file", "line", "issue")}
                                      for f in found or [] if isinstance(f, dict)]})
    return runs


def collect_cost(pair):
    """{arm: {"session": ..., "runs": [...]}}. A clone already deleted keeps the runs recorded before."""
    old = pair.get("cost") or {}
    cost = {}
    for _, arm, clone in arms(pair):
        runs = pattern_runs(clone) if os.path.isdir(clone) else (old.get(arm) or {}).get("runs", [])
        cost[arm] = {"session": session_cost(clone), "runs": runs}
    return cost


def describe_cost(arm, c):
    s = (c or {}).get("session")
    if not s:
        return "{}: no transcripts found under {}/projects".format(arm, claude_dir())
    t = s["tokens"]
    text = "{}: {:,} tokens in ({:,} from cache), {:,} out; {} model calls; {} session(s), {} sub-agent(s); " \
        "{} min".format(
        arm, t["input_tokens"] + t["cache_creation_input_tokens"] + t["cache_read_input_tokens"],
        t["cache_read_input_tokens"], t["output_tokens"], s["model_calls"], s["sessions"], s["subagents"],
        round(s["wall_seconds"] / 60))
    for r in c.get("runs") or []:
        text += "; run {} {}: {} round(s), verdict {}".format(r["pattern"], r["status"], r["rounds"], r["verdict"])
    return text


# --- commands -------------------------------------------------------------------------------------------------

def start(repo, pattern, task, reason="", test_cmd=None, replay=None, setup=None, pr_branch=None, mcp="approve",
          checkable_here=None, oracle=None, oracle_cmd=None, mutation_cmd=None):
    if pattern not in COMMANDS:
        raise Error("pattern must be one of {}".format(", ".join(COMMANDS)))
    if mcp not in ("approve", "deny"):
        raise Error("--mcp takes approve or deny")
    if checkable_here not in (None, "y", "n"):
        raise Error("--checkable-here takes y or n")
    if oracle and pattern == "P5":
        raise Error("P5 pairs compare reviews: they take no oracle")
    if bool(oracle) != bool(oracle_cmd):
        raise Error("--oracle and --oracle-cmd go together")
    if oracle and not (os.path.isdir(oracle) and _files(oracle)):
        raise Error("--oracle {} is missing or empty".format(oracle))
    if pr_branch and subprocess.run(["git", "check-ref-format", "--branch", pr_branch],
                                    capture_output=True).returncode != 0:
        raise Error("--branch {!r} is not a valid branch name".format(pr_branch))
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
    servers = mcp_servers(repo, base)
    pair_id = "{}-{}".format(datetime.date.today().isoformat(), base[:7])
    while os.path.exists(pair_path(pair_id)) or os.path.exists(os.path.join(work_dir(), pair_id)):
        pair_id += "x"
    pair = {"id": pair_id, "created": now(), "repo": repo, "base": base, "pattern": pattern, "task": task,
            "reason": reason, "test_cmd": test_cmd, "replay": replay, "origin": origin,
            "pr_base": None if replay or head == "HEAD" else head,
            "order": order(pair_id), "work": os.path.join(work_dir(), pair_id), "status": "running",
            "harness": HARNESS, "mcp": {"servers": servers, "answer": mcp}, "pr_branch": pr_branch,
            "criteria": parse_criteria(task),
            "checkable_here": None if checkable_here is None else checkable_here == "y"}
    if pattern != "P5":
        pair.update({"scoring": SCORING, "mutation_cmd": mutation_cmd})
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
    if oracle:
        set_oracle(pair, oracle, oracle_cmd)
    return pair


def _files(folder):
    return sorted(os.path.relpath(os.path.join(d, n), folder) for d, _, names in os.walk(folder) for n in names)


def set_oracle(pair, src, cmd):
    """Freeze the oracle (tests written from the task text only) in the pair's log folder before blind, so it cannot
    have been fitted to either arm's result."""
    if pair["status"] != "running":
        raise Error("pair {} is {}: the oracle is fixed before blind, while the arms cannot have been seen".format(
            pair["id"], pair["status"]))
    if pair["pattern"] == "P5":
        raise Error("P5 pairs compare reviews: they take no oracle")
    if not os.path.isdir(src) or not _files(src):
        raise Error("oracle folder {} is missing or empty".format(src))
    if not cmd:
        raise Error("give the command that runs the oracle (--oracle-cmd)")
    dest = os.path.join(os.path.dirname(pair_path(pair["id"])), "oracle")
    if os.path.exists(dest):
        shutil.rmtree(dest)
    shutil.copytree(src, dest)
    digest = hashlib.sha256()
    for rel in _files(dest):
        digest.update(rel.encode())
        with open(os.path.join(dest, rel), "rb") as f:
            digest.update(f.read())
    pair["oracle"] = {"files": _files(dest), "sha256": digest.hexdigest(), "cmd": cmd, "at": now()}
    save(pair)
    return pair


def commands(pair):
    """[(label, clone, argv)]: one background session per arm, named only by pair and label."""
    task = pair["task"]
    out = []
    for label, arm, clone in arms(pair):
        if arm == "PATTERN":
            prompt = COMMANDS[pair["pattern"]] + " " + task
        else:
            prompt = ("/code-review " + task) if pair["pattern"] == "P5" else task
        if pair["pattern"] != "P5" and pair.get("harness", 1) >= 2:
            prompt += "\n\n" + HARNESS_NOTE
        name = "dogfood-{}-{}".format(pair["id"], label.lower())
        out.append((label, clone, ["claude", "--bg", "--name", name, "--settings", settings(pair, arm), prompt]))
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
    pair["cost"] = collect_cost(pair)  # recorded now, shown only after judge: the costlier arm is the pattern
    pair["status"] = "blinded"
    pair["blinded"] = now()
    save(pair)
    return pair, folder


def _lines(path):
    if not os.path.exists(path):
        return []
    with open(path, errors="replace") as f:
        return [line.strip() for line in f if line.strip()]


def run_mutation(pair, tree):
    """{"caught": n, "missed": [...]} from mutation testing on the arm's diff, or None when there is no command."""
    cmd = pair.get("mutation_cmd") or (CARGO_MUTANTS if os.path.exists(os.path.join(tree, "Cargo.toml")) else None)
    if not cmd:
        return None
    res = subprocess.run(cmd, shell=True, cwd=tree, capture_output=True, text=True,
                         env=dict(os.environ, BASE=pair["base"]))
    out = os.path.join(tree, "mutants.out")
    if os.path.isdir(out):
        return {"caught": len(_lines(os.path.join(out, "caught.txt"))),
                "missed": _lines(os.path.join(out, "missed.txt"))}
    last = [line for line in res.stdout.splitlines() if line.strip()][-1:]
    try:
        data = json.loads(last[0])
        return {"caught": int(data["caught"]), "missed": [str(m) for m in data["missed"]]}
    except (IndexError, ValueError, KeyError, TypeError):
        raise Error('mutation command left no mutants.out and printed no JSON last line {{"caught": N, "missed": '
                    '[...]}} (exit {}): {}'.format(res.returncode, (res.stdout + res.stderr)[-500:]))


def mutant_key(m):
    """A mutant without its line and column, so the same mutation in both arms matches (usually moved code)."""
    return re.sub(r":\d+(:\d+)?", "", m)


def diff_size(clone, base):
    total = 0
    for line in git(clone, "diff", "--numstat", base, "HEAD").splitlines():
        added, removed = line.split("\t")[:2]
        total += (int(added) if added.isdigit() else 0) + (int(removed) if removed.isdigit() else 0)
    return total


def _lead(a, b, better):
    """The label that leads on one step; None when the step does not separate A and B or is missing."""
    if a is None or b is None or a == b:
        return None
    return "A" if better(a, b) else "B"


def score_leads(rows, shared):
    passes = lambda a, b: a and not b  # noqa: E731
    da, db = rows["A"]["diff"], rows["B"]["diff"]
    own = {lb: len(rows[lb]["mutation"]["own_missed"]) if shared is not None else None for lb in "AB"}
    return {
        "gates": _lead(rows["A"]["gates"], rows["B"]["gates"], passes),
        "oracle": _lead(rows["A"].get("oracle"), rows["B"].get("oracle"), passes),
        "mutation": _lead(own["A"], own["B"], lambda a, b: a < b),
        "diff": _lead(da, db, lambda a, b: a < b) if abs(da - db) >= DIFF_MARGIN * max(da, db, 1) else None,
    }


def score(pair_id, adapters=None, oracle_check=None):
    """Pre-registered mechanical score, shown as A/B before judge: the first step that separates the arms leads."""
    pair = load(pair_id)
    if not pair.get("scoring"):
        raise Error("pair {} started before the score step: judge it as before".format(pair_id))
    if pair["status"] != "blinded":
        raise Error("pair {} is {}: score runs after blind and before judge".format(pair_id, pair["status"]))
    adapters = adapters or {}
    oracle = pair.get("oracle")
    oracle_dir = os.path.join(os.path.dirname(pair_path(pair_id)), "oracle")
    rows = {}
    for label, arm, clone in arms(pair):
        tests = (pair.get("tests") or {}).get(arm)
        row = {"gates": None if tests is None else tests["exit"] == 0, "diff": diff_size(clone, pair["base"])}
        with tempfile.TemporaryDirectory() as tmp:
            tree = os.path.join(tmp, "tree")
            git(clone, "worktree", "add", "-q", "--detach", tree, "HEAD")
            try:
                row["mutation"] = run_mutation(pair, tree)  # the arm's own tests, before the oracle is copied in
                if oracle:
                    shutil.copytree(oracle_dir, tree, dirs_exist_ok=True)
                    if adapters.get(label):
                        row["adapter_lines"] = sum(len(_lines(os.path.join(adapters[label], f)))
                                                   for f in _files(adapters[label]))
                        shutil.copytree(adapters[label], tree, dirs_exist_ok=True)
                    res = subprocess.run(oracle["cmd"], shell=True, cwd=tree, capture_output=True, text=True)
                    row["oracle"] = res.returncode == 0
                    row["oracle_tail"] = (res.stdout + res.stderr)[-1000:]
            finally:
                git(clone, "worktree", "remove", "--force", tree)
        rows[label] = row
    shared = None
    if rows["A"].get("mutation") and rows["B"].get("mutation"):
        keys = {lb: {mutant_key(m) for m in rows[lb]["mutation"]["missed"]} for lb in "AB"}
        shared = sorted(keys["A"] & keys["B"])
        for lb in "AB":
            rows[lb]["mutation"]["own_missed"] = [m for m in rows[lb]["mutation"]["missed"]
                                                  if mutant_key(m) not in shared]
    leads = score_leads(rows, shared)
    decided = next((step for step in SCORE_STEPS if leads[step]), None)
    pair["score"] = {"scoring": pair["scoring"], "rows": rows, "shared_missed": shared, "leads": leads,
                     "decided_by": decided, "leader": leads[decided] if decided else "tie",
                     "oracle_check": oracle_check, "at": now()}
    save(pair)
    return pair


def score_table(sc):
    rows = sc["rows"]
    lines = ["| Step | A | B | Leads |", "|---|---|---|---|"]
    for step in SCORE_STEPS:
        vals = []
        for lb in "AB":
            v = rows[lb].get(step)
            if step == "mutation":
                vals.append("-" if not v else "{} missed ({} not shared), {} caught".format(
                    len(v["missed"]), len(v.get("own_missed", v["missed"])), v["caught"]))
            elif step == "diff":
                vals.append("{} lines".format(v))
            else:
                vals.append("-" if v is None else "pass" if v else "fail")
        lines.append("| {} | {} | {} | {} |".format(step, vals[0], vals[1], sc["leads"][step] or "-"))
    lines += ["", "Leader: {}".format("{} (decided by {})".format(sc["leader"], sc["decided_by"])
                                      if sc["decided_by"] else "none, no step separates A and B")]
    if sc.get("shared_missed"):
        lines.append("Mutants missed by both, left out: {}".format(len(sc["shared_missed"])))
    for lb in "AB":
        if rows[lb].get("adapter_lines") is not None:
            lines.append("Oracle adapter {}: {} lines".format(lb, rows[lb]["adapter_lines"]))
    return "\n".join(lines)


def parse_tags(tags, arm_of):
    """["robustness=A", ...] -> {"robustness": "SOLO", ...}"""
    out = {}
    for t in tags or []:
        name, _, side = t.partition("=")
        if name not in TAGS or side not in arm_of:
            raise Error("--tag takes NAME=A or NAME=B, NAME one of: {}".format(", ".join(TAGS)))
        if name in out:
            raise Error("--tag {} given twice".format(name))
        out[name] = arm_of[side]
    return out


def parse_salvage(ideas, arm_of, better):
    """Ideas worth a follow-up from the arm that lost: "text" (the loser's) or "A: text" / "B: text"."""
    out = []
    for idea in ideas or []:
        m = re.match(r"([AB]):\s*(\S.*)$", idea, re.S)
        if m:
            side, text = m.group(1), m.group(2).strip()
        elif better == "tie":
            raise Error("on a tie, --salvage names its arm: \"A: ...\" or \"B: ...\"")
        else:
            side, text = "B" if better == "A" else "A", idea.strip()
        if not text:
            raise Error("--salvage needs the idea's text")
        out.append({"arm": arm_of[side], "idea": text})
    return out


def parse_marks(marks, arm_of, criteria):
    """["A=1101", "B=1111"] -> {"PATTERN": [True, True, False, True], ...}: one digit per numbered criterion."""
    if not marks:
        return None
    if not criteria:
        raise Error("--criteria: the task has no numbered criteria")
    out = {}
    for m in marks:
        side, _, bits = m.partition("=")
        if side not in arm_of or len(bits) != len(criteria) or set(bits) - set("01"):
            raise Error("--criteria takes A=... and B=..., one 1 (met) or 0 (not met) per criterion: {} digits".format(
                len(criteria)))
        out[arm_of[side]] = [c == "1" for c in bits]
    return out


def judge(pair_id, correct_a, correct_b, better, why, real=None, false=None, tags=None, salvage=None, criteria=None,
          followed_score=None, margin=None):
    pair = load(pair_id)
    if pair["status"] != "blinded":
        raise Error("pair {} is {}: run blind first, and judge only once".format(pair_id, pair["status"]))
    yn = {"y": True, "n": False}
    if correct_a not in yn or correct_b not in yn or better not in ("A", "B", "tie"):
        raise Error("--correct-a/--correct-b take y or n; --better takes A, B or tie")
    if margin not in (None,) + MARGINS:
        raise Error("--margin takes near or clear")
    if pair.get("scoring"):
        if not pair.get("score"):
            raise Error("run dogfood.py score {} first: this pair is judged with the score in view".format(pair_id))
        if followed_score not in yn or margin is None:
            raise Error("this pair has a score: pass --followed-score y|n and --margin near|clear")
    elif followed_score is not None:
        raise Error("--followed-score is for pairs with a score")
    a, b = pair["order"]
    arm_of = {"A": a, "B": b}
    pair["judgment"] = {"correct": {a: yn[correct_a], b: yn[correct_b]},
                        "better": {"A": a, "B": b, "tie": "tie"}[better], "why": why, "at": now()}
    if real is not None or false is not None:
        pair["judgment"]["findings"] = {"real": real or 0, "false": false or 0}
    extra = {"tags": parse_tags(tags, arm_of), "salvage": parse_salvage(salvage, arm_of, better),
             "criteria": parse_marks(criteria, arm_of, pair.get("criteria"))}
    if margin:
        extra["margin"] = margin
    if followed_score is not None:
        extra["followed_score"] = yn[followed_score]
    pair["judgment"].update({k: v for k, v in extra.items() if v is not None and v != {} and v != []})
    pair["status"] = "judged"
    save(pair)
    return pair


def verifier_findings(pair):
    """The PATTERN arm's findings from its plugin run records (last verdict of each run), in a stable order."""
    runs = ((pair.get("cost") or {}).get("PATTERN") or {}).get("runs") or []
    return [dict(f, verdict=r.get("verdict")) for r in runs for f in r.get("findings") or []]


def _indices(values, n):
    out = []
    for v in values or []:
        if not (isinstance(v, int) and 1 <= v <= n) or v in out:
            raise Error("finding numbers go from 1 to {}, each once".format(n))
        out.append(v)
    return out


def mark_findings(pair_id, real=None, false=None, real_count=None, false_count=None):
    """After judge (the findings belong to the pattern arm, so marking them before would unblind the pair): mark
    each verifier finding real or false. A pair whose run records hold no findings takes counts instead."""
    pair = load(pair_id)
    if pair["status"] not in ("judged", "closed"):
        raise Error("pair {} is {}: judge it first, the findings show which arm ran the pattern".format(
            pair_id, pair["status"]))
    items = verifier_findings(pair)
    if real_count is not None or false_count is not None:
        if items or real or false:
            raise Error("this pair's findings are recorded: mark them by number with --real/--false")
        if (real_count or 0) < 0 or (false_count or 0) < 0:
            raise Error("counts cannot be negative")
        pair["verifier_findings"] = {"real": real_count or 0, "false": false_count or 0, "items": None}
    elif real or false:
        r, f = _indices(real, len(items)), _indices(false, len(items))
        if set(r) & set(f) or len(r) + len(f) != len(items):
            raise Error("mark each of the {} findings once, as --real or --false".format(len(items)))
        marked = [dict(item, real=i + 1 in r) for i, item in enumerate(items)]
        pair["verifier_findings"] = {"real": len(r), "false": len(f), "items": marked}
    else:
        return pair, items
    save(pair)
    return pair, items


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
    head = branch(pair_id, keep) if keep else None
    if keep and pair.get("pr_branch") and pair["pattern"] != "P5":
        # The pull request takes the branch name the task asked for; the arms only ever saw dogfood/<pair>/a|b.
        clone = os.path.join(pair["work"], keep.lower())
        if pair.get("pushed"):
            git(clone, "push", "-q", "origin", "HEAD:refs/heads/" + pair["pr_branch"])
            git(clone, "push", "-q", "origin", "--delete", head)
        else:
            git(clone, "branch", "-m", pair["pr_branch"])
        head = pair["pr_branch"]
    pair["pr_head"] = head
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
            "verdict": verdict, "tokens": token_ratio(counted), "reasons": reasons(counted)}


def total_tokens(pair, arm):
    s = ((pair.get("cost") or {}).get(arm) or {}).get("session")
    return sum(s["tokens"].values()) if s else 0


def token_ratio(pairs):
    """Median of PATTERN's tokens over SOLO's, over the pairs where both were recorded."""
    ratios = [total_tokens(p, "PATTERN") / total_tokens(p, "SOLO") for p in pairs
              if total_tokens(p, "PATTERN") and total_tokens(p, "SOLO")]
    return statistics.median(ratios) if ratios else None


def reasons(pairs):
    """{tag: {"PATTERN": n, "SOLO": n}}: how often each judge tag favoured each arm."""
    out = {}
    for p in pairs:
        for tag, arm in (p["judgment"].get("tags") or {}).items():
            out.setdefault(tag, {"PATTERN": 0, "SOLO": 0})[arm] += 1
    return out


def window_closed(pairs, today=None):
    started = [p for p in pairs if p["status"] in ("closed", "judged", "blinded", "running")]
    if not started:
        return False
    first = min(datetime.datetime.fromisoformat(p["created"]).date() for p in started)
    full = all(sum(1 for p in pairs if p["pattern"] == k and p["status"] == "closed") >= QUOTA for k in COMMANDS)
    return full or (today or datetime.date.today()) >= first + datetime.timedelta(days=WINDOW_DAYS)


def findings_lines(pairs):
    """Verifier findings marked after judge, per pattern: real, false, and real ones in a passing verdict (which
    changed no code, so the blind judgment cannot see them)."""
    out = []
    for k in COMMANDS:
        marked = [p["verifier_findings"] for p in pairs
                  if p["pattern"] == k and p["status"] == "closed" and p.get("verifier_findings")]
        if not marked:
            continue
        real = sum(m["real"] for m in marked)
        false = sum(m["false"] for m in marked)
        unseen = sum(1 for m in marked for i in m.get("items") or [] if i["real"] and i.get("verdict") == "PASS")
        out.append("- {}: {} real, {} false over {} pair(s); {} real in a PASS verdict".format(
            k, real, false, len(marked), unseen))
    return (["", "Verifier findings (marked after judge):"] + out) if out else []


def checkable_lines(pairs):
    """Outcomes of the pairs whose criterion could not be checked where the arms ran (no GPU, no window server)."""
    out = []
    for k in COMMANDS:
        res = [outcome(p) for p in pairs
               if p["pattern"] == k and p["status"] == "closed" and p.get("checkable_here") is False]
        if res:
            out.append("- {}: {} pair(s), {} wins, {} losses, {} ties".format(
                k, len(res), res.count("win"), res.count("loss"), res.count("tie")))
    return (["", "Criterion not checkable where the arms ran (included above):"] + out) if out else []


def margin_lines(pairs):
    """Near ties and agreement with the score, per pattern (amendment of 2026-12-13)."""
    out = []
    for k in COMMANDS:
        js = [p["judgment"] for p in pairs if p["pattern"] == k and p["status"] == "closed"]
        near = sum(1 for j in js if j.get("margin") == "near")
        scored = [j for j in js if "followed_score" in j]
        if near or scored:
            out.append("- {}: {} near tie(s) of {} pair(s); followed the score in {} of {}".format(
                k, near, len(js), sum(1 for j in scored if j["followed_score"]), len(scored)))
    return (["", "Margins and the mechanical score:"] + out) if out else []


def report(force=False):
    pairs = all_pairs()
    if not window_closed(pairs) and not force:
        raise Error("the window is still open: the protocol forbids per-pattern totals before it closes "
                    "(--force only to check the tooling, never to look at results)")
    rows = [decide(k, pairs) for k in COMMANDS]
    lines = ["| Pattern | Pairs | Wins | Losses | Ties | Decision | Tokens vs SOLO |", "|---|---|---|---|---|---|---|"]
    lines += ["| {pattern} | {pairs} | {wins} | {losses} | {ties} | {verdict} | {ratio} |".format(
        ratio="-" if r["tokens"] is None else "{:.1f}x".format(r["tokens"]), **r) for r in rows]
    tagged = [r for r in rows if r["reasons"]]
    if tagged:
        lines += ["", "Reasons (judge tags, favouring PATTERN / SOLO):"]
        lines += ["- {}: {}".format(r["pattern"], ", ".join("{} {}/{}".format(t, n["PATTERN"], n["SOLO"])
                                                         for t, n in sorted(r["reasons"].items()))) for r in tagged]
    lines += findings_lines(pairs) + checkable_lines(pairs) + margin_lines(pairs)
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
    s.add_argument("--branch", help="name of the pull request's branch: close renames the winning branch to it")
    s.add_argument("--mcp", choices=["approve", "deny"], default="approve",
                   help="answer for both arms to the repository's .mcp.json servers (default approve)")
    s.add_argument("--checkable-here", choices=["y", "n"],
                   help="can the task's acceptance be checked where the arms run (no GPU, no window server...)")
    s.add_argument("--oracle", help="folder of tests written from the task text only, frozen now")
    s.add_argument("--oracle-cmd", help="command that runs the oracle in an arm's tree (exit 0 = passes)")
    s.add_argument("--mutation-cmd", help="mutation testing on the arm's diff ($BASE is set); default for Cargo: "
                   + CARGO_MUTANTS)
    s.add_argument("--no-launch", action="store_true", help="print the two commands instead of launching them")
    o = sub.add_parser("oracle", help="freeze the oracle of a running pair (before blind)")
    o.add_argument("pair_id")
    o.add_argument("folder")
    o.add_argument("--oracle-cmd", required=True)
    sc = sub.add_parser("score", help="after blind, before judge: the mechanical score as A/B")
    sc.add_argument("pair_id")
    sc.add_argument("--adapter", action="append", help="LABEL=DIR: thin per-arm glue copied in with the oracle")
    sc.add_argument("--oracle-check", help="how the oracle itself was checked (e.g. a wrong formula fails 29/60)")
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
    j.add_argument("--tag", action="append", help="why one arm was better: NAME=A|B, NAME one of " + ", ".join(TAGS))
    j.add_argument("--salvage", action="append",
                   help="an idea from the losing arm worth a follow-up (\"A: ...\" or \"B: ...\" names the arm)")
    j.add_argument("--followed-score", choices=["y", "n"], help="did --better follow the score's leader")
    j.add_argument("--margin", choices=list(MARGINS), help="near tie or clear difference")
    j.add_argument("--criteria", nargs="+", help="per-criterion marks from blind's checklist: A=1101 B=1111")
    fi = sub.add_parser("findings", help="after judge: list the pattern's verifier findings, or mark them")
    fi.add_argument("pair_id")
    fi.add_argument("--real", type=int, nargs="+", help="numbers of the findings that were real")
    fi.add_argument("--false", type=int, nargs="+", help="numbers of the findings that were false")
    fi.add_argument("--real-count", type=int, help="for a pair whose run records hold no findings")
    fi.add_argument("--false-count", type=int)
    c = sub.add_parser("close")
    c.add_argument("pair_id")
    c.add_argument("--keep", choices=["A", "B", "none"], help="branch to keep (default: the pair's winner)")
    c.add_argument("--not-counted")
    co = sub.add_parser("cost", help="collect the arms' cost again (shown once the pair is judged)")
    co.add_argument("pair_id")
    sub.add_parser("list")
    r = sub.add_parser("report")
    r.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "start":
            pair = start(a.repo, a.pattern, a.task, a.reason, a.test_cmd, a.replay, a.setup, a.branch, a.mcp,
                         a.checkable_here, a.oracle, a.oracle_cmd, a.mutation_cmd)
            print("Pair {} started at {} in {}.".format(pair["id"], pair["base"][:7], pair["work"]))
            if pair["mcp"]["servers"]:
                print("MCP servers in .mcp.json, {} for both arms: {}".format(
                    {"approve": "approved", "deny": "denied"}[a.mcp], ", ".join(pair["mcp"]["servers"])))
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
            print(BLINDING)
            if a.checkable_here is None and pair["pattern"] != "P5":
                print("Not recorded: whether the criterion can be checked where the arms run (--checkable-here).")
            if pair["pattern"] == "P5":
                print("P5: save each session's review to a file, then: dogfood.py blind {} --a-output FILE "
                      "--b-output FILE".format(pair["id"]))
            else:
                print("When both are done: dogfood.py blind {}".format(pair["id"]))
        elif a.cmd == "blind":
            pair, folder = blind(a.pair_id, a.a_output, a.b_output, push=not a.no_push)
            for label, link in sorted((pair.get("links") or {}).items()):
                print("{}: {}".format(label, link))
            print(BLINDING)
            if pair.get("scoring"):
                print("First the mechanical score: dogfood.py score {}{}".format(
                    a.pair_id, "" if pair.get("oracle") else "   (no oracle frozen: that step is left out)"))
            print("Compare A and B ({0}/A.txt and {0}/B.txt hold the same diffs), then:\n  dogfood.py judge {1} "
                  "--correct-a y|n --correct-b y|n --better A|B|tie --why \"...\"".format(folder, a.pair_id))
            if pair["pattern"] == "P5":
                print("P5: --better names the review with more real findings that the other one missed; "
                      "--correct-* says whether each review is free of false blockers.")
            if any((pair.get("tests") or {}).values()):
                print("Tests ran on both arms; their results stay hidden until you judge.")
            if pair.get("criteria"):
                print("\nMark each criterion for A and B before choosing, then pass the marks to judge as "
                      "--criteria A={0} B={0} (1 met, 0 not):\n".format("1" * len(pair["criteria"])))
                print(checklist(pair["criteria"]))
            print("Optional on judge: --tag NAME=A|B (NAME: {}), --salvage \"an idea from the losing arm\".".format(
                ", ".join(TAGS)))
        elif a.cmd == "judge":
            pair = judge(a.pair_id, a.correct_a, a.correct_b, a.better, a.why, a.real, a.false, a.tag, a.salvage,
                         a.criteria, a.followed_score, a.margin)
            print("Recorded. A was {}, B was {}.".format(*pair["order"]))
            for arm, t in (pair.get("tests") or {}).items():
                if t:
                    print("{} tests: exit {}".format(arm, t["exit"]))
            for arm in ("PATTERN", "SOLO"):
                if pair.get("cost"):
                    print(describe_cost(arm, pair["cost"].get(arm)))
            if verifier_findings(pair):
                print("Now mark the pattern's verifier findings: dogfood.py findings {}".format(a.pair_id))
            win = winner_label(pair)
            repo = github_slug(pair.get("origin") or "") or pair.get("origin")
            if pair["pattern"] != "P5" and win and pair.get("pr_base"):
                head = pair.get("pr_branch") or branch(pair["id"], win)
                steps = []
                if pair.get("pr_branch"):
                    steps.append("dogfood.py close {}   (names the winning branch {})".format(a.pair_id, head))
                if not pair.get("pushed"):
                    clone = os.path.join(pair["work"], win.lower())
                    steps.append("git -C {} push -u origin {}".format(shlex.quote(clone), head))
                steps.append("gh pr create{} --base {} --head {}".format(
                    " --repo " + repo if repo else "", pair["pr_base"], head))
                print("Branch {} won{}. Open it as the pull request:".format(
                    win, "" if pair.get("pushed") else " (kept local)"))
                for step in steps:
                    print("  " + step)
            elif pair["pattern"] != "P5" and not win:
                print("Tie: pick the branch to keep with close --keep A|B (or none).")
            if not (pair.get("pr_branch") and win and pair["pattern"] != "P5"):
                print("Close it with: dogfood.py close {} (deletes the other branch and the clones)".format(a.pair_id))
        elif a.cmd == "oracle":
            pair = set_oracle(load(a.pair_id), a.folder, a.oracle_cmd)
            print("Oracle frozen: {} file(s), sha256 {}.".format(len(pair["oracle"]["files"]),
                                                                pair["oracle"]["sha256"][:12]))
        elif a.cmd == "score":
            adapters = {}
            for item in a.adapter or []:
                label, _, folder = item.partition("=")
                if label not in ("A", "B") or not os.path.isdir(folder):
                    raise Error("--adapter takes A=DIR or B=DIR with an existing folder")
                adapters[label] = folder
            pair = score(a.pair_id, adapters, a.oracle_check)
            print(score_table(pair["score"]))
            print("\nNow judge, with --followed-score y|n and --margin near|clear.")
        elif a.cmd == "findings":
            pair, items = mark_findings(a.pair_id, a.real, a.false, a.real_count, a.false_count)
            if pair.get("verifier_findings") and (a.real or a.false or a.real_count is not None
                                                  or a.false_count is not None):
                print("Recorded: {real} real, {false} false.".format(**pair["verifier_findings"]))
            elif items:
                for i, f in enumerate(items, 1):
                    print("{}. [{} in a {} verdict] {}:{} {}".format(i, f.get("severity"), f.get("verdict"),
                                                                    f.get("file"), f.get("line"), f.get("issue")))
                print("Mark each one: dogfood.py findings {} --real N ... --false N ...".format(a.pair_id))
            else:
                print("No findings in the run records. If the verifier reported some, give counts: "
                      "dogfood.py findings {} --real-count N --false-count N".format(a.pair_id))
        elif a.cmd == "close":
            pair = close(a.pair_id, a.not_counted, a.keep)
            print("Pair {} {}.".format(a.pair_id, pair["status"]) + (
                " Kept branch {}.".format(pair["pr_head"]) if pair.get("pr_head") else ""))
            for s in (pair.get("judgment") or {}).get("salvage") or []:
                print("Follow-up idea from {}: {}".format(s["arm"], s["idea"]))
        elif a.cmd == "cost":
            pair = load(a.pair_id)
            if pair["status"] == "running":
                raise Error("pair {} is still running: blind records its cost".format(a.pair_id))
            pair["cost"] = collect_cost(pair)
            save(pair)
            if pair.get("judgment"):
                for arm in ("PATTERN", "SOLO"):
                    print(describe_cost(arm, pair["cost"][arm]))
            else:
                print("Recorded; shown after judge.")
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
