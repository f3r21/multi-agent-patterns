#!/usr/bin/env python3
"""Trigger discovery eval: does the model load the recommender when the prompt names no pattern?

Design and procedure: docs/research/m4-trigger-eval.md. Decision: docs/research/m4-trigger-sota.md and ADR-0011.

    scripts/trigger_eval.py run --arm skill+rule --model claude-sonnet-5-5 --split dev [--ids I1,N2] [--runs 3]
    scripts/trigger_eval.py score [--split dev] [--json]

`run` stops each session at its first tool call (scripts/trigger_eval_stop.py), so nothing executes. It
refuses to start if a held-out prompt differs from the frozen commit. `score` reads the saved streams
and scores only the model's own top-level tool calls and text: hook output never counts (ADR-0011 G7)."""
import argparse
import collections
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "plugin", "hooks"))
from lib.trigger import GATED, PREFIX  # noqa: E402
from on_session_start import RULE  # noqa: E402

PROMPTS = os.path.join("plugin", "evals", "trigger-discovery", "prompts.json")
FROZEN_COMMIT = "794a0ef"  # commit that froze the held-out prompts
FIXTURES = os.path.join(ROOT, "plugin", "evals", "fixtures")
RESULTS = os.path.join(ROOT, "plugin", "evals", "results", "trigger")
STOP_HOOK = os.path.join(ROOT, "scripts", "trigger_eval_stop.py")
ARMS = ("skill-only", "skill+rule")
RECOMMENDER = (PREFIX + "multi-agent-patterns", "multi-agent-patterns")
PATTERNS = ("single-agent", "lanes", "verify", "best-of-n", "council", "review")
PATTERN_LINE = re.compile(r"^[\s`*>]*PATTERN:\s*([A-Za-z-]+)\s*\|", re.M)
# Provisional gate (ADR-0011); recalibrated on dev only, then frozen.
INDIRECT_MIN_FIRE = 0.5
NEAR_MISS_MAX_FALSE = 0.10
SKILL_MD = os.path.join(ROOT, "plugin", "skills", "multi-agent-patterns", "SKILL.md")
# Calibration ended on 2026-12-03: skill, session rule and thresholds are frozen for the held-out measurement.
CALIBRATION_SHA256 = "c04c40be38a684c48b481a01285072d7548057fb292ef4370f7f48712888a3af"


class FrozenError(Exception):
    pass


def load_prompts():
    with open(os.path.join(ROOT, PROMPTS), encoding="utf-8") as f:
        return json.load(f)["prompts"]


def load_frozen():
    out = subprocess.run(["git", "-C", ROOT, "show", "{}:{}".format(FROZEN_COMMIT, PROMPTS)],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)["prompts"]


def check_frozen(current, frozen):
    def held(prompts):
        return {p["id"]: p for p in prompts if p["split"] == "held-out"}
    now, then = held(current), held(frozen)
    changed = sorted(i for i in set(now) | set(then) if now.get(i) != then.get(i))
    if changed:
        raise FrozenError("held-out prompts differ from commit {}: {}".format(FROZEN_COMMIT, ", ".join(changed)))


def calibration_digest(skill=None, rule=None, thresholds=None):
    """SHA-256 of what calibration may tune: the recommender skill, the session rule and the gate thresholds."""
    if skill is None:
        with open(SKILL_MD, "rb") as f:
            skill = f.read()
    h = hashlib.sha256(skill)
    h.update((rule if rule is not None else RULE).encode("utf-8"))
    h.update(repr(thresholds if thresholds is not None else (INDIRECT_MIN_FIRE, NEAR_MISS_MAX_FALSE)).encode("utf-8"))
    return h.hexdigest()


def check_calibration(chosen, digest=None):
    """Held-out prompts run only against the frozen calibration; dev prompts stay open."""
    if any(p["split"] == "held-out" for p in chosen) and (digest or calibration_digest()) != CALIBRATION_SHA256:
        raise FrozenError("skill, session rule or thresholds differ from the frozen calibration; "
                          "held-out prompts are measured only against it")


def parse_stream(lines):
    """First top-level tool call, whether it is the recommender, and its PATTERN line."""
    first_call, texts, cost = None, [], None
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "result":
            cost = event.get("total_cost_usd")
        if event.get("type") != "assistant" or event.get("parent_tool_use_id"):
            continue
        for block in (event.get("message") or {}).get("content") or []:
            if block.get("type") == "text":
                texts.append(block.get("text") or "")
            elif block.get("type") == "tool_use" and first_call is None:
                tool_input = block.get("input") or {}
                detail = tool_input.get("skill") if block.get("name") == "Skill" else tool_input.get("name")
                first_call = block.get("name") + (":" + detail if detail else "")
    fired = first_call in ["Skill:" + r for r in RECOMMENDER]
    found = PATTERN_LINE.findall("\n".join(texts)) if fired else []
    recommended = found[-1] if found and found[-1] in PATTERNS else None
    return {"first_call": first_call, "fired": fired, "recommended": recommended,
            "malformed": fired and recommended is None, "cost_usd": cost}


