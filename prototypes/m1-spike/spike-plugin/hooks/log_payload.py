#!/usr/bin/env python3
"""M1 spike logger: append every hook payload to $SPIKE_LOG_DIR/<event>.jsonl and all.jsonl.

Never blocks and never prints: stdout from some events (SessionStart, UserPromptSubmit)
would be injected into the model's context and contaminate the experiment."""
import json, os, pathlib, sys, time

try:
    raw = sys.stdin.read()
    try:
        data = json.loads(raw)
    except Exception:
        data = {"_raw": raw}
    data["_ts"] = time.time()
    event = data.get("hook_event_name", "unknown")
    default = pathlib.Path(os.environ.get("CLAUDE_PROJECT_DIR", ".")) / ".spike-log"
    dirs = [pathlib.Path(os.environ["SPIKE_LOG_DIR"]).expanduser()] if os.environ.get("SPIKE_LOG_DIR") else []
    dirs.append(default)  # fallback inside the project dir (hooks may not write elsewhere)
    errors = []
    for log_dir in dirs:
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            if errors:
                data["_log_errors"] = errors
            line = json.dumps(data, ensure_ascii=False) + "\n"
            for name in (f"{event}.jsonl", "all.jsonl"):
                with open(log_dir / name, "a") as f:
                    f.write(line)
            break
        except Exception as e:
            errors.append(f"{log_dir}: {type(e).__name__}: {e}")
except Exception:
    pass
sys.exit(0)
