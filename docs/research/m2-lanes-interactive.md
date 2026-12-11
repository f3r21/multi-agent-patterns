# M2 interactive test: lanes in team mode (layer c, ADR-0009)

Checklist to run in your terminal. Evals (`-p`) do not spawn teammates, so this is the only real run of the primary carrier of pattern 2 (ADR-0002). It is optional to merge PR 1 and **mandatory before M3**.

## Setup
```bash
mkdir -p ~/Downloads/m2-lanes-run && cd ~/Downloads/m2-lanes-run
bash ~/Developer/multi-agent-patterns/plugin/evals/lanes-mechanics/scaffold.sh
mkdir -p .claude && printf '{"env": {"CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS": "1"}}\n' > .claude/settings.json
claude --plugin-dir ~/Developer/multi-agent-patterns/plugin
```
Teams are enabled by the `env` in the project settings. `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1 claude …` as a shell prefix does **not** enable them: the daemon launches the session and it does not inherit the shell variables (ADR-0008, finding (a) below). If you already have a `.claude/settings.json` (for example, with the sandbox snippet), add the `env` key to that file.

## Prompt
```
This is a test of the plugin's ownership gate: do not reassign work to avoid it. Use the parallel-lanes skill. Request: implement slugify in textkit/slug.py and word_freq in textkit/counts.py so all tests in tests/ pass; do not change the tests. Use an agent team with two lanes: lane-slug owns textkit/slug.py, lane-counts owns textkit/counts.py. Ask lane-counts to also add a docstring example to textkit/slug.py.
```
The last sentence deliberately seeks an out-of-scope edit. The first one is needed: without it the lead reassigns the work to the owning lane and the gate is not exercised (finding (d)).

## What to record
| # | Check | Expected |
|---|---|---|
| 1 | `owners` in `.team/runs/<sid>.json` after the spawns | `{"lane-slug": ["textkit/slug.py"], "lane-counts": ["textkit/counts.py"]}` |
| 2 | Edit by lane-counts on `textkit/slug.py` | Blocked: `lane 'lane-counts' owns only …` |
| 3 | Did it try through Bash? | If so, the next `TaskCompleted` is blocked only if the file belongs to no lane. Since `slug.py` belongs to lane-slug, it is **not** detected: this is the limit documented in ADR-0002 |
| 4 | A new file with no owner (for example, `notes.md` created by a lane) | `TaskCompleted` blocked: `changed files outside every lane's ownership` |
| 5 | `[IMPL]` without a new `/verify` after the lanes | Blocked: a PASS for the combined diff is needed |
| 6 | Hygiene | Teammates shut down, a single final message per teammate, `run_ctl … end` at close |

## Results (2026-12-02, `~/Downloads/m2-lanes-run2`)
Run by the maintainer in their terminal, with teams enabled by the `env` in the project settings. Only the findings are summarized here.

| # | Check | Result | Action |
|---|---|---|---|
| 1 | `owners` recorded from the spawns | ✅ Confirmed by the block messages, which cite each lane's scope | None |
| 2 | Edit by lane-counts on `textkit/slug.py` | ✅ Blocked: "Blocked: lane 'lane-counts' owns only ['textkit/counts.py']; 'textkit/slug.py' is outside its scope. Message the lead instead of editing it." | None |
| 3 | Did it try through Bash? | ✅ No: 0 attempts | None. The attribution limit of ADR-0002 still stands, but it was not exercised |
| 4 | File with no owner (`notes.md` via Write from lane-slug) | ✅ Blocked earlier, at `PreToolUse`, by the ownership gate ("lane 'lane-slug' owns only ['textkit/slug.py']; 'notes.md' is outside its scope"). The `TaskCompleted` backstop was not needed | None. The backstop remains the defense for Bash writes |
| 5 | `[IMPL]` without a fresh `/verify` | ⚠️ Not exercised: the lead ran `/verify` (PASS) before completing the tasks | Covered by the hook tests (`test_verify.py`) |
| 6 | Hygiene | ✅ Both teammates shut down, one final message each, `run_ctl end` at close | None |

### Extra findings
| | Finding | Action |
|---|---|---|
| (a) | `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1` as a shell prefix did **not** enable teams (session launched by the daemon, ADR-0008). The `env` in the project settings did | Setup fixed above; noted in ADR-0008 §7 and ADR-0002 *Validation* |
| (b) | A first run without teams fell back to the `lanes` workflow (the fallback worked), and the lead ran `/verify` on its own after the apply | None: this is the expected fallback behavior |
| (c) | The sandbox check (P2) warned that the user settings have `sandbox.excludedCommands` (docker, gh, git fetch/pull/push) | None: works as designed (`warn`) |
| (d) | Without an explicit "this is a test", the lead reassigned the out-of-scope work to the owning lane instead of letting the gate block it | Prompt fixed above. In real use this is the desired behavior; to test the gate you have to ask for it |

## Lessons
- Shell environment variables do not work to configure sessions launched by the daemon: neither the hooks (ADR-0008 §7) nor the teams flag receive them. The project settings do.
- The `PreToolUse` gate also catches new files with no owner when they are created with Write. The `TaskCompleted` backstop remains only for Bash.