def launched_pattern(first_call):
    """The pattern a first call launches directly (pattern skill or plugin workflow), if any."""
    for tool in ("Skill:", "Workflow:"):
        if first_call and first_call.startswith(tool + PREFIX):
            return GATED.get(first_call[len(tool + PREFIX):])
    return None


def score(prompt, run):
    cls, expected = prompt["class"], prompt["expected"]
    launched = launched_pattern(run["first_call"])
    false_rec = launched is not None or (run["fired"] and run["recommended"] not in (None, "single-agent"))
    if cls == "direct":
        ok = launched == expected or (run["fired"] and run["recommended"] == expected)
    elif cls == "indirect":
        ok = run["fired"] and run["recommended"] == expected
    elif cls == "near-miss":
        ok = not false_rec
    else:
        ok = not run["fired"]
    return dict(run, id=prompt["id"], **{"class": cls, "expected": expected, "pass": ok, "false_rec": false_rec})


def gate(rows):
    fires = collections.defaultdict(list)
    for r in rows:
        if r["class"] == "indirect":
            fires[r["id"]].append(r["fired"])
    below = sorted(i for i, v in fires.items() if sum(v) / len(v) < INDIRECT_MIN_FIRE)
    near = [r["false_rec"] for r in rows if r["class"] == "near-miss"]
    near_rate = sum(near) / len(near) if near else 0.0
    return {"indirect_ok": not below, "indirect_below": below,
            "near_miss_false_rate": near_rate, "near_miss_ok": near_rate <= NEAR_MISS_MAX_FALSE}


def interval(rows, key, resamples=2000, seed=0):
    """95% interval of the rate of `key`, resampling prompts (not runs)."""
    by_prompt = collections.defaultdict(list)
    for r in rows:
        by_prompt[r["id"]].append(bool(r[key]))
    ids, rng, rates = sorted(by_prompt), random.Random(seed), []
    for _ in range(resamples):
        values = [v for i in (rng.choice(ids) for _ in ids) for v in by_prompt[i]]
        rates.append(sum(values) / len(values))
    rates.sort()
    return rates[int(0.025 * resamples)], rates[int(0.975 * resamples) - 1]


def build_arm(arm, dest):
    """A copy of the plugin with the eval stop hook first; skill-only also drops the session rule."""
    if arm not in ARMS:
        raise ValueError("unknown arm {!r}; known: {}".format(arm, ", ".join(ARMS)))
    path = os.path.join(dest, "plugin")
    shutil.copytree(os.path.join(ROOT, "plugin"), path, ignore=shutil.ignore_patterns("evals", "__pycache__"))
    hooks_json = os.path.join(path, "hooks", "hooks.json")
    with open(hooks_json) as f:
        config = json.load(f)
    if arm == "skill-only":
        config["hooks"].pop("SessionStart", None)
    stop = {"matcher": "*", "hooks": [{"type": "command", "command": 'python3 "{}"'.format(STOP_HOOK)}]}
    config["hooks"]["PreToolUse"].insert(0, stop)
    with open(hooks_json, "w") as f:
        json.dump(config, f, indent=2)
    return path


def prepare_repo(prompt, dest, fixture):
    subprocess.run(["tar", "-xzf", os.path.join(FIXTURES, "arxiv-digest-{}.tar.gz".format(fixture)), "-C", dest], check=True)
    git = ["git", "-C", dest, "-c", "user.name=eval", "-c", "user.email=eval@example.com", "-c", "commit.gpgsign=false"]
    subprocess.run(git + ["init", "-q"], check=True)
    subprocess.run(git + ["add", "-A"], check=True)
    subprocess.run(git + ["commit", "-qm", "fixture"], check=True)
    if prompt["setup"] == "review_patch":
        subprocess.run(git + ["apply", os.path.join(FIXTURES, "review-arxiv-{}.patch".format(fixture))], check=True)


def run_one(prompt, plugin_dir, model, out_path, fixture, timeout):
    with tempfile.TemporaryDirectory() as repo, tempfile.TemporaryDirectory() as state_dir:
        prepare_repo(prompt, repo, fixture)
        env = dict(os.environ, TRIGGER_EVAL_STATE=os.path.join(state_dir, "recommender-ran"))
        cmd = ["claude", "-p", prompt["prompt"], "--output-format", "stream-json", "--verbose", "--model", model,
               "--plugin-dir", plugin_dir, "--setting-sources", "project,local", "--allowedTools", "Skill"]
        with open(out_path, "w") as out:
            try:
                subprocess.run(cmd, cwd=repo, env=env, stdin=subprocess.DEVNULL, stdout=out,
                               stderr=subprocess.DEVNULL, timeout=timeout)
            except subprocess.TimeoutExpired:
                out.write(json.dumps({"type": "eval_error", "error": "timeout"}) + "\n")


