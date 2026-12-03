#!/usr/bin/env python3
"""PreToolUse hook for the trigger eval only; never shipped in the plugin (docs/research/m4-trigger-eval.md).

- First call: the recommender skill runs; any other call is denied with continue:false, so nothing executes
  and the run ends.
- After the recommender: Read, Glob and Grep run; any other tool is denied without stopping, so the model
  goes on and writes its PATTERN line. The run is stopped (continue:false) once a PATTERN line is in the
  model's text (read from the transcript) or when a call goes past MAX_AFTER.

TRIGGER_EVAL_STATE names a file outside the repo under test that holds the count of calls after the
recommender. Without it, every call is stopped. Scoring does not depend on this hook: it reads the first
tool call from the stream."""
import json
import os
import re
import sys

RECOMMENDER = ("multi-agent-patterns:multi-agent-patterns", "multi-agent-patterns")
READ_ONLY = ("Read", "Glob", "Grep")
MAX_AFTER = 8
PATTERN_LINE = re.compile(r"^[\s`*>]*PATTERN:\s*[A-Za-z-]+\s*\|", re.M)


def emit(reason, stop):
    out = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                  "permissionDecisionReason": reason}}
    if stop:
        out.update({"continue": False, "stopReason": "trigger eval: " + reason})
    print(json.dumps(out))


def pattern_written(transcript_path):
    """True once a top-level assistant text block holds a PATTERN line."""
    try:
        with open(transcript_path, encoding="utf-8") as f:
            lines = f.readlines()
    except (OSError, TypeError):
        return False
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if entry.get("type") != "assistant" or entry.get("isSidechain"):
            continue
        for block in (entry.get("message") or {}).get("content") or []:
            if isinstance(block, dict) and block.get("type") == "text" and PATTERN_LINE.search(block.get("text") or ""):
                return True
    return False


def main():
    payload = json.load(sys.stdin)
    state = os.environ.get("TRIGGER_EVAL_STATE")
    if not state:
        return emit("trigger eval: no TRIGGER_EVAL_STATE", stop=True)
    tool = payload.get("tool_name")
    if not os.path.exists(state):
        if tool == "Skill" and (payload.get("tool_input") or {}).get("skill") in RECOMMENDER:
            with open(state, "w") as f:
                json.dump({"after": 0}, f)
            return
        return emit("trigger eval: first tool call", stop=True)
    if pattern_written(payload.get("transcript_path")):
        return emit("trigger eval: PATTERN line written", stop=True)
    with open(state) as f:
        after = json.load(f)["after"] + 1
    with open(state, "w") as f:
        json.dump({"after": after}, f)
    if after > MAX_AFTER:
        return emit("trigger eval: {} calls after the recommender".format(MAX_AFTER), stop=True)
    if tool not in READ_ONLY:
        emit("read-only: use Read/Glob/Grep, then write your PATTERN line", stop=False)


if __name__ == "__main__":
    main()
