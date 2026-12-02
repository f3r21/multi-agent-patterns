#!/usr/bin/env python3
"""Pattern 1 completion gate (ADR-0001): an [IMPL] task completes only with a hook-persisted
verifier PASS whose diff hash equals the current one, and which matches the latest verifier
result in the workflow journal (outside the project tree, so a Bash-forged .team/ file fails). Ported from
prototypes/teams-lab/hooks/gate_task_completed.py.

Pattern 2 backstop (ADR-0002): when the run has lanes, any task completes only if every changed
file belongs to some lane, whatever tool changed it (Bash writes bypass the Edit/Write gate). In a
shared tree git cannot say which lane changed a file, so this is a union check.

Pattern 7 (ADR-0007): in a super-team run an [IMPL] task also needs a review APPROVE; once every gate passed,
the task is marked done for its lane (lib/super_team.py complete_task), which COORDINATOR.md renders."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import run_state as rs  # noqa: E402
from lib import ownership  # noqa: E402
from lib.diff_hash import changed_files, diff_hash  # noqa: E402
from lib.journal import check_pass  # noqa: E402
from lib import super_team  # noqa: E402

payload = rs.read_payload()
run = rs.guarded_run(payload)
if run is None or run.get("pattern") in rs.EPHEMERAL:
    sys.exit(0)
owners = run.get("owners") or {}
if owners:
    stray = [f for f in changed_files(rs.project_root(payload))
             if not any(ownership.owns(p, f) for p in owners.values())]
    if stray:
        rs.block("changed files outside every lane's ownership: {}. Revert them, or have the lead "
                 "reassign a lane's scope.".format(", ".join(stray[:10])))
if "[IMPL]" not in (payload.get("task_subject") or ""):
    sys.exit(0)
verdict = run.get("verdict") or {}
current = diff_hash(rs.project_root(payload), super_team.diff_base(run))
if verdict.get("verdict") != "PASS":
    rs.block("[IMPL] tasks need a verifier PASS before completion. Launch a fresh "
             "multi-agent-patterns:verify workflow and fix its findings.")
if verdict.get("diff_sha") != current:
    rs.block("Stale verdict: the PASS was for diff {} but the code is now {}. Launch a fresh "
             "multi-agent-patterns:verify workflow to re-verify.".format(str(verdict.get("diff_sha"))[:12], current[:12]))
problem = check_pass(payload, verdict)
if problem:
    rs.block("the PASS could not be confirmed against the workflow journal: {}. Launch a fresh "
             "multi-agent-patterns:verify workflow.".format(problem))
if super_team.active(run):
    problem = super_team.review_problem(run, current)
    if problem:
        rs.block(problem)
    # Every gate passed: record the task for its lane's progress in COORDINATOR.md (lib/super_team.py).
    try:
        rs.update(rs.project_root(payload), payload["session_id"],
                  lambda r: super_team.complete_task(r, payload.get("task_id"), payload.get("teammate_name")))
    except rs.StateError as e:
        rs.block(str(e))
