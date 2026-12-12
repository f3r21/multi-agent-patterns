#!/usr/bin/env python3
"""Start a pattern run (ADR-0008 §2) and capture the diff hash before /verify or /review runs
(ADR-0001, ADR-0005). Before /lanes runs, validate its lanes and base, create one worktree per
lane at the path the workflow computes, and record the owners and the worktrees (ADR-0002). Before
/best-of-n runs, validate its args and create one worktree per live candidate; before
/best-of-n-select runs, refuse args that differ from the hook's record (ADR-0003, lib/best_of_n.py).
Before /council runs, validate its args and record its seed and seats, from which the notification
hook re-derives the labels and re-counts the vote (ADR-0004, lib/council.py).

A plugin workflow launched other than by name (a resume, or a copy of its script via scriptPath or
script) is refused, run or no run: it would skip this hook and the result hook (run wf_45c234f9-11e).

Confirmation gate (ADR-0011): outside an active run, a pattern Workflow or pattern Skill is refused unless
the user's latest prompt names that pattern (on_verdict.py records it). The recommender and fleet skills
open no run and are never gated.

Escalation (ADR-0001): while the session has a max_rounds escalation (written by on_verdict.py), a verify
launch or a build-verify run is refused, run or no run, until the user's next prompt clears it.

Git (ADR-0008 amendment 2026-12-12): every pattern but council is refused outside a git work tree, where
the diff hash would be constant.

Events: UserPromptExpansion (typed plugin command) and PreToolUse on Skill|Workflow (model call).
Only names with the multi-agent-patterns: prefix count; everything else exits 0 untouched."""
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import run_state as rs  # noqa: E402
from lib.diff_hash import diff_hash  # noqa: E402
from lib import best_of_n as bon  # noqa: E402
from lib import council  # noqa: E402
from lib import lanes  # noqa: E402
from lib import sandbox_check  # noqa: E402
from lib import super_team  # noqa: E402
from lib import trigger  # noqa: E402
from lib import worktrees as wt  # noqa: E402


def workflow_args(tool_input):
    args = tool_input.get("args")
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return {}
    return args if isinstance(args, dict) else {}


# Blocked while the session has a max_rounds escalation (ADR-0001); only the user's next prompt clears it.
ESCALATION_GATED = ("verify", "build-verify")
# Patterns that work outside git: a council only decides, it hashes no diff and touches no worktree.
NO_GIT = ("council",)

META = re.compile(r"export const meta = \{.*?\bname:\s*'([^']*)'.*?\bdescription:\s*'([^']*)'", re.S)
WORKFLOWS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "workflows")


def plugin_workflow(tool_input):
    """The plugin workflow name whose meta (name and description) the scriptPath or inline script carries,
    else None. A copy with an edited description passes: this guards against drift, not tampering."""
    script = tool_input.get("script")
    if not isinstance(script, str):
        try:
            with open(tool_input.get("scriptPath") or "") as f:
                script = f.read()
        except (OSError, TypeError, ValueError):
            return None
    m = META.search(script)
    for path in glob.glob(os.path.join(WORKFLOWS, "*.js")) if m else ():
        with open(path) as f:
            own = META.search(f.read())
        if own and own.groups() == m.groups():
            return m.group(1)
    return None


def deny(short, reason):
    rs.block("{} not launched: {}".format(short, reason))


def refuse_unnamed(short):
    deny(short, 'plugin pattern workflows must be launched by name (Workflow name "{0}{1}") without '
                'scriptPath, script or resumeFromRunId, so the plugin hooks can check and record them. '
                'Relaunch it by name with the same args.'.format(rs.PREFIX, short))


def unblock(short):
    pattern = trigger.GATED[short]
    return ('Recommend it with the {0}multi-agent-patterns skill and let the user confirm: their message must '
            'name the pattern (for example "{1}") or type /{0}{2}.'.format(
                rs.PREFIX, trigger.ALIASES[pattern][0], short))


