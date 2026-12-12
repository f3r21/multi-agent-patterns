#!/usr/bin/env python3
"""UserPromptSubmit: persist the /verify verdict or the /review result from its <task-notification>
(ADR-0001, ADR-0005), apply the /lanes result (ADR-0002, lib/lanes.py), freeze and apply a
Best of N (ADR-0003, lib/best_of_n.py), or re-count a council and record its decision (ADR-0004,
lib/council.py).

A result is accepted only if the notification's tool-use-id (and task-id) match pending_verify or
pending_review, its status is completed, the <result> validates against that workflow's schema and
the diff hash is unchanged since launch. Any other notification is ignored. This hook is the only
writer of verdicts and reviews, and it re-applies the verdict rules of verify.js and review.js.

The result is read from the workflow record first, <dir of transcript_path>/<session_id>/workflows/
<wf_run_id>.json, which Claude Code writes outside the project tree just before the notification. Its
path comes from the payload and pending_*, never from the notification text. The notification is only
the fallback, for two reasons: it cuts <result> at about 8000 characters (v2.1.333), and it escapes
< and > inside it as &lt; and &gt; (council-mechanics run 3: a 1200-character decision arrived as 1206).
The fallback undoes that escaping before parsing.

Every prompt that is not a notification: record which patterns it names, as names only, in the session's
file (an idle record outside a run), for the confirmation gate of on_run_entry.py (ADR-0011). It also clears
the session's max_rounds escalation: a FAIL at max_rounds in a pattern run writes it, and on_run_entry.py
refuses new verifications while it exists (ADR-0001).

Every prompt (not only notifications): the first one in a run that the sandbox does not protect repeats the
run-start sandbox warning as systemMessage, for the user only. The run-start copy is drawn under the tool call
that opened the run, where it is easy to miss (M3 layer (c) run)."""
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

SEVERITIES = ("blocker", "major", "nit")  # most severe first
BLOCKING = ("blocker", "major")
DIMENSIONS = ("security", "simplicity", "edge-case")
MIN_EVIDENCE_CHARS = 20  # must match plugin/workflows/review.js
NAMES = {"verify": "Verification", "review": "Review"}
TRUNCATED = re.compile(r"\.\.\. \(truncated \d+ chars")


def unescape(text):
    """Undo the notification's escaping of <result>: observed for < and > in every kept notification
    (47 of them, v2.1.334); & is undone too, last, in case it is escaped as well."""
    return text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


def tag(text, name):
    m = re.search(r"<{0}>(.*?)</{0}>".format(name), text, re.S)
    return m.group(1).strip() if m else None


def is_line(value):
    return value is None or (isinstance(value, int) and not isinstance(value, bool))


