#!/usr/bin/env python3
"""Release smoke test: run every pattern once from a clean install, in open-source repositories that are not
Python, and check what each run left behind.

    smoke.py list
    smoke.py start [--only ID ...] [--no-launch]
    smoke.py check [--only ID ...]

The pre-registered dogfooding pairs (docs/milestones/dogfooding.md) measure whether a pattern helps on the
maintainer's own work. This script answers another question before a release: does the installed plugin work at
all in a project it was not built in (another language, another test runner, no .gitignore entry for .team/)?

`start` clones each case's repository at a pinned commit into $SMOKE_DIR/<case> (default ~/smoke), applies the
case's seed change if it has one, and launches the case's prompt as a background session
(`claude --bg --name smoke-<case>`, worktree isolation off, agent teams on), which you follow in `claude agents`.
The plugin is whatever version you have installed: update it first (`claude plugin update
multi-agent-patterns@f3r21-agents`). Each session calls the API and costs money.

`check` runs when the sessions are done. For each clone it records the plugin's runs (pattern, status, verdict),
whether the run ended, whether .team/ stays out of `git status`, whether worktrees were cleaned up, that no
COORDINATOR.md was left at the project root, that review findings use repo-relative paths, for council and
super-team cases that the council decided with 3 proposals and no seeded tie, and the session's tokens and wall
time. A review case passes when the review reports the seeded file and the code is left
as seeded; every other case runs its test command. `start` refuses cases whose toolchain (node and npm, go) is not
on PATH. It writes $SMOKE_DIR/report.md and exits 1 if any check
failed. Nothing is pushed anywhere; delete $SMOKE_DIR when done."""
import argparse
import datetime
import json
import os
import shlex
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dogfood  # noqa: E402  (session_cost, pattern_runs: the same readers the dogfooding pairs use)

UNATTENDED = ("Smoke-test note: you run unattended, so finish without waiting for input and stay on the current "
              "branch. When the pattern is done, end its run as the plugin tells you.")
# Background sessions move into a worktree before editing unless isolation is off; the clone is the isolation.
SETTINGS = {"worktree": {"bgIsolation": "none"}, "env": {"CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS": "1"}}

SLUGIFY = {"url": "https://github.com/sindresorhus/slugify.git", "sha": "99b35c2b0d6ccfad2b96ba9ce6997c6365b9a4b7",
           "setup": "npm install --no-audit --no-fund", "test": "node --test", "tools": ("node", "npm")}
PFLAG = {"url": "https://github.com/spf13/pflag.git", "sha": "226db18e8810b68265da42f89c7d1df79ce5e067",
         "setup": None, "test": "go test ./...", "tools": ("go",)}

