#!/usr/bin/env python3
"""PreToolUse hook for the trigger eval only; never shipped in the plugin (docs/research/m4-trigger-eval.md).

It stops the run at the first tool call: deny, so nothing executes, plus continue:false, so the run ends.
The one exception is the recommender skill as the first call: it runs, so its PATTERN line can be scored,
and the next call is stopped. TRIGGER_EVAL_STATE names a file outside the repo under test that marks
"the recommender already ran". Without it, every call is stopped."""
import json
import os
import sys

RECOMMENDER = ("multi-agent-patterns:multi-agent-patterns", "multi-agent-patterns")


def stop(reason):
    print(json.dumps({"continue": False, "stopReason": "trigger eval: " + reason,
                      "hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": "trigger eval: " + reason}}))


def main():
    payload = json.load(sys.stdin)
    state = os.environ.get("TRIGGER_EVAL_STATE")
    if not state:
        return stop("no TRIGGER_EVAL_STATE")
    if os.path.exists(state):
        return stop("call after the recommender")
    is_recommender = payload.get("tool_name") == "Skill" and (payload.get("tool_input") or {}).get("skill") in RECOMMENDER
    if not is_recommender:
        return stop("first tool call")
    with open(state, "w") as f:
        f.write("recommender\n")


if __name__ == "__main__":
    main()
