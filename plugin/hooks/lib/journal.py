"""Cross-check a stored PASS against the /verify workflow journal (ADR-0001).

The journal is written by Claude Code, outside the project tree, at
<dir of transcript_path>/<session_id>/subagents/workflows/<wf_run_id>/journal.jsonl
(observed in v2.1.333). It holds a "started" entry per agent (with its label) and a "result"
entry with the agent's structured output. Its path comes from the payload, never from run state,
so a forged .team/ file cannot point the check somewhere else."""
import json
import os

VERIFIER_LABEL = "verifier"  # must match the agent label in plugin/workflows/verify.js
MAX_ISSUE_CHARS = 400  # must match plugin/workflows/verify.js, which cuts each issue to this length


def clip(text, limit):
    """Same cut as clip() in the workflows: code points, with an ellipsis."""
    return text[:limit - 1] + "\u2026" if isinstance(text, str) and len(text) > limit else text


def clipped_findings(findings):
    """The verifier's full findings as verify.js returns them."""
    if not isinstance(findings, list):
        return findings
    return [dict(f, issue=clip(f.get("issue"), MAX_ISSUE_CHARS)) if isinstance(f, dict) else f for f in findings]


def workflows_dir(payload):
    base = os.path.dirname(payload.get("transcript_path") or "")
    return os.path.join(base, payload.get("session_id") or "", "subagents", "workflows")


def _verifier_result(journal_path):
    """The verifier's result in one journal, or None if the journal has none."""
    labels, result = {}, None
    with open(journal_path) as f:
        for line in f:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if entry.get("type") == "started":
                labels[entry.get("key")] = entry.get("label")
            elif entry.get("type") == "result" and labels.get(entry.get("key")) == VERIFIER_LABEL:
                result = entry
    return result


def latest_verifier_run(payload):
    """(wf_run_id, result entry) of the most recent verifier run in this session, or None."""
    root = workflows_dir(payload)
    if not os.path.isdir(root):
        return None
    runs = []
    for wf_run_id in os.listdir(root):
        path = os.path.join(root, wf_run_id, "journal.jsonl")
        if os.path.isfile(path):
            entry = _verifier_result(path)
            if entry is not None:
                runs.append((os.path.getmtime(path), wf_run_id, entry))
    if not runs:
        return None
    _, wf_run_id, entry = max(runs, key=lambda r: r[0])
    return wf_run_id, entry


def check_pass(payload, verdict):
    """None if the stored PASS is the latest verifier result in the journal; otherwise the reason."""
    latest = latest_verifier_run(payload)
    if latest is None:
        return "no verifier run found in this session's workflow journals"
    wf_run_id, entry = latest
    if wf_run_id != verdict.get("wf_run_id"):
        return "the stored PASS is not from this session's latest verifier run ({})".format(wf_run_id)
    result = entry.get("result") or {}
    if entry.get("sessionId") != payload.get("session_id") or result.get("verdict") != "PASS" \
            or clipped_findings(result.get("findings")) != verdict.get("findings"):
        return "the stored PASS does not match the verifier's result in the journal ({})".format(wf_run_id)
    return None