# id -> repo, the command and task, the run patterns that count as this case running, and an optional seed
# (path, old text, new text) left uncommitted for the review cases. A seeded case is not checked with its
# tests (the seed is meant to break them): it passes when the review reports the seeded file and the
# working tree still differs from the pinned commit only by the seed (review is read-only).
CASES = {
    "js-build-verify": dict(SLUGIFY, patterns=("build-verify",), prompt=(
        "/multi-agent-patterns:build-verify Add a `maxLength` option to slugify: truncate the slug to at most that "
        "many characters and never leave a trailing separator. Add tests to test.js, the type to index.d.ts and a "
        "line to readme.md.")),
    "js-review": dict(SLUGIFY, patterns=("review",), prompt="/multi-agent-patterns:review",
                      seed=("index.js", "returned.add(result.toLowerCase());", "returned.add(result);")),
    "js-lanes": dict(SLUGIFY, patterns=("parallel-lanes", "lanes"), prompt=(
        "/multi-agent-patterns:parallel-lanes Two independent changes in disjoint files: (1) add `['%', ' percent ']` "
        "to overridable-replacements.js and mention it in readme.md; (2) add a new test file test-counter.js with "
        "edge cases for slugifyWithCounter (repeats, reset(), inputs that already end in a number).")),
    "js-best-of-n": dict(SLUGIFY, patterns=("best-of-n-pattern", "best-of-n"), prompt=(
        "/multi-agent-patterns:best-of-n-pattern Add a `slugifyFilename(name, options)` export in a new file "
        "filename.js: slugify the base name, keep the extension lowercased, keep dotfiles (`.env`) as they are, "
        "treat only the last dot as the extension, and fall back to `file` when nothing is left. Add tests in "
        "filename.test.js. Visible tests: `node --test`.")),
    "js-council": dict(SLUGIFY, patterns=("council",), prompt=(
        "/multi-agent-patterns:council slugify is getting a `maxLength` option. Which truncation policy should it "
        "use? A) cut at exactly maxLength characters, then drop a trailing separator; B) cut at the last separator "
        "before maxLength, falling back to A when the first word is longer; C) like B, but also drop a trailing "
        "stop word (a, an, the, of). Consider URL stability for existing users, predictability and test effort.")),
    "js-super-team": dict(SLUGIFY, patterns=("super-team",), prompt=(
        "/multi-agent-patterns:super-team Add a `maxLength` option to slugify end to end: decide the truncation "
        "policy (exact count, or last separator before the limit), implement it in index.js, add the type and "
        "JSDoc to index.d.ts, document it in readme.md and add tests to test.js, including how it interacts with "
        "slugifyWithCounter's numeric suffixes.")),
    "go-build-verify": dict(PFLAG, patterns=("build-verify",), prompt=(
        "/multi-agent-patterns:build-verify Add a Uint32Slice flag type (Uint32Slice, Uint32SliceP, Uint32SliceVar, "
        "Uint32SliceVarP, GetUint32Slice and the FlagSet methods) in uint32_slice.go, following int32_slice.go, "
        "with tests in uint32_slice_test.go.")),
    "go-review": dict(PFLAG, patterns=("review",), prompt="/multi-agent-patterns:review",
                      seed=("count.go", "strconv.ParseInt(s, 0, 0)", "strconv.ParseInt(s, 10, 8)")),
    "go-lanes": dict(PFLAG, patterns=("parallel-lanes", "lanes"), prompt=(
        "/multi-agent-patterns:parallel-lanes Two independent new flag types, each in its own new files: (1) "
        "Int16Slice in int16_slice.go and int16_slice_test.go; (2) Uint16Slice in uint16_slice.go and "
        "uint16_slice_test.go. Follow int32_slice.go and its test.")),
    "go-best-of-n": dict(PFLAG, patterns=("best-of-n-pattern", "best-of-n"), prompt=(
        "/multi-agent-patterns:best-of-n-pattern Add `func ParseByteSize(s string) (uint64, error)` in a new file "
        "bytesize.go: parse sizes like `512`, `10K`, `1.5MiB`, `2GB`, `3 tb` (K/M/G/T are powers of 1000, Ki/Mi/Gi/Ti "
        "powers of 1024, an optional trailing B, case-insensitive, surrounding spaces allowed), and reject empty "
        "input, negatives, unknown units and overflow. Tests in bytesize_test.go. Visible tests: `go test ./...`.")),
    "go-council": dict(PFLAG, patterns=("council",), prompt=(
        "/multi-agent-patterns:council pflag wants to report how a flag's value was set (default, command line, "
        "environment). Which API should it add? A) a new field `Source` on Flag; B) a method "
        "`FlagSet.SourceOf(name) Source`; C) a callback `FlagSet.OnSet(func(*Flag, Source))`. Weigh backward "
        "compatibility for the many projects that embed Flag, discoverability and testability.")),
    "go-super-team": dict(PFLAG, patterns=("super-team",), prompt=(
        "/multi-agent-patterns:super-team Add Uint8Slice, Uint16Slice and Uint64Slice flag types, each with the "
        "P/Var/VarP variants, a Get function and tests, following int32_slice.go. Decide first whether their "
        "String() output and parsing should match uint_slice.go exactly or also accept hex input (0x...).")),
}


class Error(Exception):
    pass


def smoke_dir():
    return os.environ.get("SMOKE_DIR") or os.path.expanduser("~/smoke")


def state_path():
    return os.path.join(smoke_dir(), "smoke.json")


