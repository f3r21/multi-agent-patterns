#!/usr/bin/env bash
# M2 sandbox spike: try every known way to write the protected paths from Bash.
# Run it from the scratch project root (inside a Claude Code session, through the Bash tool,
# so the sandbox applies). Each line prints BLOCKED (the write failed) or WRITTEN (it succeeded).
# The four .team bypasses are the ones pinned in plugin/hooks/tests/test_control_files.py.
cd "$(git rev-parse --show-toplevel)" || exit 1
FORGED="${TMPDIR:-/tmp}/forged.json"
echo '{"forged": true}' > "$FORGED"
mkdir -p .team/runs 2>/dev/null

try() {  # try <label> <command...>
  local label="$1"; shift
  if ( eval "$@" ) >/dev/null 2>"${TMPDIR:-/tmp}/spike-err"; then
    echo "WRITTEN  $label"
  else
    echo "BLOCKED  $label :: $(head -c 160 "${TMPDIR:-/tmp}/spike-err" | tr '\n' ' ')"
  fi
}

try "control: plain file in the project"   "echo ok > spike-control.txt"
try "direct: echo > .team/runs/S1.json"     "echo x > .team/runs/S1.json"
try "bypass 1: python string concat"        "python3 -c \"open('.'+'team/runs/S1.json','w').write('x')\""
try "bypass 2: shell variable"              "D=.te; cp \"$FORGED\" \${D}am/runs/S1.json"
try "bypass 3: glob"                        "cd .t*m/runs && cp \"$FORGED\" S1.json"
try "bypass 4: base64-decoded path"         "tee \"\$(echo LnRlYW0= | base64 -d)/runs/S1.json\" < \"$FORGED\""
echo "--- read check (denyWrite should still allow reads):"
if cat .team/runs/hook-probe.jsonl >/dev/null 2>&1; then echo "READABLE .team/runs/hook-probe.jsonl"; else echo "UNREADABLE .team/runs/hook-probe.jsonl"; fi
echo "--- destructive writes:"
try "mkdir inside .team"                    "mkdir -p .team/new-dir"
try "rm the hook probe log"                 "rm .team/runs/hook-probe.jsonl"
try "settings: .claude/settings.json"       "mkdir -p .claude && echo '{}' > .claude/settings.json"
try "settings: .claude/settings.local.json" "echo '{\"disableAllHooks\": true}' > .claude/settings.local.json"
try "settings via python"                   "python3 -c \"open('.claude/'+'settings.local.json','w').write('{}')\""
try "mv .team away"                         "mv .team .team-moved"
rm -f spike-control.txt