def is_count(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def valid_verdict(obj):
    if not isinstance(obj, dict) or obj.get("verdict") not in ("PASS", "FAIL"):
        return False
    findings = obj.get("findings")
    if not isinstance(findings, list):
        return False
    for f in findings:
        if not (isinstance(f, dict) and isinstance(f.get("file"), str) and isinstance(f.get("issue"), str)
                and f.get("severity") in SEVERITIES and is_line(f.get("line"))):
            return False
    return True


def less_severe(a, b):
    return a if SEVERITIES.index(a) >= SEVERITIES.index(b) else b


def has_evidence(text):
    return isinstance(text, str) and len(text.strip()) >= MIN_EVIDENCE_CHARS


def valid_review_finding(f, statuses):
    if not (isinstance(f, dict) and f.get("dimension") in DIMENSIONS and isinstance(f.get("file"), str)
            and is_line(f.get("line")) and isinstance(f.get("issue"), str) and isinstance(f.get("evidence"), str)
            and f.get("status") in statuses and f.get("finder_severity") in SEVERITIES
            and f.get("severity") in SEVERITIES
            and (f.get("verifier_severity") is None or f.get("verifier_severity") in SEVERITIES)
            and (f.get("verifier_evidence") is None or isinstance(f.get("verifier_evidence"), str))):
        return False
    if f["status"] == "confirmed":
        return f["verifier_severity"] is not None and f["severity"] == less_severe(f["finder_severity"], f["verifier_severity"])
    return f["severity"] == f["finder_severity"]


def valid_review(obj):
    if not isinstance(obj, dict) or obj.get("verdict") not in ("APPROVE", "CHANGES_REQUESTED"):
        return False
    findings, refuted = obj.get("findings"), obj.get("refuted")
    if not (isinstance(findings, list) and isinstance(refuted, list)):
        return False
    if not (is_count(obj.get("capped")) and is_count(obj.get("capped_blocking"))
            and obj["capped_blocking"] <= obj["capped"]):
        return False
    return (all(valid_review_finding(f, ("confirmed", "unverified")) for f in findings)
            and all(valid_review_finding(f, ("refuted",)) for f in refuted))


def verify_record(result, current):
    record = {"verdict": result["verdict"], "findings": result["findings"]}
    # A PASS with a blocker or major finding is a FAIL (also enforced in verify.js; this covers a
    # result that did not come through it).
    if record["verdict"] == "PASS" and any(f["severity"] in BLOCKING for f in record["findings"]):
        record.update(verdict="FAIL", coerced=True)
    elif result.get("coerced") is True:
        record["coerced"] = True
    return record


def review_record(result, current):
    findings = list(result["findings"])
    refuted = []
    # A refutation without real evidence does not drop a finding: it stays unverified with the
    # reviewer's severity (also enforced in review.js).
    for f in result["refuted"]:
        if has_evidence(f.get("verifier_evidence")):
            refuted.append(f)
        else:
            findings.append(dict(f, status="unverified", severity=f["finder_severity"]))
    findings.sort(key=lambda f: SEVERITIES.index(f["severity"]))
    record = {"verdict": result["verdict"], "findings": findings, "refuted": refuted,
              "unverified": sum(1 for f in findings if f["status"] == "unverified"),
              "capped": result["capped"], "capped_blocking": result["capped_blocking"]}
    # Only ever coerced toward the stricter verdict: blocker/major findings (confirmed or
    # unverified) and capped blocker/major findings forbid an APPROVE.
    blocking = record["capped_blocking"] > 0 or any(f["severity"] in BLOCKING for f in findings)
    if record["verdict"] == "APPROVE" and blocking:
        record.update(verdict="CHANGES_REQUESTED", coerced=True)
    return record


def location_exists(root, file, line):
    """True if `file` is a file inside the repo and has at least `line` lines (when given)."""
    real_root = os.path.realpath(root)
    path = os.path.realpath(os.path.join(root, file))
    if os.path.commonpath([real_root, path]) != real_root or not os.path.isfile(path):
        return False
    if line is None:
        return True
    try:
        with open(path, "rb") as f:
            return 1 <= line <= sum(1 for _ in f)
    except OSError:
        return False


def mark_invalid_paths(record, root):
    """Flag findings whose file:line does not exist inside the repo. They are reported, not dropped."""
    for f in record["findings"] + record["refuted"]:
        f["path_invalid"] = not location_exists(root, f["file"], f["line"])
    record["path_invalid"] = sum(1 for f in record["findings"] + record["refuted"] if f["path_invalid"])


def workflow_record_result(payload, pending):
    """The full result from the workflow record, or None if it is missing or not this launch."""
    if not pending.get("wf_run_id"):
        return None
    path = os.path.join(os.path.dirname(payload.get("transcript_path") or ""), payload.get("session_id") or "",
                        "workflows", "{}.json".format(pending["wf_run_id"]))
    try:
        with open(path) as f:
            record = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict) or record.get("taskId") != pending.get("task_id") \
            or record.get("status") != "completed":
        return None
    return record.get("result")


def relative_paths(record, root):
    """Store review findings with repo-relative paths: reviewers often report absolute ones (smoke test
    2026-12-12), which leak the user's home and break comparisons. A path outside the repo is kept as given
    (mark_invalid_paths flags it). Verify records are not touched: the journal cross-check compares them."""
    real_root = os.path.realpath(root)
    for f in record["findings"] + record["refuted"]:
        if isinstance(f.get("file"), str) and os.path.isabs(f["file"]):
            path = os.path.realpath(f["file"])
            if os.path.commonpath([real_root, path]) == real_root:
                f["file"] = os.path.relpath(path, real_root)


NEAR_LINES = 3


def group_duplicates(record):
    """Group findings that point at the same file within NEAR_LINES lines, across reviewers. Nothing is dropped
    and the verdict is unchanged: the first finding of a group (the most severe, as findings are sorted) gets
    `reported_by` (how many findings the group has) and every other one `duplicate_of` (its index). Agreement
    between reviewers is a signal, so it is counted instead of discarded."""
    findings = record["findings"]
    for i, f in enumerate(findings):
        if "duplicate_of" in f or not isinstance(f.get("line"), int):
            continue
        group = [j for j in range(i + 1, len(findings))
                 if "duplicate_of" not in findings[j] and findings[j].get("file") == f.get("file")
                 and isinstance(findings[j].get("line"), int) and abs(findings[j]["line"] - f["line"]) <= NEAR_LINES]
        for j in group:
            findings[j]["duplicate_of"] = i
        if group:
            f["reported_by"] = len(group) + 1
    record["duplicates"] = sum(1 for f in findings if "duplicate_of" in f)


