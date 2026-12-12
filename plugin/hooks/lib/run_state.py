"""Run state for pattern runs (ADR-0008).

A session's current run lives in <root>/.team/runs/<session_id>.json, so every gate looks it up by
session_id. Each run has its own run_id (<session_id>-<n>). When a session starts a new run, the
previous, no longer live run is moved to <root>/.team/runs/history/<run_id>@<session_id>.json, so
consecutive runs never overwrite each other. Only hooks and run_ctl.py write these files. Every gate starts with guarded_run(payload): no active run -> the gate
exits 0 (ordinary work is never blocked); unreadable state inside a run -> exit 2."""
import contextlib
import fcntl
import json
import os
import shlex
import subprocess
import sys
import time

PREFIX = "multi-agent-patterns:"
HOOKS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUN_CTL = os.path.join(HOOKS_DIR, "run_ctl.py")
# Workflows that open an ephemeral run when launched outside a pattern run. Each one keeps its
# launch in pending_<name>, and the run ends once no pending_* is left.
EPHEMERAL = ("verify", "review", "lanes", "best-of-n", "best-of-n-select", "council")
# Of those, the ones whose agents work in worktrees and whose result a hook applies (ADR-0002, ADR-0003).
WORKTREE_WORKFLOWS = ("lanes", "best-of-n", "best-of-n-select")
# Status of a session record that holds no run, only what the user's latest prompt named (ADR-0011).
IDLE = "idle"


class StateError(Exception):
    pass


# Options a user sets in /config (plugin.json userConfig). Claude Code exports each one to hook processes as
# CLAUDE_PLUGIN_OPTION_<KEY>; an unset, empty or invalid value keeps the config.json default.
OPTIONS = ("ttl_hours", "max_rounds", "sandbox_check", "routing_hint")
# Settings frozen into a run at its start, so every reader of the run (hooks, and run_ctl.py, which Claude runs
# through Bash without the option variables) applies the same values for the whole run.
RUN_SETTINGS = ("ttl_hours", "max_rounds")


def _option(key, raw):
    """The parsed value of option `key` from its environment string, or None when it is not a valid value."""
    raw = raw.strip()
    try:
        if key == "ttl_hours":
            value = float(raw)
            return value if value > 0 else None
        if key == "max_rounds":
            value = int(float(raw))
            return value if value >= 1 and value == float(raw) else None
    except ValueError:
        return None
    if key == "sandbox_check":
        return raw if raw in ("warn", "strict") else None
    if key == "routing_hint":
        return {"true": True, "1": True, "yes": True, "false": False, "0": False, "no": False}.get(raw.lower())
    return None


def config():
    with open(os.path.join(HOOKS_DIR, "config.json")) as f:
        cfg = json.load(f)
    for key in OPTIONS:
        raw = os.environ.get("CLAUDE_PLUGIN_OPTION_" + key.upper())
        value = _option(key, raw) if raw else None
        if value is not None:
            cfg[key] = value
    return cfg


def run_setting(run, key):
    """A setting frozen into the run at start (RUN_SETTINGS), or the current config for a run without one."""
    frozen = (run or {}).get("settings")
    if isinstance(frozen, dict) and key in frozen:
        return frozen[key]
    return config()[key]


def project_root(payload=None):
    """The project's main checkout. Never a linked git worktree: an agent working in one could plant a
    .team/ of its own there, and that must never be read as run state."""
    return main_checkout(os.environ.get("CLAUDE_PROJECT_DIR") or (payload or {}).get("cwd") or os.getcwd())


def main_checkout(path):
    """path itself, unless it lies inside a linked git worktree: then the main checkout's root. Cheap for
    ordinary repos: git runs only when the nearest .git is a file (worktrees and submodules)."""
    probe = os.path.abspath(path)
    while True:
        dot_git = os.path.join(probe, ".git")
        if os.path.isdir(dot_git):
            return path
        if os.path.isfile(dot_git):
            break
        parent = os.path.dirname(probe)
        if parent == probe:
            return path
        probe = parent
    res = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir"],
                         cwd=probe, capture_output=True, text=True)
    lines = res.stdout.split()
    if res.returncode != 0 or len(lines) != 2 or lines[0] == lines[1]:
        return path  # a submodule, or not a repository after all
    return os.path.dirname(lines[1])


def team_dir(root):
    """<root>/.team, created on first use with a .gitignore that ignores everything in it, so run state never
    shows in the user's git status and a `git add -A` never commits it (the user's own .gitignore is left alone)."""
    d = os.path.join(root, ".team")
    os.makedirs(d, exist_ok=True)
    ignore = os.path.join(d, ".gitignore")
    if not os.path.exists(ignore):
        tmp = "{}.tmp.{}".format(ignore, os.getpid())
        with open(tmp, "w") as f:
            f.write("# Written by the multi-agent-patterns plugin: run state, never committed.\n*\n")
        os.replace(tmp, ignore)
    return d


