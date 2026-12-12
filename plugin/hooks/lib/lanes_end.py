"""Ending a run whose lanes are teammates (ADR-0002, amendment 2026-12-12).

The release smoke test left both lanes runs active: the lead sent every lane its shutdown request, said it would
end the run once they confirmed, and stopped; in a background session the confirmations never woke it. The skill
text now says not to wait, but a rule that only lives in a prompt is a suggestion (CLAUDE.md rule 1). So once every
lane has been sent its shutdown request, the Stop hook refuses the lead's stop, once, and hands it the command."""
PATTERNS = ("parallel-lanes", "super-team")


def _message_type(message):
    return message.get("type") if isinstance(message, dict) else None


def shutdown_target(run, tool_input):
    """The lane a SendMessage shutdown request goes to, or None (no run, not a lane, not a shutdown request)."""
    if not run or run.get("pattern") not in PATTERNS or not isinstance(tool_input, dict):
        return None
    to = tool_input.get("to") or tool_input.get("recipient")
    if to not in (run.get("owners") or {}):
        return None
    kind = _message_type(tool_input.get("message")) or tool_input.get("type")
    return to if kind == "shutdown_request" else None


def note_shutdown(run, name):
    sent = run.setdefault("shutdown_sent", [])
    if name not in sent:
        sent.append(name)


def stop_problem(run, payload, end_command):
    """The reason to refuse this stop, or None. Only the lead's own stop, only once per stop attempt
    (stop_hook_active), only after every lane has been sent its shutdown request."""
    if not run or run.get("pattern") not in PATTERNS or payload.get("stop_hook_active"):
        return None
    owners = run.get("owners") or {}
    if not owners or payload.get("agent_type") in owners:
        return None
    if not all(name in (run.get("shutdown_sent") or []) for name in owners):
        return None
    return ("every lane ({}) has been sent its shutdown request, but this pattern run is still open. End it now "
            "with: {} . Do not wait for the shutdown confirmations: ending the run does not need them, and in a "
            "background session they may never arrive.".format(", ".join(sorted(owners)), end_command))
