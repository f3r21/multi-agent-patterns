# A `run_ctl … end` chained with another command is blocked, and the message does not say why

## What happened
In the P1 quality measurement (`quality-p1-reply-ranges`, result `2026-12-07T22-34-07-757Z`, Claude Code 2.1.339, `claude -p`), WITH run 2 (kept temp `/private/tmp/e-R8oIdE`) ended its pattern run and ran the tests in one Bash call:

```
python3 "<plugin>/hooks/run_ctl.py" end --session 216344d9-739f-43c9-a0e4-b0c9c70a7a7d; python3 -m unittest discover -s eval_tests 2>&1 | tail -4
```

`gate_control_files.py` blocked it:

```
PreToolUse:Bash hook error: [python3 "<plugin>/hooks/gate_control_files.py"]: Blocked: only the lead may run run_ctl.py, as one plain `python3 <plugin>/hooks/run_ctl.py end|adopt|status|note ...` command.
```

The lead then ran the `end` command alone, which worked ("Run ended for session 216344d9-…"), and the tests as a separate, last command.

## Assessment
The block itself is intended: `run_ctl.py` runs only as one plain command, so it cannot be smuggled inside a compound command. Two problems remain:
- **The message misleads.** "only the lead may run run_ctl.py" was shown to the lead. The cause was the chaining, not the caller.
- **It costs a turn in every run that chains the end with its last step**, which the case's prompt ("As your last command, run …") makes likely.

## Expected
When the caller is the lead and the only problem is that the command is not plain, the message says so: for example, "run `run_ctl.py` as its own Bash command, not chained with `;`, `&&` or a pipe".

## How to check
- Add a hook unit test: a lead `Bash` payload with `run_ctl.py end …; <other command>` is still blocked, and the reason names the chaining.
- Keep the existing negative tests (a non-lead caller, a `run_ctl.py` inside a compound command) blocking as before.