def git_problem(root):
    """None if root is inside a git work tree; otherwise why a pattern cannot run there. Outside git the diff
    hash has no diff to hash: it stays constant, so a verdict would survive any later edit (ADR-0001)."""
    try:
        res = subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], cwd=root, capture_output=True)
    except OSError:
        return "git could not run in {} (is it installed and on PATH?)".format(root)
    if res.returncode != 0 or res.stdout.decode().strip() != "true":
        return "{} is not inside a git repository".format(root)
    return None


def runs_dir(root):
    return os.path.join(root, ".team", "runs")


def run_path(root, sid):
    return os.path.join(runs_dir(root), "{}.json".format(sid))


def history_dir(root):
    return os.path.join(runs_dir(root), "history")


def history_path(root, run_id, sid):
    # An adopted run keeps its run_id under two sessions (the parent's entry and the fork's), so the
    # session is part of the name.
    return os.path.join(history_dir(root), "{}@{}.json".format(run_id, sid))


def block(message):
    print("Blocked: " + message, file=sys.stderr)
    sys.exit(2)


def emit_context(event, text, system_message=None):
    out = {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}} if text else {}
    if system_message:
        out["systemMessage"] = system_message  # shown to the user, not to the model
    if out:
        print(json.dumps(out))


def run_ctl_command(root, sub, *args):
    """The exact command a hook gives the lead. It names the project root: the Bash tool does not get
    CLAUDE_PROJECT_DIR and keeps the lead's last cd, so run_ctl cannot rely on its cwd (P1 run 1)."""
    return 'python3 "{}" --root {} {} {}'.format(RUN_CTL, shlex.quote(root), sub, " ".join(args)).strip()


def load_run(root, sid):
    path = run_path(root, sid)
    if not os.path.exists(path):
        return None
    try:
        with open(path) as f:
            run = json.load(f)
    except (OSError, ValueError) as e:
        raise StateError("unreadable run state {}: {}".format(path, e))
    if not isinstance(run, dict) or "status" not in run or "started_at" not in run:
        raise StateError("malformed run state {}".format(path))
    return run


def is_live(run):
    if run is None or run.get("status") != "active":
        return False
    return time.time() - float(run["started_at"]) < float(run_setting(run, "ttl_hours")) * 3600


def active_runs(root):
    """All live runs under root, as (session_id, run). Unreadable files raise StateError."""
    d = runs_dir(root)
    if not os.path.isdir(d):
        return []
    out = []
    for name in sorted(os.listdir(d)):
        if name.endswith(".json"):
            sid = name[:-5]
            run = load_run(root, sid)
            if is_live(run):
                out.append((sid, run))
    return out


def read_payload():
    """Parse the hook payload from stdin. If it does not parse, fail closed only when some run
    is active under the project dir (we cannot tell which session sent it)."""
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise ValueError("payload is not an object")
        return payload
    except ValueError as e:
        try:
            live = active_runs(project_root())
        except StateError:
            live = True
        if live:
            block("unparseable hook payload during an active pattern run ({}).".format(e))
        sys.exit(0)


def active_run(payload):
    run = load_run(project_root(payload), payload["session_id"])
    return run if is_live(run) else None


def guarded_run(payload):
    """The common guard: the live run for this session, None outside a run, exit 2 on bad state."""
    if not payload.get("session_id"):
        # Without a session id we cannot tell which run applies: fail closed if any is active here.
        try:
            live = active_runs(project_root(payload))
        except StateError:
            live = True
        if live:
            block("hook payload without session_id during an active pattern run.")
        sys.exit(0)
    try:
        return active_run(payload)
    except StateError as e:
        block(str(e))


@contextlib.contextmanager
def locked(root):
    team_dir(root)
    d = runs_dir(root)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, ".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def _write(root, sid, run):
    path = run_path(root, sid)
    tmp = "{}.tmp.{}".format(path, os.getpid())
    with open(tmp, "w") as f:
        json.dump(run, f, indent=2, sort_keys=True)
    os.replace(tmp, path)


def _run_number(run_id, sid):
    """n for a run_id of the form <sid>-<n>; 0 for a legacy run_id equal to the session id."""
    if run_id == sid:
        return 0
    prefix, _, n = (run_id or "").rpartition("-")
    return int(n) if prefix == sid and n.isdigit() else None


def _next_run_id(root, sid, existing):
    numbers = [0]
    if existing is not None:
        numbers.append(_run_number(existing.get("run_id"), sid))
    d = history_dir(root)
    if os.path.isdir(d):
        for name in os.listdir(d):
            run_id, at, owner = name[:-5].rpartition("@")
            if name.endswith(".json") and at and owner == sid:
                numbers.append(_run_number(run_id, sid))
    return "{}-{}".format(sid, max(n for n in numbers if n is not None) + 1)


