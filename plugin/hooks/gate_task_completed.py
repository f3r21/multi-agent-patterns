#!/usr/bin/env python3
"""Pattern 1 completion gate (ADR-0001): an [IMPL] task completes only with a hook-persisted
verifier PASS whose diff hash equals the current one, and which matches the latest verifier
result in the workflow journal (outside the project tree, so a Bash-forged .team/ file fails). Ported from
prototypes/teams-lab/hooks/gate_task_completed.py; the git-status ownership backstop arrives
with Pattern 2 (M2)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import run_state as rs  # noqa: E402
from lib.diff_hash import diff_hash  # noqa: E402
from lib.journal import check_pass  # noqa: E402

payload = rs.read_payload()
run = rs.guarded_run(payload)
if run is None or run.get("pattern") == rs.EPHEMERAL:
    sys.exit(0)
if "[IMPL]" not in (payload.get("task_subject") or ""):
    sys.exit(0)
verdict = run.get("verdict") or {}
current = diff_hash(rs.project_root(payload))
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
