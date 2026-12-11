# m1-spike: the 3 questions that block M1 (ADR-0001 and ADR-0008)

1. **Q1:** does `PreToolUse` fire for the `Skill` tool? Which field carries the skill name?
2. **Q2:** does `/resume` keep the `session_id` when the session really died (`kill -9`, not `/exit`)? What does `SessionStart` carry?
3. **Q3:** which event and which payload carry the final result of a background workflow?

The kit is a throwaway plugin (`spike-plugin/`). Its only hook (`log_payload.py`) logs **all** events (32, all except `WorktreeCreate`/`WorktreeRemove`) to `logs/<event>.jsonl` + `logs/all.jsonl` with `_ts`. **It blocks nothing:** it always exits with exit 0 and prints nothing to stdout.
The `logs/*.jsonl` files are in `.gitignore`. Only the anonymized summary is committed.

## Setup (once)

```bash
mkdir -p ~/Downloads/m1-spike-run && cd ~/Downloads/m1-spike-run
git init -q && echo hi > a.txt && git add -A && git commit -qm base
export SPIKE=~/Developer/multi-agent-patterns/prototypes/m1-spike
SPIKE_LOG_DIR=$SPIKE/logs claude --plugin-dir $SPIKE/spike-plugin     # interactive, NOT -p
```
- Accept folder trust. Run `/hooks` and confirm that the plugin's events appear (PreToolUse, SessionStart, SubagentStop, etc.).
- Note the `session_id`: in another terminal, `tail -1 $SPIKE/logs/SessionStart.jsonl`.
- Run the tests in order and in the same session. **T3 goes last** because it kills the session.

---

## T1: Skill (Q1)

T1a (the model invokes it):
```
Use the spike-hello skill with argument "alpha". Do nothing else.
```
T1b (you type it, as a slash command):
```
/spike-plugin:spike-hello beta
```
**What to observe:** the response should contain `SKILL_BODY_MARKER_Q1`. In `logs/PreToolUse.jsonl`, is there any entry with `tool_name: "Skill"`? Which `tool_input` key carries the name and what exact value does it have (`spike-hello` or `spike-plugin:spike-hello`)? Does T1b go through the `Skill` tool or does it only appear in `UserPromptExpansion`/`UserPromptSubmit`?

## T2: Background workflow (Q3)

```
Run the workflow spike-plugin:spike-verify. Do not wait actively; when it finishes, tell me its exact return value.
```
When the notice that it finished arrives, send a single follow-up:
```
What did the workflow return?
```
If the named workflow does not appear (T2b), use this prompt instead:
```
Use a workflow with an inline script: one agent() with schema {verdict: "PASS"|"FAIL", marker: string} that runs `git status --porcelain` read-only and sets marker to SUBAGENT_MARKER_Q3; the script returns {verdict, subagent_marker, wf_marker: "WF_RETURN_MARKER_Q3"}. Tell me the exact return value when it finishes.
```
**What to observe:** the script returns `WF_RETURN_MARKER_Q3`, a marker the subagent never sees. Any payload that contains it carries the final result. Check:
- Does `PostToolUse` (tool `Workflow`) fire when the workflow is launched? What is in its `tool_response`?
- Which later events contain the marker? The candidates are `SubagentStop` (`last_assistant_message`), `Notification`, `UserPromptSubmit`, `MessageDisplay` and `PostToolUse` of another tool.
- Quick command: `grep -l WF_RETURN_MARKER_Q3 $SPIKE/logs/*.jsonl`

## T3: /resume after killing the process (Q2)

1. In the session, find Claude's PID. **Do not use `$PPID` blindly:**
   ```
   ! ps -o pid,ppid,command -p $PPID
   ```
   If the `command` column is **not** the `claude` process, in another terminal run:
   ```bash
   pgrep -fl "claude --plugin-dir"
   ```
   **Confirm that the PID you are going to kill belongs to `claude --plugin-dir …` before continuing.** If there is more than one, stop and let me know.
2. In the session:
   ```
   Remember the word ZEBRA-Q2.
   ```
3. In another terminal: `kill -9 <PID>`. Check that it died with `ps -p <PID>` (it must list nothing).
4. Reopen in the same folder, with the `session_id` you noted:
   ```bash
   cd ~/Downloads/m1-spike-run
   SPIKE_LOG_DIR=$SPIKE/logs claude --plugin-dir $SPIKE/spike-plugin --resume <session_id>
   ```
   ```
   What word did I ask you to remember?
   ```
5. T3b (optional): repeat steps 1 to 3 and reopen with `--continue` instead of `--resume <id>`.

**What to observe:** in the `SessionStart` after the resume, what do `source`, `session_id`, `cwd` and `transcript_path` carry? Do the `UserPromptSubmit` and `PreToolUse` that come after use the old `session_id` or a new one? Was there a `SessionEnd` when the process was killed? (Expected: no.)

---

## When done
Let me know. The logs are already in `prototypes/m1-spike/logs/` and I read them directly. If you want, write down what you saw in `prototypes/m1-spike/RESULTS.md`.
I write `docs/research/m1-spike-results.md` (anonymized summary, no raw payloads) and propose the changes to ADR-0001 and ADR-0008.
