#!/usr/bin/env python3
"""Ceiling-exit axes from a `claude plugin eval --json` result (ADR-0009).

For each case and arm: score mean and spread, detection rate of each `found-*` grader
(run-to-run consistency), decoys reported (false positives), and USD per detected planted
defect (agent cost plus judge cost). Use --arm to read one arm only, for example while
calibrating on the baseline.

    scripts/eval_axes.py plugin/evals/results/pattern-5-arxiv-guided.json [--arm without]
"""
import argparse
import json
import statistics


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
    return {
        "runs": len(runs),
        "score_mean": round(statistics.mean(scores), 3) if scores else None,
        "score_sd": round(statistics.stdev(scores), 3) if len(scores) > 1 else 0.0,
        "detection_rate": {k: "{}/{}".format(sum(v), len(v)) for k, v in sorted(found.items())},
        "runs_reporting_a_decoy": "{}/{}".format(decoys_reported, len(runs)),
        "usd_total": round(cost, 3),
        "usd_per_detected_defect": round(cost / detected, 3) if detected else None,
        "runs_using_review_workflow": "{}/{}".format(workflow_runs, len(runs)),
    }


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