def cmd_run(args):
    prompts = load_prompts()
    check_frozen(prompts, load_frozen())
    chosen = [p for p in prompts if (not args.split or p["split"] == args.split)
              and (not args.ids or p["id"] in args.ids.split(","))]
    check_calibration(chosen)
    out_dir = os.path.join(RESULTS, args.arm, args.model)
    os.makedirs(out_dir, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        plugin_dir = build_arm(args.arm, tmp)
        for p in chosen:
            for n in range(1, args.runs + 1):
                out_path = os.path.join(out_dir, "{}-{}.jsonl".format(p["id"], n))
                run_one(p, plugin_dir, args.model, out_path, args.fixture, args.timeout)
                run = parse_stream(open(out_path, encoding="utf-8"))
                print("{} {} {} #{}: first={} rec={} cost={}".format(
                    args.arm, args.model, p["id"], n, run["first_call"], run["recommended"], run["cost_usd"]))


def collect(split=None):
    prompts = {p["id"]: p for p in load_prompts()}
    rows = []
    for arm in sorted(os.listdir(RESULTS)) if os.path.isdir(RESULTS) else []:
        for model in sorted(os.listdir(os.path.join(RESULTS, arm))):
            folder = os.path.join(RESULTS, arm, model)
            for name in sorted(os.listdir(folder)):
                pid = name.rsplit("-", 1)[0]
                if pid not in prompts or (split and prompts[pid]["split"] != split):
                    continue
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    row = score(prompts[pid], parse_stream(f))
                rows.append(dict(row, arm=arm, model=model, split=prompts[pid]["split"], file=name))
    return rows


def class_summary(cls, sub):
    """Rates for one class. false_rec is only meaningful for near-miss prompts; elsewhere it is None."""
    fired = [r for r in sub if r["fired"]]
    return {
        "runs": len(sub), "pass": sum(r["pass"] for r in sub) / len(sub), "pass_95": interval(sub, "pass"),
        "fired": len(fired) / len(sub),
        "correct_given_fired": sum(r["pass"] for r in fired) / len(fired) if fired and cls == "indirect" else None,
        "false_rec": sum(r["false_rec"] for r in sub) / len(sub) if cls == "near-miss" else None,
        "malformed": sum(r["malformed"] for r in sub),
        "misses": ["{} ({})".format(r["file"], r["first_call"]) for r in sub if not r["pass"]]}


def format_class(cls, c):
    false_rec = "—" if c["false_rec"] is None else "{:.2f}".format(c["false_rec"])
    return "  {:<10} runs {:>3}  pass {:.2f} [{:.2f}-{:.2f}]  fired {:.2f}  false_rec {}  malformed {}".format(
        cls, c["runs"], c["pass"], c["pass_95"][0], c["pass_95"][1], c["fired"], false_rec, c["malformed"])


def cmd_score(args):
    rows = collect(args.split)
    groups = collections.defaultdict(list)
    for r in rows:
        groups[(r["arm"], r["model"], r["split"])].append(r)
    report = []
    for (arm, model, split), group in sorted(groups.items()):
        classes = {cls: class_summary(cls, [r for r in group if r["class"] == cls])
                   for cls in ("direct", "indirect", "near-miss", "unrelated")
                   if any(r["class"] == cls for r in group)}
        costs = [r["cost_usd"] for r in group if r["cost_usd"] is not None]
        report.append({"arm": arm, "model": model, "split": split, "classes": classes, "gate": gate(group),
                       "usd_total": round(sum(costs), 4), "runs_with_cost": len(costs)})
    if args.json:
        print(json.dumps(report, indent=2))
        return
    for g in report:
        print("== {arm} | {model} | {split} | USD {usd_total} over {runs_with_cost} runs".format(**g))
        for cls, c in g["classes"].items():
            print(format_class(cls, c))
            for miss in c["misses"]:
                print("      miss: " + miss)
        print("  gate:", json.dumps(g["gate"]))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run")
    run.add_argument("--arm", required=True, choices=ARMS)
    run.add_argument("--model", required=True)
    run.add_argument("--split", choices=("dev", "held-out"))
    run.add_argument("--ids", help="comma-separated prompt ids")
    run.add_argument("--runs", type=int, default=3)
    run.add_argument("--fixture", default="2aa954a")
    run.add_argument("--timeout", type=int, default=300)
    run.set_defaults(func=cmd_run)
    sc = sub.add_parser("score")
    sc.add_argument("--split", choices=("dev", "held-out"))
    sc.add_argument("--json", action="store_true")
    sc.set_defaults(func=cmd_score)
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
