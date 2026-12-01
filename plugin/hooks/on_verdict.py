#!/usr/bin/env python3
"""UserPromptSubmit: persist the /verify verdict from its <task-notification> (ADR-0001).

The verdict is accepted only if the notification's tool-use-id (and task-id) match pending_verify,
its status is completed, the <result> validates against the verdict schema and the diff hash is
unchanged since launch. Any other notification is ignored. This hook is the only writer of verdicts."""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import run_state as rs  # noqa: E402
from lib.diff_hash import diff_hash  # noqa: E402

SEVERITIES = ("blocker", "major", "nit")
BLOCKING = ("blocker", "major")


def tag(text, name):
    m = re.search(r"<{0}>(.*?)</{0}>".format(name), text, re.S)
    return m.group(1).strip() if m else None


def valid_verdict(obj):
    if not isinstance(obj, dict) or obj.get("verdict") not in ("PASS", "FAIL"):
        return False
    findings = obj.get("findings")
    if not isinstance(findings, list):
        return False
    for f in findings:
        if not (isinstance(f, dict) and isinstance(f.get("file"), str) and isinstance(f.get("issue"), str)
                and f.get("severity") in SEVERITIES
                and (f.get("line") is None or (isinstance(f.get("line"), int) and not isinstance(f.get("line"), bool)))):
            return False
    return True


payload = rs.read_payload()
prompt = payload.get("prompt") or ""
if "<task-notification>" not in prompt:
    sys.exit(0)
run = rs.guarded_run(payload)
pending = (run or {}).get("pending_verify")
if not pending or tag(prompt, "tool-use-id") != pending.get("tool_use_id"):
    sys.exit(0)
if pending.get("task_id") and tag(prompt, "task-id") != pending.get("task_id"):
    sys.exit(0)

root, sid = rs.project_root(payload), payload["session_id"]
max_rounds = rs.config()["max_rounds"]
status = tag(prompt, "status")
try:
    result = json.loads(tag(prompt, "result") or "")
except ValueError:
    result = None
current = diff_hash(root)

if status != "completed":
    message = "Verification did not complete (status: {}). No verdict recorded; launch /verify again.".format(status)
    verdict = None
elif not valid_verdict(result):
    message = "Verification result does not match the verdict schema. No verdict recorded; launch /verify again."
    verdict = None
elif current != pending.get("diff_sha"):
    message = ("Verdict discarded: the code changed during verification (diff {} -> {}). "
               "Launch a fresh /verify.".format(str(pending.get("diff_sha"))[:12], current[:12]))
    verdict = None
else:
    verdict = {"verdict": result["verdict"], "findings": result["findings"],
               "diff_sha": current, "tool_use_id": pending.get("tool_use_id"),
               "wf_run_id": pending.get("wf_run_id")}
    # A PASS with a blocker or major finding is a FAIL (also enforced in verify.js; this covers a
    # result that did not come through it).
    if verdict["verdict"] == "PASS" and any(f["severity"] in BLOCKING for f in verdict["findings"]):
        verdict.update(verdict="FAIL", coerced=True)
    elif result.get("coerced") is True:
        verdict["coerced"] = True
    message = None


def apply(r):
    r["pending_verify"] = None
    if verdict is not None:
        r["iterations"] = int(r.get("iterations") or 0) + 1
        r["verdict"] = dict(verdict, round=r["iterations"])
    if r.get("pattern") == rs.EPHEMERAL:
        r["status"] = "ended"


try:
    updated = rs.update(root, sid, apply)
except rs.StateError as e:
    rs.block(str(e))

if verdict is not None:
    n = updated["iterations"]
    if verdict["verdict"] == "PASS":
        message = "Verifier verdict PASS recorded for diff {} (round {}). Any later edit invalidates it.".format(current[:12], n)
    else:
        message = "Verifier verdict FAIL recorded (round {}/{}). Findings: {}".format(
            n, max_rounds, json.dumps(verdict["findings"]))
        if verdict.get("coerced"):
            message += " (The verifier said PASS, but a blocker or major finding makes it FAIL.)"
        if n >= max_rounds and updated.get("pattern") != rs.EPHEMERAL:
            message += (" max_rounds reached: stop iterating and escalate to the human with these findings.")
rs.emit_context("UserPromptSubmit", message)