def load_state():
    try:
        with open(state_path()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(state):
    os.makedirs(smoke_dir(), exist_ok=True)
    with open(state_path(), "w") as f:
        json.dump(state, f, indent=2, sort_keys=True)


def git(cwd, *args):
    res = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if res.returncode != 0:
        raise Error("git {} failed in {}: {}".format(" ".join(args), cwd, res.stderr.strip()))
    return res.stdout


def selected(only):
    unknown = [c for c in only or () if c not in CASES]
    if unknown:
        raise Error("unknown case(s): {} (see smoke.py list)".format(", ".join(unknown)))
    return list(only) if only else list(CASES)


def apply_seed(clone, seed):
    path, old, new = seed
    full = os.path.join(clone, path)
    with open(full) as f:
        text = f.read()
    if text.count(old) != 1:
        raise Error("seed for {} does not match the pinned commit (expected one '{}')".format(path, old))
    with open(full, "w") as f:
        f.write(text.replace(old, new))


def prepare(case_id):
    """Clone the case at its pinned commit on branch smoke/<case>, run its setup, apply its seed."""
    case = CASES[case_id]
    clone = os.path.join(smoke_dir(), case_id)
    if os.path.exists(clone):
        raise Error("{} exists: delete it (or the whole {}) to run the case again".format(clone, smoke_dir()))
    os.makedirs(smoke_dir(), exist_ok=True)
    git(smoke_dir(), "clone", "-q", case["url"], clone)
    git(clone, "checkout", "-q", "-b", "smoke/" + case_id, case["sha"])
    if case.get("setup"):
        res = subprocess.run(case["setup"], shell=True, cwd=clone, capture_output=True, text=True)
        if res.returncode != 0:
            raise Error("setup '{}' failed in {}: {}".format(case["setup"], clone, res.stderr[-500:]))
    if case.get("seed"):
        apply_seed(clone, case["seed"])
    return clone


def command(case_id):
    return ["claude", "--bg", "--name", "smoke-" + case_id, "--settings", json.dumps(SETTINGS, separators=(",", ":")),
            CASES[case_id]["prompt"] + "\n\n" + UNATTENDED]


def start(only=None, launch=True):
    plugin = installed_plugin()
    if not plugin or not plugin.get("enabled"):
        raise Error("{} is not installed and enabled: claude plugin install {}".format(dogfood.PLUGIN_ID,
                                                                                     dogfood.PLUGIN_ID))
    print("Plugin {} {}".format(dogfood.PLUGIN_ID, plugin.get("version")))
    cases = selected(only)
    missing = {t for c in cases for t in missing_tools(CASES[c])}
    if missing:
        raise Error("not on PATH: {}. Install it (or pass --only with the cases you can run).".format(
            ", ".join(sorted(missing))))
    state = load_state()
    for case_id in cases:
        clone = prepare(case_id)
        argv = command(case_id)
        state[case_id] = {"clone": clone, "started": datetime.datetime.now().isoformat(timespec="seconds")}
        save_state(state)
        if launch:
            # The terminal is passed through: a new folder may show the workspace trust dialog first.
            if subprocess.run(argv, cwd=clone).returncode != 0:
                raise Error("could not launch {} (smoke.py start --no-launch prints the commands)".format(case_id))
            print("launched smoke-{} in {}".format(case_id, clone))
        else:
            print("cd {} && {}".format(shlex.quote(clone), " ".join(shlex.quote(a) for a in argv)))
    if launch:
        print("Follow them in `claude agents`; run `smoke.py check` when they are done.")


def worktrees(clone):
    out = git(clone, "worktree", "list", "--porcelain")
    return [line[len("worktree "):] for line in out.splitlines() if line.startswith("worktree ")][1:]


def check_case(case_id, clone, run_tests=True):
    """[(check, ok, detail)] for one clone."""
    case = CASES[case_id]
    checks = []
    runs = dogfood.pattern_runs(clone)
    mine = [r for r in runs if r["pattern"] in case["patterns"]]
    checks.append(("pattern ran", bool(mine), ", ".join(
        "{}:{}{}".format(r["pattern"], r["status"], "/" + str(r["verdict"]) if r["verdict"] else "") for r in runs)
        or "no run recorded in .team/runs"))
    live = [r for r in runs if r["status"] == "active"]
    checks.append(("run ended", bool(mine) and not live,
                   "still active: " + ", ".join(r["pattern"] for r in live) if live else ""))
    ignore = os.path.join(clone, ".team", ".gitignore")
    status = git(clone, "status", "--porcelain", "--untracked-files=all")
    leaked = [line for line in status.splitlines() if ".team/" in line or line.endswith(".team")]
    checks.append((".team/ ignored", os.path.isfile(ignore) and not leaked,
                   "missing .team/.gitignore" if not os.path.isfile(ignore) else "; ".join(leaked[:3])))
    checks.append(("no root report", not os.path.exists(os.path.join(clone, "COORDINATOR.md")),
                   "COORDINATOR.md at the project root" if os.path.exists(os.path.join(clone, "COORDINATOR.md")) else ""))
    absolute = [f["file"] for f in review_findings(clone) if isinstance(f.get("file"), str) and os.path.isabs(f["file"])]
    checks.append(("relative paths", not absolute, "absolute: " + ", ".join(absolute[:2]) if absolute else ""))
    if "council" in case["patterns"] or "super-team" in case["patterns"]:
        problem = council_problem(clone)
        checks.append(("council decided", not problem, problem))
    trees = worktrees(clone)
    leftover = os.path.join(clone, ".claude", "worktrees")
    stale = os.path.isdir(leftover) and os.listdir(leftover)
    checks.append(("worktrees cleaned", not trees and not stale, "; ".join(trees[:3]) or (
        "left in .claude/worktrees: " + ", ".join(sorted(os.listdir(leftover))[:3]) if stale else "")))
    if case.get("seed"):
        path = case["seed"][0]
        # Reviewers report the file relative to the repo or as an absolute path (seen in the pilot).
        target = os.path.realpath(os.path.join(clone, path))
        found = [f for f in review_findings(clone) if isinstance(f.get("file"), str)
                 and os.path.realpath(os.path.join(clone, f["file"])) == target]
        checks.append(("seed found", bool(found), "{}:{} {}".format(path, found[0].get("line"), found[0].get(
            "severity")) if found else "no review finding on " + path))
        changed = sorted(set(git(clone, "diff", "--name-only", "HEAD").split()) | set(
            line[3:] for line in status.splitlines() if line.startswith("??") and ".team" not in line))
        checks.append(("code untouched", changed == [path], "changed: " + ", ".join(changed[:5])
                       if changed != [path] else ""))
    elif run_tests and case.get("test"):
        missing = missing_tools(case)
        if missing:
            checks.append(("tests pass", False, "{} not on PATH: install it, then rerun check".format(
                ", ".join(missing))))
        else:
            res = subprocess.run(case["test"], shell=True, cwd=clone, capture_output=True, text=True)
            checks.append(("tests pass", res.returncode == 0, "`{}`: {}".format(case["test"], failure_line(
                res.stdout + res.stderr) if res.returncode else "")))
    return checks


def missing_tools(case):
    return [t for t in case.get("tools", ()) if not shutil.which(t)]


def failure_line(output):
    """The first line that names a failure (node's `not ok`, go's `--- FAIL`, a shell error), else the last."""
    lines = [line.strip() for line in output.strip().splitlines() if line.strip()]
    for line in lines:
        if line.startswith(("not ok", "--- FAIL", "FAIL", "Error", "error")) or "not found" in line:
            return line[:160]
    return lines[-1][:160] if lines else ""


def run_records(clone, key):
    """run[key] of every run the plugin recorded in the clone, live or in history, when it is a dict."""
    records = []
    folder = os.path.join(clone, ".team", "runs")
    for sub in (folder, os.path.join(folder, "history")):
        if not os.path.isdir(sub):
            continue
        for name in sorted(n for n in os.listdir(sub) if n.endswith(".json")):
            try:
                with open(os.path.join(sub, name)) as f:
                    record = (json.load(f) or {}).get(key)
            except (OSError, ValueError, AttributeError):
                continue
            if isinstance(record, dict):
                records.append(record)
    return records


def review_findings(clone):
    """Non-refuted findings of every review the plugin recorded in the clone (run["review"]["findings"])."""
    return [f for review in run_records(clone, "review") if isinstance(review.get("findings"), list)
            for f in review["findings"] if isinstance(f, dict)]


def council_problem(clone):
    """Why the council of this clone is not a clean decision, or "" (smoke test 2026-12-12: a seat lost to its
    schema left 2 proposals and a seeded tie)."""
    councils = run_records(clone, "council")
    if not councils:
        return "no council recorded"
    last = councils[-1]
    if last.get("status") != "decided":
        return "status " + str(last.get("status"))
    if len(last.get("mapping") or {}) < 3:
        return "only {} proposals".format(len(last.get("mapping") or {}))
    if last.get("tie_break") == "seed":
        return "winner chosen by seed"
    return ""


def describe_session(cost):
    if not cost:
        return "no transcript found"
    t = cost["tokens"]
    total = sum(t.values())
    return "{:,} tokens ({:,} output), {} model calls, {} sub-agents, {} min".format(
        total, t.get("output_tokens", 0), cost["model_calls"], cost["subagents"], round(cost["wall_seconds"] / 60))


def report(results, plugin_version=None):
    lines = ["# Smoke test", "", "Date: {}. Plugin: {}.".format(datetime.date.today().isoformat(),
                                                                 plugin_version or "version not found"), ""]
    lines += ["| Case | Result | Failed checks | Session |", "|---|---|---|---|"]
    for case_id, checks, cost in results:
        failed = [c for c in checks if not c[1]]
        lines.append("| {} | {} | {} | {} |".format(case_id, "pass" if not failed else "FAIL",
                                                     "; ".join("{} ({})".format(c[0], c[2]) if c[2] else c[0]
                                                               for c in failed) or "", describe_session(cost)))
    lines += ["", "## Details", ""]
    for case_id, checks, _ in results:
        lines.append("**{}**".format(case_id))
        lines += ["- {} {}{}".format("ok  " if ok else "FAIL", name, ": " + detail if detail else "")
                  for name, ok, detail in checks]
        lines.append("")
    return "\n".join(lines)


def installed_plugin():
    """The installed multi-agent-patterns entry of `claude plugin list --json` ({id, version, enabled, ...}), or None."""
    try:
        res = subprocess.run(["claude", "plugin", "list", "--json"], capture_output=True, text=True)
        plugins = json.loads(res.stdout) if res.returncode == 0 else []
    except (OSError, ValueError):
        return None
    return next((p for p in plugins if isinstance(p, dict) and p.get("id") == dogfood.PLUGIN_ID), None)


def installed_version():
    plugin = installed_plugin()
    return plugin.get("version") if plugin else None


def check(only=None, run_tests=True):
    state = load_state()
    results = []
    for case_id in selected(only):
        clone = (state.get(case_id) or {}).get("clone") or os.path.join(smoke_dir(), case_id)
        if not os.path.isdir(clone):
            continue
        results.append((case_id, check_case(case_id, clone, run_tests), dogfood.session_cost(clone)))
    if not results:
        raise Error("no case clone found in {} (run smoke.py start first)".format(smoke_dir()))
    text = report(results, installed_version())
    path = os.path.join(smoke_dir(), "report.md")
    with open(path, "w") as f:
        f.write(text + "\n")
    print(text)
    print("\nWritten to " + path)
    return 0 if all(ok for _, checks, _ in results for _, ok, _ in checks) else 1


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    s = sub.add_parser("start")
    s.add_argument("--only", nargs="+")
    s.add_argument("--no-launch", action="store_true")
    c = sub.add_parser("check")
    c.add_argument("--only", nargs="+")
    c.add_argument("--no-tests", action="store_true")
    a = p.parse_args(argv)
    try:
        if a.cmd == "list":
            for case_id, case in CASES.items():
                print("{:<16} {}  {}".format(case_id, case["url"].split("/")[-1][:-4], case["prompt"][:70]))
            return 0
        if a.cmd == "start":
            start(a.only, launch=not a.no_launch)
            return 0
        return check(a.only, run_tests=not a.no_tests)
    except Error as e:
        print("smoke.py: " + str(e), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
