"""Run state for pattern runs (ADR-0008).

A run is keyed by session_id and lives in <root>/.team/runs/<session_id>.json. Only hooks and
run_ctl.py write it. Every gate starts with guarded_run(payload): no active run -> the gate
exits 0 (ordinary work is never blocked); unreadable state inside a run -> exit 2."""
import contextlib
import fcntl
import json
import os
import sys
import time

PREFIX = "multi-agent-patterns:"
HOOKS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUN_CTL = os.path.join(HOOKS_DIR, "run_ctl.py")
# Workflows that open an ephemeral run when launched outside a pattern run. Each one keeps its
# launch in pending_<name>, and the run ends once no pending_* is left.
EPHEMERAL = ("verify", "review")


class StateError(Exception):
    pass


def config():
    with open(os.path.join(HOOKS_DIR, "config.json")) as f:
        return json.load(f)


def project_root(payload=None):
    return os.environ.get("CLAUDE_PROJECT_DIR") or (payload or {}).get("cwd") or os.getcwd()


def runs_dir(root):
    return os.path.join(root, ".team", "runs")


def run_path(root, sid):
    return os.path.join(runs_dir(root), "{}.json".format(sid))


def block(message):
    print("Blocked: " + message, file=sys.stderr)
    sys.exit(2)


def emit_context(event, text):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}))


def run_ctl_command(sub, *args):
    return 'python3 "{}" {} {}'.format(RUN_CTL, sub, " ".join(args)).strip()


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
    return time.time() - float(run["started_at"]) < config()["ttl_hours"] * 3600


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


def start(root, sid, pattern, cwd):
    with locked(root):
        existing = load_run(root, sid)
        if is_live(existing):
            raise StateError("a run is already active for session {} (pattern {})".format(sid, existing.get("pattern")))
        run = {
            "run_id": sid,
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


def end(root, sid):
    def _end(run):
        run["status"] = "ended"
        run["ended_at"] = time.time()
    return update(root, sid, _end)


def adopt(root, new_sid, parent_sid):
    """Re-key the parent's live run to new_sid (a fork). The parent entry is kept as 'adopted'."""
    with locked(root):
        parent = load_run(root, parent_sid)
        if not is_live(parent):
            raise StateError("session {} has no active run to adopt".format(parent_sid))
        if is_live(load_run(root, new_sid)):
            raise StateError("session {} already has an active run".format(new_sid))
        run = dict(parent)
        run["session_id"] = new_sid
        run["adopted_from"] = parent_sid
        _write(root, new_sid, run)
        parent["status"] = "adopted"
        parent["adopted_by"] = new_sid
        _write(root, parent_sid, parent)
        return run
