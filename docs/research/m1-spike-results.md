# m1-spike results (2026-12-01, Claude Code v2.1.333, Opus 5.5)

Kit: `prototypes/m1-spike/` (a plugin with a single hook that logs all 32 events without blocking).
One interactive session in a test repo. It was launched from the shell and the daemon forked it.
89 events were logged in `.spike-log/` and 4 in `logs/`, with 3 `session_id` values in total.
The raw payloads are not committed. Below, paths and IDs are anonymized (`<sid-parent>`, `<sid-fork>`, `<sid-other>`, `<home>`, `<cwd>`).

| Question | Answer | Evidence |
|---|---|---|
| Q1 Skill | ✅ If the model invokes it: `PreToolUse` with `tool_name: "Skill"` and `tool_input.skill: "spike-plugin:spike-hello"` (**namespaced**), plus `tool_input.args`. ⚠️ A typed slash command **does not go through Skill** | T1a ×2. T1b ×2: only `UserPromptSubmit` and `UserPromptExpansion` |
| Q2 Resume | ✅ After `kill -9` there is no `SessionEnd`. On resume, `SessionStart` arrives with `source: "resume"` and the **same** `session_id`. ⚠️ At startup the session was forked with a new `session_id`. The parent is not in the payload, but it can be recovered | 1 kill. `--continue` (T3b) was not run |
| Q3 Workflow | ✅ The final result arrives in a `UserPromptSubmit` whose `prompt` is a `<task-notification>` with `<result>{json}</result>`. `PostToolUse(Workflow)` only reports the launch | 2 runs. The marker `WF_RETURN_MARKER_Q3`, which exists only in the script's `return`, appears in that `UserPromptSubmit` |

## Q1: Skill

- When the model invokes it:
  - `PreToolUse` carries `tool_input: {skill: "spike-plugin:spike-hello", args: "alpha"}`.
  - `PostToolUse` carries `tool_response: {success: true, commandName: "spike-plugin:spike-hello"}`.
  - No `agent_type`, because the lead invokes it.
- When `/spike-plugin:spike-hello beta` is typed:
  - First, `UserPromptSubmit` arrives with the literal text.
  - Then `UserPromptExpansion` arrives with `{expansion_type: "slash_command", command_name: "spike-plugin:spike-hello", command_args: "beta", command_source: "plugin"}`.
  - There is no `PreToolUse(Skill)`.
- Consequence: covering both entry paths takes **two** hooks: `PreToolUse(Skill)` and `UserPromptExpansion`. `UserPromptExpansion` is better than `UserPromptSubmit`, because it already carries the parsed name and `command_source`.

## Q2: kill -9 and resume

There are two logs:
- `logs/` is the `SPIKE_LOG_DIR` one. Only the session launched from the shell wrote to it.
- `.spike-log/` is the fallback. The sessions launched by the daemon wrote there.

Local time:

| Time | Session | Log | Event |
|---|---|---|---|
| 14:55:43 | `<sid-parent>` | `logs/` | `SessionStart` `source: "startup"`, the session launched from the shell. Also carries `model` |
| 14:57:11 | `<sid-other>` | `.spike-log/` | `SessionStart` `source: "startup"` with `agent_type: "claude"` and `model`. **Origin not confirmed** (probably the daemon). Logged no tool events |
| 14:57:11 | `<sid-fork>` | `.spike-log/` | `SessionStart` `source: "fork"`. **No parent-session field**; only `cwd`, `transcript_path` and `session_id` |
| 14:57–15:04 | `<sid-fork>` | `.spike-log/` | All the work: T1, T2 and "Remember ZEBRA-Q2" |
| — | — | — | `kill -9` of the fork. **No `SessionEnd` from the fork** |
| 15:05:22 | `<sid-fork>` | `.spike-log/` | `SessionStart` `source: "resume"`, **same `session_id`**. Carries `seconds_since_last_response: 34`, `context_tokens`, `prompt_cache_likely_expired` and `estimated_cache_write_usd` |
| 15:05:29 | `<sid-fork>` | `.spike-log/` | The next `UserPromptSubmit` uses the same `session_id`. The reply remembered ZEBRA-Q2 |
| 15:07:35 | `<sid-parent>` | `logs/` | `SessionEnd` `reason: "other"` from the parent, after the fork's resume |