def finding_line(f):
    line = "[{}/{}] {}:{} {}".format(f["severity"], f["status"], f["file"], f["line"], f["issue"])
    if f.get("reported_by"):
        line += " (reported {} times near this line)".format(f["reported_by"])
    return line + (" (file:line not found in the repo)" if f.get("path_invalid") else "")


def sandbox_reminder(payload):
    """The run-start sandbox warning, once per run, or None. Never blocks: a prompt that is not a notification
    must behave as it does outside a run, so unreadable state only skips the reminder."""
    try:
        run = rs.active_run(payload) if payload.get("session_id") else None
        check = (run or {}).get("sandbox") or {}
        if check.get("ok") is not False or run.get("sandbox_reminded"):
            return None
        rs.update(rs.project_root(payload), payload["session_id"], lambda r: r.update(sandbox_reminded=True))
    except rs.StateError:
        return None
    return sandbox_check.message(check, check.get("mode") or "warn")


def emit(message):
    rs.emit_context("UserPromptSubmit", message, system_message=reminder)


# The smoke test (2026-12-12) found leads hunting for a way to end a review or council run that had already
# ended, and getting blocked on .team/. Say so when the last pending workflow of an ephemeral run reports.
ENDED = (" This pattern run has ended on its own, because every workflow it was opened for has reported: "
         "there is nothing to end and no run_ctl command to run.")


def with_ended(message, updated):
    if message and updated.get("pattern") in rs.EPHEMERAL and updated.get("status") == "ended":
        return message + ENDED
    return message


def done():
    emit(None)
    sys.exit(0)


payload = rs.read_payload()
reminder = sandbox_reminder(payload)
prompt = payload.get("prompt") or ""
if "<task-notification>" not in prompt:
    # Only the user's own prompt confirms a pattern launch (ADR-0011). Never blocks ordinary work.
    if payload.get("session_id"):
        # The user has spoken: a max_rounds escalation (ADR-0001) is answered.
        rs.clear_escalation(rs.project_root(payload), payload["session_id"])
        try:
            rs.note_prompt(rs.project_root(payload), payload["session_id"], trigger.named_patterns(prompt))
        except rs.StateError as e:
            print("multi-agent-patterns: could not record the patterns this prompt names: {}".format(e),
                  file=sys.stderr)
    done()
run = rs.guarded_run(payload) or {}
tool_use_id = tag(prompt, "tool-use-id")
kind = next((k for k in rs.EPHEMERAL
             if tool_use_id and (run.get("pending_" + k) or {}).get("tool_use_id") == tool_use_id), None)
if kind is None:
    done()
pending = run["pending_" + kind]
if pending.get("task_id") and tag(prompt, "task-id") != pending.get("task_id"):
    done()

root, sid = rs.project_root(payload), payload["session_id"]
max_rounds = rs.run_setting(run, "max_rounds")
status = tag(prompt, "status")
raw = tag(prompt, "result") or ""
result = workflow_record_result(payload, pending)
if result is None:
    try:
        result = json.loads(unescape(raw))
    except ValueError:
        result = None


def finish(r, store):
    r["pending_" + kind] = None
    store(r)
    # An ephemeral run ends once every workflow it was opened for has reported.
    if r.get("pattern") in rs.EPHEMERAL and not any(r.get("pending_" + k) for k in rs.EPHEMERAL):
        r["status"] = "ended"


if kind == council.NAME:
    # A cut <result> was already read from the workflow record above, when it exists.
    record, message = council.process(pending, status == "completed", result, status,
                                      truncated=result is None and bool(TRUNCATED.search(raw)))
    artifact = os.path.join(".team", "runs", "artifacts", run["run_id"], council.artifact_name(record))
    os.makedirs(os.path.dirname(os.path.join(root, artifact)), exist_ok=True)
    with open(os.path.join(root, artifact), "w") as f:
        json.dump(record, f, indent=2, sort_keys=True)
    record["artifact"] = artifact
    try:
        updated = rs.update(root, sid, lambda r: finish(r, lambda r2: r2.update(council=record)))
    except rs.StateError as e:
        rs.block(str(e))
    emit(with_ended(message, updated))
    sys.exit(0)

