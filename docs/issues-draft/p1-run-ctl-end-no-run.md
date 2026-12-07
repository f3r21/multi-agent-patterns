# `run_ctl end` reports "no run for session" after a build-verify run that a typed slash command opened

## What happened
In the P1 quality measurement (`quality-p1-reply-ranges`, result `2026-12-07T22-34-07-757Z`, Claude Code 2.1.339, `claude -p`), WITH run 1 (kept temp `/private/tmp/e-Iknlqa`) could not end its pattern run. The prompt started with the typed command `/multi-agent-patterns:build-verify`. The lead launched `multi-agent-patterns:verify` twice (FAIL, then PASS, per its summary), and then ran the end command:

```
python3 "<plugin>/hooks/run_ctl.py" end --session b57aa432-368c-448c-af99-71bbfa833d56
```

Result (`is_error: true`):

```
Exit code 1
run_ctl: no run for session b57aa432-368c-448c-af99-71bbfa833d56
```

The session id in that command is the trace's own (`init.session_id` = `b57aa432-368c-448c-af99-71bbfa833d56`). Yet the case's `run-opened` grader passed in that run: a run record exists among the workspace's files. The lead reported: "`run_ctl end` failed with "no run for session", so I couldn't close the pattern run that way."

In WITH runs 2 and 3 of the same measurement, the same command shape ended the run ("Run ended for session …").

## Expected
The run that the typed command opened is found and ended by the `run_ctl … end` command the hook gave the lead.

## Not known yet
The trace shows only the `SessionStart` hook events, so it cannot say:
- under which session id the run record was written (a different id from the `UserPromptExpansion` payload, or the same one);
- whether the run had already been closed, or moved, before `end` ran;
- which `run_ctl … end` command the hook gave the lead at run start.

## How to check
- The kept workspace has the run record: `chmod 700 /private/tmp/e-Iknlqa /private/tmp/e-Iknlqa/sealed`, then list the run records under `home/cwd/` and compare their session ids and status with `b57aa432-…`. Do not run git inside the kept directory.
- Compare with runs 2 (`/private/tmp/e-R8oIdE`) and 3 (`/private/tmp/e-YqxK64`), which ended normally.
- Add a hook unit test for the case found (for example, `end` after a `UserPromptExpansion`-opened run whose session id differs).

## Impact
The quality result is unaffected (score 1.00, the verifier launched and its result arrived). A run left open keeps the session's gates active until it ends, which matters in an interactive session.