def confirmation_gate(payload, short):
    """ADR-0011: outside an active run, a pattern launch needs the user's latest prompt to name the pattern.
    Runs after refuse_unnamed (a copy or a resume is refused even when confirmed) and before guarded_run and
    every side effect (run start, worktrees). An unreadable record is never overwritten here: it may hold
    an active run."""
    sid = payload.get("session_id")
    if not sid:
        deny(short, "the hook payload has no session_id, so the user's confirmation cannot be read. "
             + unblock(short))
    root = rs.project_root(payload)
    try:
        if rs.active_run(payload):
            return
        named = rs.named_in_last_prompt(root, sid)
    except rs.StateError as e:
        deny(short, "{}. The user must delete {} (the hooks never overwrite it: it may hold an active run). "
             "Then: {}".format(e, rs.run_path(root, sid), unblock(short)))
    if trigger.GATED[short] not in named:
        deny(short, "the user's latest message does not name the '{}' pattern. {}".format(
            trigger.GATED[short], unblock(short)))


payload = rs.read_payload()
event = payload.get("hook_event_name")
if event == "UserPromptExpansion":
    if payload.get("command_source") != "plugin":
        sys.exit(0)
    name = payload.get("command_name") or ""
else:
    tool_input = payload.get("tool_input") or {}
    name = (tool_input.get("skill") if payload.get("tool_name") == "Skill" else tool_input.get("name")) or ""
    if payload.get("tool_name") == "Workflow" and not name:
        copied = plugin_workflow(tool_input)
        if copied:
            refuse_unnamed(copied)
if not name.startswith(rs.PREFIX):
    sys.exit(0)
short = name[len(rs.PREFIX):]
if short in trigger.NO_RUN:
    sys.exit(0)  # the recommender and the fleet skill launch nothing: no run, no gate (ADR-0011)
if payload.get("tool_name") == "Workflow" and (payload.get("tool_input") or {}).get("resumeFromRunId"):
    refuse_unnamed(short)
if event == "PreToolUse" and short in trigger.GATED:
    confirmation_gate(payload, short)  # a typed command (UserPromptExpansion) is the user's word
# A typed /verify or /review cannot bind a tool_use_id, so only the Workflow tool call opens its run.
if short in rs.EPHEMERAL and event == "UserPromptExpansion":
    sys.exit(0)

root, sid = rs.project_root(payload), payload.get("session_id")
if short not in NO_GIT:
    no_git = rs.git_problem(root)
    if no_git:
        rs.block("{} not launched: {}. Its guarantees are bound to the git diff (ADR-0001, ADR-0008): run "
                 "`git init` and commit, or open Claude Code inside a git repository.".format(short, no_git))
escalated = rs.escalation(root, sid) if sid and short in ESCALATION_GATED else None
if escalated is not None:
    rs.block("{} not launched: the verify loop reached max_rounds (round {}) with FAIL, findings: {}. Stop and "
             "ask the user how to proceed; new verifications in this session stay blocked until the user's next "
             "message (ADR-0001).".format(short, escalated.get("round", "?"), json.dumps(escalated.get("findings"))))
run = rs.guarded_run(payload)
if payload.get("tool_name") == "Workflow":
    launch_args = workflow_args(payload.get("tool_input") or {})
    if super_team.active(run):
        problem = super_team.workflow_problem(run, short, launch_args, rs.run_setting(run, "max_rounds"))
    else:
        problem = super_team.diff_base_problem(run, launch_args) if short in ("verify", "review") else None
    if problem:
        rs.block("{} not launched: {}".format(short, problem))
notes = []
owners = None
pending = None
sandbox, warning = None, None
if run is None:
    # Is the sandbox protecting this run's control files? (ADR-0008, M2 sandbox spike.) The warning
    # goes to the user (systemMessage), not to the model, so it never steers the agent.
    mode = rs.config().get("sandbox_check", "warn")
    sandbox = dict(sandbox_check.evaluate(root), mode=mode)
    if not sandbox["ok"]:
        if mode == "strict":
            rs.block(sandbox_check.message(sandbox, mode))
        warning = sandbox_check.message(sandbox, mode)