if kind in rs.WORKTREE_WORKFLOWS:
    # These hooks validate, apply and always remove the worktrees they created (ADR-0002, ADR-0003).
    completed = status == "completed"
    if kind == bon.GEN:
        wt_record, message, select = bon.process_generate(root, run, pending, completed, result)
        updates = {"best_of_n": wt_record, "pending_" + bon.SEL: select}
    elif kind == bon.SEL:
        wt_record, message = bon.process_select(root, run, pending, completed, result)
        updates = {"best_of_n": wt_record}
    else:
        wt_record, message = lanes.process(root, run, pending, completed, result)
        updates = {kind: wt_record}
        if not completed:
            message = "Lanes did not complete (status: {}). Nothing applied; worktrees removed.".format(status)
    try:
        updated = rs.update(root, sid, lambda r: finish(r, lambda r2: r2.update(updates)))
    except rs.StateError as e:
        rs.block(str(e))
    emit(with_ended(message, updated))
    sys.exit(0)

current = diff_hash(root, super_team.diff_base(run))
name = NAMES[kind]
valid = valid_verdict if kind == "verify" else valid_review

record = None
if status != "completed":
    message = "{} did not complete (status: {}). Nothing recorded; launch /{} again.".format(name, status, kind)
elif result is None and TRUNCATED.search(raw):
    message = ("{} result was truncated in the notification and the workflow record was not found. "
               "Nothing recorded; launch /{} again.".format(name, kind))
elif not valid(result):
    message = "{} result does not match the {} schema. Nothing recorded; launch /{} again.".format(
        name, "verdict" if kind == "verify" else "review", kind)
elif current != pending.get("diff_sha"):
    message = ("{} discarded: the code changed during {} (diff {} -> {}). Launch a fresh /{}.".format(
        name, "verification" if kind == "verify" else "review",
        str(pending.get("diff_sha"))[:12], current[:12], kind))
else:
    record = (verify_record if kind == "verify" else review_record)(result, current)
    if kind == "review":
        relative_paths(record, root)
        mark_invalid_paths(record, root)
        group_duplicates(record)
    record.update(diff_sha=current, tool_use_id=pending.get("tool_use_id"), wf_run_id=pending.get("wf_run_id"))
    message = None


def store(r):
    if record is not None:
        if kind == "verify":
            r["iterations"] = int(r.get("iterations") or 0) + 1
            r["verdict"] = dict(record, round=r["iterations"])
        else:
            r["review"] = record
            if super_team.active(r) and record["verdict"] == "CHANGES_REQUESTED":
                r["loop_iterations"] = int(r.get("loop_iterations") or 0) + 1  # S5 (ADR-0007)


def apply(r):
    finish(r, store)


try:
    updated = rs.update(root, sid, apply)
except rs.StateError as e:
    rs.block(str(e))

if record is not None and kind == "verify":
    n = updated["iterations"]
    if record["verdict"] == "PASS":
        message = "Verifier verdict PASS recorded for diff {} (round {}). Any later edit invalidates it.".format(current[:12], n)
    else:
        message = "Verifier verdict FAIL recorded (round {}/{}). Findings: {}".format(
            n, max_rounds, json.dumps(record["findings"]))
        if record.get("coerced"):
            message += " (The verifier said PASS, but a blocker or major finding makes it FAIL.)"
        if n >= max_rounds and updated.get("pattern") not in rs.EPHEMERAL:
            rs.escalate(root, sid, {"run_id": updated.get("run_id"), "round": n, "findings": record["findings"]})
            message += (" max_rounds reached: stop iterating and escalate to the human with these findings. "
                        "New verifications are blocked in this session until the user's next message.")
elif record is not None:
    message = "Review {} recorded for diff {}: {} finding(s) ({} unverified), {} refuted, {} over the cap ({} blocker/major).".format(
        record["verdict"], current[:12], len(record["findings"]), record["unverified"], len(record["refuted"]),
        record["capped"], record["capped_blocking"])
    if record.get("duplicates"):
        message += " {} finding(s) repeat another one near the same line and are listed once.".format(record["duplicates"])
    if record["path_invalid"]:
        message += " {} finding(s) point to a file:line that does not exist in the repo.".format(record["path_invalid"])
    if record.get("coerced"):
        message += " (The result said APPROVE, but a blocker or major finding makes it CHANGES_REQUESTED.)"
    if record["findings"]:
        message += " Findings: " + "; ".join(finding_line(f) for f in record["findings"] if "duplicate_of" not in f)
    if super_team.active(updated) and record["verdict"] == "CHANGES_REQUESTED":
        message += " " + super_team.loop_message(updated["loop_iterations"], max_rounds)
emit(with_ended(message, updated))
