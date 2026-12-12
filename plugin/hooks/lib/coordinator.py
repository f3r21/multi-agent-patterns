"""COORDINATOR.md for a super-team run (ADR-0007).

Every fact is rendered from the run state and the diff hash at render time. The lead's only text is its
notes (run_ctl note), rendered as escaped one-line list items under labeled headings, so a note cannot open a
section, a table or a tag. The status is computed, first match wins: NEEDS HUMAN REVIEW (a blocking question,
or a cap reached), SHIP (every gate passed on the current diff), IN PROGRESS."""
import os
import re
import time

from lib import council
from lib import super_team

KINDS = ("answer", "question")
MAX_NOTES, MAX_NOTE_CHARS = 20, 500
FILE = "COORDINATOR.md"
BAD_LANES = ("rejected", "conflict", "invalid")
BAD_LANES_RUN = ("main_tree_modified", "not_completed")
DONE_LANES = ("applied", "unchanged", "completed")


def note_problem(run, kind, text):
    """None if the lead may add this note to the run; otherwise why not."""
    if (run or {}).get("pattern") != "super-team":
        return "notes are kept only in a super-team run (this run is {!r})".format((run or {}).get("pattern"))
    if kind not in KINDS:
        return "--kind must be answer or question"
    if not isinstance(text, str) or not text.strip():
        return "--text is empty"
    if "\n" in text or "\r" in text:
        return "--text must be one line"
    if len(text) > MAX_NOTE_CHARS:
        return "--text is {} characters; at most {}".format(len(text), MAX_NOTE_CHARS)
    if len(run.get("notes") or []) >= MAX_NOTES:
        return "this run already has {} notes, the maximum".format(MAX_NOTES)
    return None


def _md(text):
    """One line of plain text: whitespace collapsed, Markdown and HTML metacharacters escaped."""
    text = " ".join(str(text).split())
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"([\\`*_\[\]#|!])", r"\\\1", text)


def _fence(text):
    longest = max([len(m) for m in re.findall(r"`+", text)] + [2])
    fence = "`" * (longest + 1)
    return "{0}\n{1}\n{0}".format(fence, text)


def _bound(record, current):
    return (record or {}).get("diff_sha") == current


def _council(run):
    return run.get("council") or {}


def blocking_questions(run):
    """(source, text): the council's seed-tie question and the lead's questions (ADR-0004, ADR-0007)."""
    c = _council(run)
    out = [("council hook", council.SEED_QUESTION)] if council.SEED_QUESTION in (c.get("open_questions") or []) \
        and c.get("status") == "decided" else []
    return out + [("lead, not verified", n["text"]) for n in run.get("notes") or [] if n.get("kind") == "question"]


def status(run, current, max_rounds):
    """(status, reasons). The reasons list what holds the run back, or is empty for SHIP."""
    human, gates = [], []
    questions = blocking_questions(run)
    if questions:
        human.append("{} open question(s)".format(len(questions)))
    loops, attempts = int(run.get("loop_iterations") or 0), int(run.get("council_attempts") or 0)
    if loops >= max_rounds:
        human.append("review loop reached max_rounds ({}/{})".format(loops, max_rounds))
    if attempts >= max_rounds and _council(run).get("status") != "decided":
        human.append("council attempts reached max_rounds ({}/{}) without a decision".format(attempts, max_rounds))
    if _council(run).get("status") != "decided":
        gates.append("no decided council")
    verdict, review, lanes = run.get("verdict") or {}, run.get("review") or {}, run.get("lanes") or {}
    if not (verdict.get("verdict") == "PASS" and _bound(verdict, current)):
        gates.append("no verifier PASS for the current diff")
    if not (review.get("verdict") == "APPROVE" and _bound(review, current)):
        gates.append("no review APPROVE for the current diff")
    bad = sorted(n for n, e in (lanes.get("lanes") or {}).items() if e.get("status") in BAD_LANES)
    if bad:
        gates.append("lanes not applied: {}".format(", ".join(bad)))
    if lanes.get("status") in BAD_LANES_RUN:
        gates.append("last lanes launch: {}".format(lanes["status"]))
    if human:
        return "NEEDS HUMAN REVIEW", human + gates
    return ("IN PROGRESS", gates) if gates else ("SHIP", [])


def _lane_status(run, name):
    """The lanes workflow's record for a workflow lane; for a team lane, the progress of its [IMPL] tasks."""
    return (((run.get("lanes") or {}).get("lanes") or {}).get(name) or {}).get("status") or super_team.lane_progress(run, name)


def _diff(record, current):
    sha = (record or {}).get("diff_sha")
    return "{} ({})".format(sha[:12], "current" if sha == current else "stale") if sha else "—"


def _check(done, text):
    return ("- [x] " if done else "- [ ] ") + text


def sandbox_line(run):
    """The run-start sandbox check (lib/sandbox_check.py), in one escaped line; None if the run has no record."""
    check = run.get("sandbox")
    if not check:
        return None
    if check.get("ok"):
        return "Sandbox: protected"
    return "Sandbox: not protected ({})".format(_md("; ".join(check.get("missing") or [])))