def _archive(root, sid, run):
    """Move a session's no longer live run to history/. A run still marked active is past its TTL."""
    if run.get("status") == "active":
        run = dict(run, status="expired")
    os.makedirs(history_dir(root), exist_ok=True)
    path = history_path(root, run.get("run_id") or sid, sid)
    tmp = "{}.tmp.{}".format(path, os.getpid())
    with open(tmp, "w") as f:
        json.dump(run, f, indent=2, sort_keys=True)
    os.replace(tmp, path)
    os.remove(run_path(root, sid))


def start(root, sid, pattern, cwd):
    with locked(root):
        existing = load_run(root, sid)
        if is_live(existing):
            raise StateError("a run is already active for session {} (pattern {})".format(sid, existing.get("pattern")))
        run_id = _next_run_id(root, sid, existing)
        if existing is not None and existing.get("status") != IDLE:
            _archive(root, sid, existing)  # an idle record is not a run: it is replaced, never archived
        run = {
            "run_id": run_id,
            "session_id": sid,
            "pattern": pattern,
            "status": "active",
            "started_at": time.time(),
            "cwd": cwd,
            "owners": {},
            "pending_verify": None,
            "pending_review": None,
            "verdict": None,
            "iterations": 0,
        }
        cfg = config()
        run["settings"] = {key: cfg[key] for key in RUN_SETTINGS}
        # The user's latest prompt is still the latest after a run starts or ends: keep what it named, so a
        # relaunch a hook asks for needs no new prompt (ADR-0011).
        for key in ("prompt_named", "prompt_at"):
            if existing is not None and key in existing:
                run[key] = existing[key]
        _write(root, sid, run)
        return run


def update(root, sid, fn):
    with locked(root):
        run = load_run(root, sid)
        if run is None:
            raise StateError("no run for session {}".format(sid))
        fn(run)
        _write(root, sid, run)
        return run


def note_prompt(root, sid, named):
    """Record which patterns the user's latest prompt names (ADR-0011): names only, never the text. Outside
    a run this is an idle record. Nothing is written when there is nothing to record or to clear, so a
    project where no prompt names a pattern never gets a .team/ directory."""
    named = sorted(named)
    if not named and not os.path.exists(run_path(root, sid)):
        return
    with locked(root):
        record = load_run(root, sid)
        if record is None:
            if not named:
                return
            record = {"session_id": sid, "status": IDLE, "started_at": time.time()}
        elif not named and not record.get("prompt_named"):
            return
        record.update(prompt_named=named, prompt_at=time.time())
        _write(root, sid, record)


def escalation_path(root, sid):
    return os.path.join(root, ".team", "escalations", "{}.json".format(sid))


def escalate(root, sid, record):
    """ADR-0001: the verify loop of a pattern run reached max_rounds with a FAIL. Kept outside the run record,
    so ending the run or starting another one does not clear it; only the user's next prompt does."""
    path = escalation_path(root, sid)
    team_dir(root)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "{}.tmp.{}".format(path, os.getpid())
    with open(tmp, "w") as f:
        json.dump(record, f, indent=2, sort_keys=True)
    os.replace(tmp, path)


def escalation(root, sid):
    """The session's escalation record, or None. An unreadable one still counts as escalated."""
    path = escalation_path(root, sid)
    if not os.path.exists(path):
        return None
    try:
        with open(path) as f:
            record = json.load(f)
    except (OSError, ValueError):
        return {}
    return record if isinstance(record, dict) else {}


def clear_escalation(root, sid):
    with contextlib.suppress(FileNotFoundError):
        os.remove(escalation_path(root, sid))


def named_in_last_prompt(root, sid):
    record = load_run(root, sid)
    return set((record or {}).get("prompt_named") or [])


def end(root, sid):
    def _end(run):
        run["status"] = "ended"
        run["ended_at"] = time.time()
    return update(root, sid, _end)


def adopt(root, new_sid, parent_sid):
    """Re-key the parent's live run to new_sid (a fork), keeping its run_id. The parent entry is
    kept as 'adopted'; a past run of the fork's session is archived first."""
    with locked(root):
        parent = load_run(root, parent_sid)
        if not is_live(parent):
            raise StateError("session {} has no active run to adopt".format(parent_sid))
        previous = load_run(root, new_sid)
        if is_live(previous):
            raise StateError("session {} already has an active run".format(new_sid))
        if previous is not None:
            _archive(root, new_sid, previous)
        run = dict(parent)
        run["session_id"] = new_sid
        run["adopted_from"] = parent_sid
        _write(root, new_sid, run)
        parent["status"] = "adopted"
        parent["adopted_by"] = new_sid
        _write(root, parent_sid, parent)
        return run