if short == council.NAME and payload.get("tool_name") == "Workflow":
    launched, problem = council.launch_problem(workflow_args(payload.get("tool_input") or {}))
    if problem:
        rs.block("council not launched: {}".format(problem))
    pending = dict(launched, tool_use_id=payload.get("tool_use_id"))
elif short in rs.WORKTREE_WORKFLOWS and payload.get("tool_name") == "Workflow":
    args = workflow_args(payload.get("tool_input") or {})
    if short == bon.SEL:
        problem = bon.select_problem(run, args)
        if problem:
            rs.block("{} not launched: {}".format(short, problem))
        pending = dict(run["pending_" + bon.SEL], tool_use_id=payload.get("tool_use_id"))
    else:
        if short == bon.GEN:
            plan, problem = bon.launch_problem(root, args)
            names = list(plan["live"]) if plan else []
        else:
            owners, problem = lanes.launch_problem(root, args)
            names = list(owners or [])
        if problem:
            rs.block("{} not launched: {}".format(short, problem))
        # A previous launch in this run that never reported leaves its worktrees behind: remove them.
        wt.remove(root, wt.pending_worktrees(run, rs.WORKTREE_WORKFLOWS))
        problem = bon.paths_problem(root, args["base_sha"]) if short == bon.GEN else None
        trees, problem = (None, problem) if problem else wt.create(root, args["base_sha"], names)
        if problem:
            rs.block("{} not launched: {}".format(short, problem))
        if short == bon.GEN:
            pending = bon.generate_pending(payload.get("tool_use_id"), args, plan, trees)
        else:
            pending = {"tool_use_id": payload.get("tool_use_id"), "base_sha": args["base_sha"], "worktrees": trees}
try:
    if run is None:
        started = rs.start(root, sid, short, payload.get("cwd"))
        rs.update(root, sid, lambda r: r.update(sandbox=sandbox))
        if short not in rs.EPHEMERAL:
            notes.append(
                "Pattern run '{}' started (run_id {}). Hook gates are active for this session. "
                "When the pattern is done, end the run with: {}".format(
                    short, started["run_id"], rs.run_ctl_command(root, "end", "--session", sid)))
    elif run.get("pattern") in rs.EPHEMERAL and short not in rs.EPHEMERAL:
        # A real pattern takes over an ephemeral verify/review run.
        rs.update(root, sid, lambda r: r.update(pattern=short))
    if short == super_team.PATTERN and (run is None or run.get("pattern") in rs.EPHEMERAL):
        # ADR-0007: verdicts in this run are bound to base_sha..working tree, commits between rounds included.
        base = wt.head(root)
        rs.update(root, sid, lambda r: r.update(base_sha=base))
        if base:
            notes.append("Base commit for this run: {0}. Pass \"diff_base\": \"{0}\" in the args of every verify "
                         "and review, so they cover the whole run.".format(base))
    if short == bon.GEN and pending is not None:
        # A new generate launch replaces a Best of N that never reached its select result.
        rs.update(root, sid, lambda r: bon.abandon(r).update({"pending_" + short: pending}))
    elif pending is not None:
        rs.update(root, sid, lambda r: r.update({"pending_" + short: pending,
                                                 "owners": dict(r.get("owners") or {}, **(owners or {}))}))
        if short == council.NAME and super_team.active(run):
            rs.update(root, sid, lambda r: super_team.count_council(r, pending["original_task"]))
    elif short in rs.EPHEMERAL and event == "PreToolUse":
        sha = diff_hash(root, super_team.diff_base(run))
        rs.update(root, sid, lambda r: r.update({"pending_" + short: {
            "tool_use_id": payload.get("tool_use_id"), "diff_sha": sha}}))
except rs.StateError as e:
    if pending is not None and short not in (bon.SEL, council.NAME):
        wt.remove(root, list(trees.values()))
    rs.block(str(e))
if notes or warning:
    rs.emit_context(event, " ".join(notes), system_message=warning)