def render(run, current, max_rounds):
    state, reasons = status(run, current, max_rounds)
    c, verdict, review = _council(run), run.get("verdict") or {}, run.get("review") or {}
    loops, attempts = int(run.get("loop_iterations") or 0), int(run.get("council_attempts") or 0)
    date = time.strftime("%Y-%m-%d", time.gmtime(run.get("ended_at") or time.time()))
    lanes = sorted(set(run.get("owners") or {}) | set(((run.get("lanes") or {}).get("lanes") or {})))
    decided = c.get("status") == "decided"
    winner = (c.get("mapping") or {}).get(c.get("winner")) or {}

    out = ["# COORDINATOR: {}".format(state), "",
           "- Pattern: Super Team Loop (`super-team`)", "- Run: `{}`".format(run.get("run_id")),
           "- Date: {} (UTC)".format(date)]
    if run.get("base_sha"):
        out.append("- Verdicts cover: `{}`..working tree (every commit of the run included)".format(run["base_sha"][:12]))
    if sandbox_line(run):
        out.append("- " + sandbox_line(run))
    out += ["", "## Status", "", "**{}**".format(state)]
    out += [""] + ["- {}".format(r) for r in reasons] if reasons else []
    out += ["", "## Original task", "", _fence(run.get("original_task") or "(no council was launched)")]

    done, pending = [], []
    steps = [(decided, "Council: {}".format("decided, proposal {}".format(c.get("winner")) if decided
                                             else c.get("status") or "not launched"))]
    steps += [(_lane_status(run, n) in DONE_LANES, "Lane `{}`: {}".format(n, _lane_status(run, n))) for n in lanes]
    steps.append((verdict.get("verdict") == "PASS" and _bound(verdict, current),
                  "Verify: {}".format("{}, round {}, diff {}".format(verdict.get("verdict"), verdict.get("round"),
                                                                     _diff(verdict, current)) if verdict else "not run")))
    steps.append((review.get("verdict") == "APPROVE" and _bound(review, current),
                  "Review: {}".format("{}, diff {}".format(review.get("verdict"), _diff(review, current))
                                      if review else "not run")))
    for ok, text in steps:
        (done if ok else pending).append(_check(ok, text))
    out += ["", "## Checklist", "", "### Done", ""] + (done or ["None."])
    out += ["", "### In Progress", ""] + (pending or ["None."])

    if decided:
        block = c.get("decisions_block") or ""
        out += ["", "## Decisions", "", _fence(block[len("<decisions>\n"):-len("\n</decisions>")])]

    out += ["", "## Lanes", ""]
    if lanes:
        out += ["| Lane | Scope | Status |", "|---|---|---|"]
        out += ["| {} | {} | {} |".format(_md(n), ", ".join(_md(p) for p in (run.get("owners") or {}).get(n, [])) or "—",
                                          _md(_lane_status(run, n))) for n in lanes]
    else:
        out.append("None: the lead worked as a single agent.")

    if decided:
        council_result = "decided: proposal {} (seat {}, {}/{})".format(
            c.get("winner"), winner.get("seat"), winner.get("model"), winner.get("effort"))
        council_details = "Borda {}; first places {}; tie-break {}".format(
            ", ".join("{} {}".format(l, p) for l, p in sorted((c.get("scores") or {}).items())),
            ", ".join("{} {}".format(l, p) for l, p in sorted((c.get("first_places") or {}).items())),
            c.get("tie_break"))
    else:
        council_result, council_details = c.get("status") or "not launched", _md(c.get("reason") or "—")
    blocking = [f for f in review.get("findings") or [] if f.get("severity") in ("blocker", "major")]
    out += ["", "## Verdicts", "", "| Step | Result | Diff | Details |", "|---|---|---|---|",
            "| Council | {} | — | {} |".format(council_result, council_details),
            "| Verify | {} | {} | {} finding(s) |".format(
                "{}, round {}".format(verdict.get("verdict"), verdict.get("round")) if verdict else "not run",
                _diff(verdict, current), len(verdict.get("findings") or [])),
            "| Review | {} | {} | blocker/major: {} |".format(
                review.get("verdict") or "not run", _diff(review, current),
                "; ".join("{} {}:{} {}".format(f.get("severity"), _md(f.get("file")), f.get("line"), _md(f.get("issue")))
                          for f in blocking[:10]) or "none")]
    other = [q for q in c.get("open_questions") or [] if q != council.SEED_QUESTION]
    if other:
        out += ["", "Council open questions (not blocking):", ""] + ["- {}".format(_md(q)) for q in other]

    out += ["", "## Iterations", "", "- Council attempts: {}/{}".format(attempts, max_rounds),
            "- Review loops (CHANGES_REQUESTED): {}/{}".format(loops, max_rounds),
            "- Verify rounds: {}/{}".format(int(run.get("iterations") or 0), max_rounds)]

    questions = blocking_questions(run)
    out += ["", "## Open questions (block SHIP)", ""]
    out += ["- [{}] {}".format(src, _md(text)) for src, text in questions] or ["None."]
    answers = [n["text"] for n in run.get("notes") or [] if n.get("kind") == "answer"]
    out += ["", "## From the lead (not verified)", ""]
    out += ["- Answer: {}".format(_md(a)) for a in answers] or ["None."]
    return "\n".join(out) + "\n"


def write(root, run, current, max_rounds):
    """Write COORDINATOR.md under .team/runs/artifacts/<run_id>/. Returns (path, text).

    Nothing is copied to the project root (ADR-0007 amendment, 2026-12-12): a root copy shows up in the
    user's `git status` and their linters (xo lints Markdown) fail on it."""
    artifact = os.path.join(root, ".team", "runs", "artifacts", run["run_id"], FILE)
    os.makedirs(os.path.dirname(artifact), exist_ok=True)
    text = render(run, current, max_rounds)
    with open(artifact, "w") as f:
        f.write(text)
    return artifact, text