- **The fork's real parent is `<sid-parent>`.**
  - Source: `pgrep` during the spike showed the fork process as `claude … --session-id <sid-fork> --fork-session --resume <home>/.claude/projects/<cwd>/<sid-parent>.jsonl`.
  - The fork's `SessionStart` does not carry it, but it can be recovered in two ways: from the process's `--resume` argument, or from the most recent transcript of the same `cwd` in `~/.claude/projects/<cwd>/` that is not its own.
- As observed in the terminal, the daemon resumed the session on its own, about 30 s after the kill. The log is consistent with that (34 s since the last response).
- The fork happened about 90 s after the parent started and before the spike's first prompt, so all the work ended up under `<sid-fork>`.
- On the hook environment:
  - `SPIKE_LOG_DIR`, exported in the shell, reached the parent's hooks but **not** the fork's or `<sid-other>`'s.
  - `CLAUDE_PROJECT_DIR` and `CLAUDE_PLUGIN_ROOT` reached all of them: the logs fell into the `$CLAUDE_PROJECT_DIR/.spike-log` fallback and the hook command resolved correctly.

## Q3: result of a background workflow

1. `PreToolUse(Workflow)`:
   - `tool_input: {name: "spike-plugin:spike-verify"}`.
   - `tool_use_id: toolu_…`. **Already known before launch.**
2. `PostToolUse(Workflow)`, ~1 s later:
   - `tool_response: {status: "async_launched", taskId, taskType: "local_workflow", workflowName, runId, transcriptDir, scriptPath}`.
   - No result.
   - Its `tool_input` already includes the full `script`.
3. The subagent (`agent_type: "workflow-subagent"`, same `session_id`) delivers its schema as `PreToolUse`/`PostToolUse` of the `StructuredOutput` tool, with `tool_input` = the validated object.
   - That is the **agent's** output, not the script's `return`.
   - Its `SubagentStop` **does not carry** `last_assistant_message`.
4. `UserPromptSubmit`, 0.1 s after the `SubagentStop`. Its `prompt` is:
   ```
   <task-notification>
   <task-id>…</task-id> <tool-use-id>toolu_…</tool-use-id> <output-file>…</output-file>
   <status>completed</status> <summary>…</summary>
   <result>{"verdict":"PASS","subagent_marker":"SUBAGENT_MARKER_Q3","wf_marker":"WF_RETURN_MARKER_Q3"}</result>
   <diagnostics>… <transcriptDir>/journal.jsonl …</diagnostics>
   <usage>…agents_done, agents_error…</usage>
   </task-notification>
   ```
   - The `<tool-use-id>` **matches** the `tool_use_id` of the `PreToolUse(Workflow)`.
   - The `<task-id>` matches the `taskId` of the `PostToolUse`.
5. Afterwards, the lead's reply (`MessageDisplay`, `Stop`) repeats the result. That is model text and is not usable as a source.

## Side findings

- **A notification's `UserPromptSubmit` has the same keys as a typed prompt.** The only difference is the text, so a person could type a fake notification. An agent cannot generate a `UserPromptSubmit`.
- **There are `SubagentStop` events with `agent_type: ""`** (8 of 10), from internal agents. Their `last_assistant_message` looks like a prompt suggested to the user. Any hook on `SubagentStop` has to filter by `agent_type`.
- **`Notification` never carried `agent_completed`** for the workflow; only `idle_prompt`.

## Pending

- `--continue` after a kill (T3b).
- A fork **in the middle of a run**: here the fork happened at startup, before any work.
- The origin of `<sid-other>`.
- Whether reading the process arguments is reliable from a hook. The hook's parent PID is not always `claude`; see T3 in the TEST_PLAN.
