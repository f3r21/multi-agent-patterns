#!/usr/bin/env python3
"""Ceiling-exit axes from a `claude plugin eval --json` result (ADR-0009).

For each case and arm: score mean and spread, detection rate of each `found-*` grader
(run-to-run consistency), decoys reported (false positives), USD per detected planted
defect (agent cost plus judge cost), and how the plugin was used: the review workflow
(`review-workflow-used` grader) or the plugin's agents spawned ad hoc with the Agent tool
(read from each run's kept trace; "n/a" when a trace is gone, so run with --keep-temp).
For Best of N (ADR-0003), when the case has the `winner-applied` grader: runs whose applied winner
was allowed by the cases (decided by cases or judge, never cand-bad); how each run was decided, from
the harness's workflow events in the trace (a `judge` agent ran: judge, otherwise cases); and runs
whose WINNER_SOURCE line (agent-written, read from the trace) names the planted good candidate.
Read `runs_winner_cand_good` next to `decided_by`: a judge choosing an equally scored live candidate
is not an evaluator failure. A trace that cannot be read is reported as such, never as a source.
Use --arm to read one arm only, for example while calibrating on the baseline.

    scripts/eval_axes.py plugin/evals/results/pattern-5-arxiv-guided.json [--arm without]
"""
import argparse
import json
import os
import re
import statistics

PLUGIN_PREFIX = "multi-agent-patterns:"
WINNER_SOURCE = re.compile(r"WINNER_SOURCE: ([^\s\\\"]+)")
JUDGE_LABEL = re.compile(r'"type":"workflow_agent","index":\d+,"label":"judge"')
GOOD_SOURCE = "ref:cand-good"
UNREADABLE = "trace unreadable"
NO_LINE = "no WINNER_SOURCE line"


def read_trace(trace_path):
    """The trace text, or None if it is gone or cannot be read (run with --keep-temp)."""
    try:
        with open(trace_path) as f:
            return f.read()
    except (OSError, TypeError):
        return None


def winner_source(text):
    """The last WINNER_SOURCE value in the trace text."""
    if text is None:
        return UNREADABLE
    found = WINNER_SOURCE.findall(text)
    return found[-1] if found else NO_LINE


def decided_by(text, applied):
    """judge if the select workflow ran its judge agent, cases if it did not; only for applied winners
    (the winner-applied grader accepts cases or judge, never the lines fallback)."""
    if text is None:
        return UNREADABLE
    if not applied:
        return "not applied"
    return "judge" if JUDGE_LABEL.search(text) else "cases"


def uses_plugin_agents(trace_path):
    """True if the run spawned a plugin agent with the Agent tool; None if the trace is gone."""
    if not trace_path or not os.path.isfile(trace_path):
        return None
    with open(trace_path) as f:
        for line in f:
            if PLUGIN_PREFIX not in line:
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            message = event.get("message") if isinstance(event.get("message"), dict) else {}
            for block in message.get("content") or []:
                if (isinstance(block, dict) and block.get("type") == "tool_use"
                        and block.get("name") in ("Agent", "Task")
                        and str((block.get("input") or {}).get("subagent_type", "")).startswith(PLUGIN_PREFIX)):
                    return True
    return False


def axes(runs):
    scores = [r["score"] for r in runs]
    cost = sum((r.get("costUsd") or 0) + (r.get("judgeCostUsd") or 0) for r in runs)
    found, detected, decoys_reported, workflow_runs = {}, 0, 0, 0
    for r in runs:
        for g in r["graders"]:
            if g["name"].startswith("found-"):
                found.setdefault(g["name"], []).append(bool(g["passed"]))
                detected += bool(g["passed"])
            elif g["name"] == "no-decoys-confirmed":
                decoys_reported += not g["passed"]
            elif g["name"] == "review-workflow-used":
                workflow_runs += bool(g["passed"])
    agent_use = [uses_plugin_agents(r.get("tracePath")) for r in runs]
    best_of_n = {}
    if any(g["name"] == "winner-applied" for r in runs for g in r["graders"]):
        def passed(r, name):
            return any(g["name"] == name and g["passed"] for g in r["graders"])
        allowed = sum(1 for r in runs if passed(r, "winner-applied") and passed(r, "winner-not-cand-bad"))
        texts = [read_trace(r.get("tracePath")) for r in runs]
        sources = [winner_source(t) for t in texts]
        decided = [decided_by(t, passed(r, "winner-applied")) for t, r in zip(texts, runs)]
        best_of_n = {
            "runs_winner_allowed_by_cases": "{}/{}".format(allowed, len(runs)),
            "decided_by": {k: decided.count(k) for k in sorted(set(decided))},
            "runs_winner_cand_good": "{}/{}".format(sum(1 for s in sources if s == GOOD_SOURCE), len(runs)),
            "winner_sources": sources,
        }
    return dict(best_of_n, **{
        "runs": len(runs),
        "score_mean": round(statistics.mean(scores), 3) if scores else None,
        "score_sd": round(statistics.stdev(scores), 3) if len(scores) > 1 else 0.0,
        "detection_rate": {k: "{}/{}".format(sum(v), len(v)) for k, v in sorted(found.items())},
        "runs_reporting_a_decoy": "{}/{}".format(decoys_reported, len(runs)),
        "usd_total": round(cost, 3),
        "usd_per_detected_defect": round(cost / detected, 3) if detected else None,
        "runs_using_review_workflow": "{}/{}".format(workflow_runs, len(runs)),
        "runs_using_plugin_agents": "n/a" if None in agent_use
        else "{}/{}".format(sum(agent_use), len(runs)),
    })


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("result")
    parser.add_argument("--arm", choices=("with", "without"), help="report one arm only")
    args = parser.parse_args(argv)
    with open(args.result) as f:
        data = json.load(f)
    report = {}
    for case in data["cases"]:
        arms = {a: runs for a, runs in case["arms"].items() if args.arm in (None, a)}
        report[case["name"]] = {a: axes(runs) for a, runs in arms.items()}
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
